"""Signature extraction core (stage 2). No UI imports.

Pipeline (per photo):
  1. load (OpenCV for JPG/PNG/BMP/TIFF/WebP, pi-heif for HEIC/HEIF), EXIF orientation;
  2. working copy limited to WORK_MAX_SIDE px (physical size is kept through the DPI factor);
  3. «Выравнивание фона»: divide by a blurred background estimate (removes shadows, uneven light, yellow paper);
  4. ink darkness -> soft alpha (anti-aliased edges), threshold from «Чувствительность»;
  5. «Фильтр по цвету чернил»: Auto = Lab clustering of dark pixels, a clearly coloured group
     (blue / violet ink) is the signature, grey-black print and ruling are dropped;
     Manual = colour picked with the eyedropper;
  6. crop frame: automatic around the signature (largest ink cluster) or the user frame;
  7. «Удаление шума» (small specks), «Толщина» (dilate / erode), eraser strokes.

Remark 136: steps 1–2 live in core/image_io.py, step 5 in core/ink.py, the automatic frame of step 6 in
core/auto_frame.py and the «Требует внимания» checks in core/doubts.py.  This module keeps the parameters,
the result and the pipeline itself, and re-exports the moved names, so ``core.processing.X`` still works.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from core import ruling as _R

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 is a hard requirement of the app
    logging.getLogger(__name__).debug("module: ImportError caught", exc_info=True)   # remark 81
    cv2 = None

log = logging.getLogger(__name__)

from core.image_io import (  # noqa: F401  (remark 136: core.processing keeps these names)
    _normalize,
    _orientation,
    apply_orientation,
    FALLBACK_DPI,
    file_size_mb,
    file_too_large,
    heif_available,
    HEIF_EXT,
    ImageLoadError,
    ImageTooLargeError,
    MAX_PIXELS,
    is_supported_image,
    JPEG_REDUCED_FLAGS,
    jpeg_reduction,
    load_image,
    load_image_bytes,
    MAX_FILE_BYTES,
    MAX_TRUSTED_DPI,
    MIN_TRUSTED_DPI,
    OPENCV_EXT,
    ORIENTATION_TRANSPOSE,
    plausible_dpi,
    png_meta_after_idat,
    PNG_META_CHUNKS,
    PNG_SIGNATURE,
    read_dpi,
    scan_inputs,
    ScanResult,
    source_size,
    SOURCE_SIZE_KEY,
    SUPPORTED_EXT,
    WORK_MAX_SIDE,
)
from core.ink import (  # noqa: F401  (remark 136: core.processing keeps these names)
    _color_weight,
    _darker_other_group,
    _detect_ink_raw,
    _hue_gate,
    _lab_l,
    BLUE_HUE,
    BLUE_MAX_L,
    BLUE_SHARE,
    COLOR_CHROMA,
    DARKER_HUE_GAP,
    DARKER_L_GAP,
    DARKER_PERCENTILE,
    DARKER_SHARE,
    detect_ink_ex,
    EXCLUDE_SOFT,
    exclude_weight,
    GREY_SHARE,
    HUE_GATE_CHROMA,
    INK_CHROMA_MIN,
    INK_SAMPLE_PX,
    KMEANS_MIN_PX,
    lab_hue_chroma,
    MIN_INK_PX,
    STAMP_HUE,
)
from core.auto_frame import (  # noqa: F401  (remark 136: core.processing keeps these names)
    _add_crossed_strokes,
    _add_flourishes,
    _best_group,
    _components,
    _same_column_only,
    auto_frame_for,
    CELL_MAJORITY,
    clamp_frame,
    LINE_ANGLES,
    LINE_MIN_MM,
    long_lines,
    merge_by_cells,
    table_cells,
    TEXT_MIN_FACTOR,
    TEXT_TOP3,
)
from core.doubts import (  # noqa: F401  (remark 136: core.processing keeps these names)
    assess_doubts,
    DOUBT_CODES,
    DOUBT_CONTRAST,
    DOUBT_CUT,
    DOUBT_DENSITY,
    DOUBT_FEW_SHARE,
    DOUBT_FRAGMENT_MM2,
    DOUBT_FRAGMENTS,
    DOUBT_OTHER_GROUP,
    DOUBT_STAMP_L,
    DOUBT_STAMP_SHARE,
)





# Fine-tuning defaults (mockup 09): sensitivity 62, noise removal 35, thickness ±0.
DEFAULT_SENSITIVITY = 62
DEFAULT_DENOISE = 35
DEFAULT_THICKNESS = 0




class ProcessingError(Exception):
    """Remark 131: the photo was read, but processing it failed (``args[0]`` = file name, the cause is chained).
    Shown as «Не удалось обработать фото «…»», not as a damaged file."""








































# --------------------------------------------------------------------------- params / result
@dataclass(frozen=True)
class ProcessParams:
    flatten: bool = True
    ink_filter: bool = True
    ink_mode: str = "auto"                       # "auto" | "manual"
    ink_rgb: Optional[Tuple[int, int, int]] = None  # manual (eyedropper) colour
    exclude_rgb: Optional[Tuple[int, int, int]] = None  # remark 66: «Исключить цвет» (manual mode only)
    sensitivity: int = DEFAULT_SENSITIVITY       # 0..100
    denoise: int = DEFAULT_DENOISE               # 0..100
    thickness: int = DEFAULT_THICKNESS           # -3..+3, shown as ±0 without units


@dataclass
class Photo:
    """A loaded photo prepared for processing (working resolution)."""
    name: str                       # file name with extension
    stem: str
    image: Image.Image              # RGB working copy
    dpi: Optional[float]            # DPI from file (None = not stored)
    scale: float                    # working px / original px
    rgb: np.ndarray = field(repr=False, default=None)
    lab: np.ndarray = field(repr=False, default=None)
    rotation: int = 0               # remark 123: clockwise degrees on top of the EXIF orientation
    base: Optional["Photo"] = field(repr=False, compare=False, default=None)   # upright copy (rotation 0)

    @property
    def upright(self) -> "Photo":
        """Remark 123: the photo before the user's turn (core.rotation.oriented_photo)."""
        return self.base if self.base is not None else self

    @property
    def work_dpi(self) -> float:
        return (self.dpi or FALLBACK_DPI) * self.scale

    @property
    def size(self) -> Tuple[int, int]:
        return self.image.size


@dataclass
class ProcessResult:
    alpha: np.ndarray                         # uint8 HxW, soft mask of the signature (whole photo)
    mask: np.ndarray                          # bool HxW, alpha >= 50 %
    frame: Tuple[int, int, int, int]          # x, y, w, h in working px
    auto_frame: Tuple[int, int, int, int]
    stroke_count: int
    size_mm: Tuple[float, float]
    ink_rgb: Tuple[int, int, int]             # colour of the signature on the photo
    ink_state: str                            # "found" | "same" | "manual" | "off"
    frame_is_large: bool                      # frame covers more than half of the sheet
    source_dpi: Optional[float] = None        # DPI stored in the photo (None -> 300 fallback in export)
    source_name: str = ""
    work_dpi: float = FALLBACK_DPI
    doubts: Tuple[str, ...] = ()              # remark 48: reasons for «Требует внимания» (export stays open)

    @property
    def empty(self) -> bool:
        return self.stroke_count == 0

    @property
    def ink_color(self):  # compatibility with core.export.source_from_result
        return self.ink_rgb


def prepare_photo(img: Image.Image, dpi: Optional[float], name: str) -> Photo:
    """Working copy (longer side at most WORK_MAX_SIDE).  ``scale`` is always working px / stored px, also
    when load_image decoded a JPEG reduced (remark 132)."""
    sw, sh = source_size(img)
    rgb_img = img
    if img.mode == "RGBA":  # transparent areas -> white paper
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        rgb_img = bg
    elif img.mode != "RGB":
        rgb_img = img.convert("RGB")
    scale = 1.0
    if max(sw, sh) > WORK_MAX_SIDE:
        scale = WORK_MAX_SIDE / max(sw, sh)
        target = (max(1, round(sw * scale)), max(1, round(sh * scale)))
        if rgb_img.size != target:
            rgb_img = rgb_img.resize(target, Image.Resampling.LANCZOS)
    rgb = np.asarray(rgb_img, dtype=np.uint8)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    return Photo(name=name, stem=Path(name).stem, image=rgb_img, dpi=dpi, scale=scale, rgb=rgb, lab=lab)


# --------------------------------------------------------------------------- steps
def _flatten(gray: np.ndarray) -> np.ndarray:
    """Background flattening: gray / estimated background (closing + blur)."""
    h, w = gray.shape
    k = max(15, (min(h, w) // 25) | 1)
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg = cv2.GaussianBlur(bg, (0, 0), k / 3)
    norm = np.clip(gray.astype(np.float32) / np.maximum(bg.astype(np.float32), 1.0) * 255.0, 0, 255)
    return norm


def _darkness(photo: Photo, flatten: bool) -> np.ndarray:
    gray = photo.lab[:, :, 0]
    if flatten:
        norm = _flatten(gray)
    else:
        norm = gray.astype(np.float32)
        paper = float(np.percentile(norm, 90))
        norm = np.clip(norm / max(paper, 1.0) * 255.0, 0, 255)
    return 255.0 - norm  # 0 = paper, 255 = darkest ink


def _soft_alpha(dark: np.ndarray, sensitivity: int) -> np.ndarray:
    """Soft (anti-aliased) alpha from ink darkness. Higher sensitivity keeps paler strokes."""
    s = max(0, min(100, sensitivity)) / 100.0
    t_mid = 120.0 - 80.0 * s          # 62 -> ~70
    t_lo, t_hi = t_mid - 22.0, t_mid + 22.0
    a = (dark - t_lo) / (t_hi - t_lo)
    return np.clip(a, 0.0, 1.0)
















































@dataclass(frozen=True)
class EraserStroke:
    points: Tuple[Tuple[float, float], ...]   # working px
    radius: float                             # working px


def eraser_mask(shape: Tuple[int, int], strokes: Sequence[EraserStroke]) -> Optional[np.ndarray]:
    if not strokes:
        return None
    m = np.zeros(shape, dtype=np.uint8)
    for st in strokes:
        r = max(1, int(round(st.radius)))
        pts = [(int(round(x)), int(round(y))) for x, y in st.points]
        if len(pts) == 1:
            cv2.circle(m, pts[0], r, 255, -1, cv2.LINE_AA)
        else:
            cv2.polylines(m, [np.array(pts, dtype=np.int32)], False, 255, r * 2, cv2.LINE_AA)
    return m


def count_strokes(mask: np.ndarray, min_area: int = 4) -> int:
    if not mask.any():
        return 0
    n, _, stats, _ = _components(mask)
    return int(np.count_nonzero(stats[1:, cv2.CC_STAT_AREA] >= min_area))


def process(photo: Photo, params: ProcessParams, frame: Optional[Tuple[int, int, int, int]] = None,
            eraser: Sequence[EraserStroke] = ()) -> ProcessResult:
    """Full pipeline. ``frame`` = user frame (None = automatic). Remark 78: no AI step in v1.0.

    Remark 100 (audit B2): ink colour → mask clean-up → frame, thickness, eraser → result and doubts."""
    dark = _darkness(photo, params.flatten)
    alpha = _soft_alpha(dark, params.sensitivity)
    core = alpha > 0.5
    ink = _ink_stage(photo, params, alpha, core)
    mask, alpha = _mask_stage(photo, params, ink)
    pre_frame = mask.copy()          # ink of the whole photo after the filters (remark 48: criteria 3 and 7)
    fr, auto, alpha, lines, cells = _frame_stage(photo, params, frame, eraser, mask, alpha, ink)
    return _assemble_result(photo, frame, dark, core, alpha, fr, auto, pre_frame, lines, cells, ink)


@dataclass
class _Ink:
    """Result of :func:`_ink_stage`."""
    alpha: np.ndarray
    ink_rgb: Tuple[int, int, int]
    ink_state: str                 # off | manual | found | same
    stamp_like: bool
    tw: Optional[dict] = None      # remark 73: tinted paper
    alpha_raw: Optional[np.ndarray] = None


def _ink_stage(photo: Photo, params: ProcessParams, alpha: np.ndarray, core: np.ndarray) -> _Ink:
    """Ink colour: manual colour, tinted paper (remark 73) or the auto colour; weights the soft alpha."""
    tw = None
    alpha_raw = None
    det_rgb, separated, stamp_like = detect_ink_ex(photo, core)
    ink_state = "off"
    ink_rgb = det_rgb or (27, 42, 138)
    if params.ink_filter:
        if params.ink_mode == "manual":
            ink_state = "manual"
            if params.ink_rgb is not None:
                ink_rgb = tuple(params.ink_rgb)
                alpha = alpha * _color_weight(photo, ink_rgb, 26.0)
                if params.exclude_rgb is not None:
                    alpha = alpha * exclude_weight(photo, ink_rgb, params.exclude_rgb)
        else:
            from core import tinted as _T  # remark 73: tinted paper; lazy (114): core.tinted imports this
            tw = _T.tinted_ink(photo.rgb, photo.lab, core, photo.work_dpi / 25.4)
            if tw is not None:
                ink_state = "found"; det_rgb = ink_rgb = tw["ink_rgb"]; stamp_like = False
                alpha_raw = alpha.copy()
                alpha = alpha * tw["weight"]
            elif separated and det_rgb is not None:
                ink_state = "found"
                # remark 63: a dark ink found next to a stamp is matched as tightly as the eyedropper colour
                alpha = alpha * _color_weight(photo, det_rgb, 26.0 if stamp_like else 30.0)
                gate = _hue_gate(photo, det_rgb)
                if gate is not None:
                    alpha = alpha * gate
            else:
                ink_state = "same"
    return _Ink(alpha, ink_rgb, ink_state, stamp_like, tw, alpha_raw)


def _mask_stage(photo: Photo, params: ProcessParams, ink: _Ink) -> Tuple[np.ndarray, np.ndarray]:
    """Noise removal, plain ruling (remark 72) and the tinted paper clean-up (remark 73) → (mask, alpha)."""
    alpha, tw = ink.alpha, ink.tw
    mask = alpha >= 0.5
    # noise removal: drop specks smaller than a size driven by the slider (in mm²)
    if params.denoise > 0 and mask.any():
        px_per_mm = photo.work_dpi / 25.4
        min_area = (params.denoise / 100.0) * 0.6 * px_per_mm * px_per_mm
        n, labels, stats, _ = _components(mask)
        small = np.flatnonzero(stats[:, cv2.CC_STAT_AREA] < max(2.0, min_area))
        small = small[small != 0]
        if small.size:
            kill = np.isin(labels, small)
            alpha[kill] = 0.0
            mask &= ~kill

    rl = None
    if mask.any():      # remark 72: plain ruling (+73: inside a table every straight line goes)
        rl = _R.ruling(mask, photo.work_dpi / 25.4, table=tw is not None)
        if rl is not None:
            fringe = (cv2.dilate(rl.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & ~mask
            alpha[rl | fringe] = 0.0
            mask &= ~rl
    if tw is not None and mask.any():     # remark 73: rejoin cut strokes, drop dashes, dust and ticks
        from core import tinted as _T     # remark 114: lazy — core.tinted imports this module
        lp = tw["lines"]
        if rl is not None:
            lp = rl if lp is None else (lp | rl)
        mask, alpha = _T.clean(mask, alpha, ink.alpha_raw, lp, photo.work_dpi / 25.4, removed=rl)
    return mask, alpha


def _frame_stage(photo: Photo, params: ProcessParams, frame, eraser, mask: np.ndarray, alpha: np.ndarray,
                 ink: _Ink):
    """Long lines (remark 67), table cells, auto / user frame; then thickness and the eraser.
    Returns (frame, auto frame, alpha, lines, cells)."""
    h, w = photo.rgb.shape[:2]
    lines = long_lines(mask, photo.work_dpi / 25.4) if mask.any() else None   # remark 67
    cells = None
    if ink.ink_state == "found" and ink.tw is not None:
        cells = table_cells(ink.tw["lines"], photo.work_dpi / 25.4)   # = long_lines(core), already found
    auto = auto_frame_for(mask, photo.work_dpi, lines=lines, find_lines=False, cells=cells)
    fr = clamp_frame(frame if frame is not None else auto, w, h)
    fx, fy, fw, fh = fr
    inside = np.zeros((h, w), dtype=bool)
    inside[fy:fy + fh, fx:fx + fw] = True
    alpha = np.where(inside, alpha, 0.0)

    if params.thickness:
        k = 1 + 2 * abs(int(params.thickness))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        a8 = (alpha * 255).astype(np.uint8)
        a8 = cv2.dilate(a8, kernel) if params.thickness > 0 else cv2.erode(a8, kernel)
        alpha = a8.astype(np.float32) / 255.0

    er = eraser_mask((h, w), eraser)
    if er is not None:
        alpha = alpha * (1.0 - er.astype(np.float32) / 255.0)
    return fr, auto, alpha, lines, cells


def _assemble_result(photo: Photo, frame, dark, core, alpha, fr, auto, pre_frame, lines, cells,
                     ink: _Ink) -> ProcessResult:
    """8-bit alpha, strokes, size, doubts (remark 48) → :class:`ProcessResult`."""
    h, w = photo.rgb.shape[:2]
    fx, fy, fw, fh = fr
    ink_rgb, ink_state, tw = ink.ink_rgb, ink.ink_state, ink.tw
    alpha8 = np.clip(alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)
    mask = alpha8 >= 128
    strokes = count_strokes(mask)
    if mask.any():
        ys, xs = np.nonzero(mask)
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        size_mm = (round(bw / photo.work_dpi * 25.4, 1), round(bh / photo.work_dpi * 25.4, 1))
    else:
        size_mm = (0.0, 0.0)
    large = (fw * fh) > 0.5 * (w * h)
    doubts: Tuple[str, ...] = ()
    if strokes:
        try:
            doubts = assess_doubts(photo, dark, mask, fr, pre_frame, ink_rgb if ink_state in ("found", "same") and tw is None else None,
                                   auto_frame=frame is None, core=core,
                                   stamp_like=ink.stamp_like and ink_state == "found", lines=lines, cells=cells)
        except Exception:   # a check must never break processing
            log.warning("doubt check failed for %s", photo.name, exc_info=True)
    return ProcessResult(alpha=alpha8, mask=mask, frame=fr, auto_frame=auto, stroke_count=strokes,
                         size_mm=size_mm, ink_rgb=tuple(int(v) for v in ink_rgb), ink_state=ink_state,
                         frame_is_large=large, source_dpi=(photo.dpi * photo.scale) if photo.dpi else None,
                         source_name=photo.stem, work_dpi=photo.work_dpi, doubts=doubts)






def sample_color(photo: Photo, x: float, y: float, radius: int = 3) -> Tuple[int, int, int]:
    """Eyedropper: darkest-quartile median colour around (x, y) in working px."""
    h, w = photo.rgb.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    x0, x1 = max(0, xi - radius), min(w, xi + radius + 1)
    y0, y1 = max(0, yi - radius), min(h, yi + radius + 1)
    patch = photo.rgb[y0:y1, x0:x1].reshape(-1, 3)
    if patch.size == 0:
        return (0, 0, 0)
    lum = patch.astype(np.float32) @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    keep = patch[lum <= np.percentile(lum, 35)]
    return tuple(int(v) for v in np.median(keep, axis=0))


def result_rgba(result: ProcessResult, color: Optional[Sequence[int]] = None) -> Image.Image:
    """Full-size RGBA of the extracted signature (preview «После»)."""
    h, w = result.alpha.shape
    rgb = color or result.ink_rgb
    arr = np.empty((h, w, 4), dtype=np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = rgb[0], rgb[1], rgb[2]
    arr[..., 3] = result.alpha
    return Image.fromarray(arr, "RGBA")
