"""Reading photos (remark 136, from core/processing.py): supported files, the 50 MB limit, EXIF orientation,
DPI, HEIC through pi-heif, the reduced JPEG decode of remark 132 and the pixel limit of remark 143."""
from __future__ import annotations

import io
import logging
import math
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image

from core.worker import raise_if_cancelled


try:
    import cv2
except ImportError:  # pragma: no cover - cv2 is a hard requirement of the app
    logging.getLogger(__name__).debug("module: ImportError caught", exc_info=True)   # remark 81
    cv2 = None

log = logging.getLogger("core.processing")   # the log lines keep the name they had before remark 136

if TYPE_CHECKING:
    pass


_HEIF: Optional[bool] = None


def heif_available() -> bool:
    """HEIC / HEIF opener of Pillow.  Remark 99: pi-heif, the decode-only build of pillow-heif (no x265 encoder);
    remark 118 (audit C9): imported on the first HEIC, not at start-up."""
    global _HEIF
    if _HEIF is None:
        try:
            from pi_heif import register_heif_opener

            register_heif_opener()
            _HEIF = True
        except Exception:  # pragma: no cover
            log.warning("pi_heif: Exception caught", exc_info=True)   # remark 81, 115
            _HEIF = False
    return _HEIF

OPENCV_EXT = {".jpg", ".jpeg", ".jpe", ".png", ".bmp", ".dib", ".tif", ".tiff", ".webp"}
HEIF_EXT = {".heic", ".heif"}
SUPPORTED_EXT = OPENCV_EXT | HEIF_EXT
MAX_FILE_BYTES = 50 * 1024 * 1024
WORK_MAX_SIDE = 3200
FALLBACK_DPI = 300.0


# Remark 143: the size is read from the file header first; a photo above this is refused (a 50 MB PNG or TIFF
# can hold billions of pixels).  Pillow's own guard is set to the same limit: it warns above it and raises
# DecompressionBombError above twice it, which is reported the same way, not swallowed.
MAX_PIXELS = 500_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class ImageLoadError(Exception):
    """File is damaged or is not a supported image (dialog 29)."""


class ImageTooLargeError(ImageLoadError):
    """Remark 143: more than :data:`MAX_PIXELS` pixels.  ``args`` = (file name, megapixels)."""

    @property
    def megapixels(self) -> int:
        return self.args[1]


def _open(path: Path) -> Image.Image:
    """Image.open without Pillow's DecompressionBombWarning: :func:`check_pixels` decides (remark 143)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        return Image.open(path)


def check_pixels(name: str, w: int, h: int) -> None:
    """Remark 143: raise :class:`ImageTooLargeError` for a photo above :data:`MAX_PIXELS`."""
    if w * h > MAX_PIXELS:
        raise ImageTooLargeError(name, round(w * h / 1e6))


def _bomb_pixels(exc: Exception) -> int:
    """Megapixels named in Pillow's DecompressionBombError text («Image size (N pixels) exceeds …»)."""
    m = re.search(r"\((\d+) pixels\)", str(exc))
    return round(int(m.group(1)) / 1e6) if m else round(2 * MAX_PIXELS / 1e6)


# --------------------------------------------------------------------------- inputs
def is_supported_image(path: Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_EXT


def file_size_mb(path: Path) -> float:
    return Path(path).stat().st_size / (1024 * 1024)


def file_too_large(path: Path) -> bool:
    try:
        return Path(path).stat().st_size > MAX_FILE_BYTES
    except OSError:
        log.debug("file_too_large: OSError caught", exc_info=True)   # remark 81
        return False


@dataclass
class ScanResult:
    photos: List[Path] = field(default_factory=list)
    skipped_other: List[Path] = field(default_factory=list)   # not photos (dialog 04)
    too_large: List[Path] = field(default_factory=list)       # > 50 MB (panel 45 / 46)


def scan_inputs(paths: Sequence[Path], folders: Optional[Set[Path]] = None) -> ScanResult:
    """Sort dropped / opened paths into photos, non-photos and files over 50 MB.
    Folders are expanded with their subfolders (remark 175): the files of a folder sorted by name, then each
    subfolder in name order; hidden files and folders (a leading dot) are ignored, links to folders are not
    followed.  Remark 183: for folders it runs in the background worker (``ui/open_flow.py``); remark 181: it
    stops at once when that task is cancelled.  Remark 193: an opened folder that cannot be listed (no access,
    removed, network error) raises its ``OSError``; an unreadable subfolder is skipped (logged).  ``folders``: the
    paths that were folders when chosen — one that is no longer a folder raises ``FileNotFoundError``."""
    res = ScanResult()
    for p in paths:
        p = Path(p)
        if folders is not None and p in folders and not p.is_dir():
            raise FileNotFoundError(2, "folder not found", str(p))     # remark 193: removed since it was chosen
        items = _folder_files(p, raise_if_cancelled) if p.is_dir() else [p]
        for f in items:
            if not is_supported_image(f):
                res.skipped_other.append(f)
            elif file_too_large(f):
                res.too_large.append(f)
            else:
                res.photos.append(f)
    return res


def _folder_files(folder: Path, check=None) -> List[Path]:
    """Files of ``folder`` and its subfolders (depth first, name order, no hidden entries, no folder links)."""
    out: List[Path] = []
    stack = [folder]
    while stack:
        if check is not None:
            check()
        d = stack.pop()
        try:
            entries = sorted((c for c in d.iterdir() if not c.name.startswith(".")), key=lambda c: c.name.lower())
        except OSError:
            if d == folder:
                raise             # remark 193: the opened folder itself (no access, gone) is an error for the caller
            log.warning("cannot list folder %s", d, exc_info=True)
            continue
        files, dirs = [], []
        for c in entries:
            try:
                if c.is_symlink() and c.is_dir():
                    continue
                if c.is_dir():
                    dirs.append(c)
                elif c.is_file():
                    files.append(c)
            except OSError:
                log.debug("_folder_files: OSError caught", exc_info=True)   # remark 81
        out.extend(files)
        stack.extend(reversed(dirs))      # the first subfolder is listed next
    return out


# EXIF orientation → the turn that shows the photo upright (the table of ImageOps.exif_transpose)
ORIENTATION_TRANSPOSE = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
                         4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
                         6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
                         8: Image.Transpose.ROTATE_90}


def to_uint8(arr: np.ndarray) -> np.ndarray:
    """Pixel values of a 16-bit or float image → 0…255.  Remark 189: a float image with values 0…1 (float TIFF)
    is scaled by 255 instead of being cut to 0 / 1 (it loaded near-black); other floats and integers are
    clipped as before (OpenCV ``convertScaleAbs``)."""
    if arr.dtype == np.uint16:
        return (arr / 257).astype(np.uint8)
    if np.issubdtype(arr.dtype, np.floating):
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        if arr.size and float(arr.max()) <= 1.0:
            return np.clip(np.rint(arr * 255.0), 0, 255).astype(np.uint8)
    return cv2.convertScaleAbs(arr)


def apply_orientation(img: Image.Image, orientation: int) -> Image.Image:
    """Remark 118 (audit B13): one orientation function for the HEIF / clipboard and the OpenCV branches."""
    transpose = ORIENTATION_TRANSPOSE.get(orientation)
    return img.transpose(transpose) if transpose is not None else img


def _normalize(img: Image.Image) -> Image.Image:
    try:
        orientation = img.getexif().get(0x0112, 1)
    except Exception:  # broken EXIF must not stop loading
        log.debug("exif orientation failed", exc_info=True)
        orientation = 1
    img = apply_orientation(img, orientation) if orientation in ORIENTATION_TRANSPOSE else img.copy()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    return img


# Remark 54 (2026-11-18): 72 DPI is what cameras, phones and screenshots write when they know nothing
# about the paper (p3.jpg gave 393 × 273 mm).  72 and lower count as «no DPI» (300 DPI fallback,
# «Как в исходнике» shows the no-DPI line); so do absurd values above 4800.
MIN_TRUSTED_DPI = 72.0
MAX_TRUSTED_DPI = 4800.0


def plausible_dpi(value) -> Optional[float]:
    try:
        v = float(value)
    except (TypeError, ValueError):
        log.debug("plausible_dpi: (TypeError, ValueError) caught", exc_info=True)   # remark 81
        return None
    if not math.isfinite(v) or v <= MIN_TRUSTED_DPI + 0.5 or v > MAX_TRUSTED_DPI:
        return None
    return v


def read_dpi(img: Image.Image) -> Optional[float]:
    """DPI stored in the file, or None when the photo has no (believable) DPI data."""
    dpi = img.info.get("dpi")
    if isinstance(dpi, (tuple, list)):
        return plausible_dpi(dpi[0]) if dpi else None
    if isinstance(dpi, (int, float)):
        return plausible_dpi(dpi)
    return None


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_META_CHUNKS = {b"eXIf", b"tEXt", b"zTXt", b"iTXt"}     # EXIF and text (raw EXIF profile, XMP) chunks


def png_meta_after_idat(path: Path) -> bool:
    """Remark 101 (audit C3): does the PNG keep EXIF / text chunks after its image data?  Pillow reads those
    only by decoding all the pixels (PngImageFile.getexif → load), so only then the slow way is needed.
    Walks the chunk headers without reading the data; anything unusual → True (the old, slow way)."""
    try:
        with open(path, "rb") as f:
            if f.read(8) != PNG_SIGNATURE:
                return True
            seen_idat = False
            while True:
                head = f.read(8)
                if len(head) < 8:
                    return True                       # truncated: let Pillow decide, as before
                ctype = head[4:8]
                if ctype == b"IEND":
                    return False
                if ctype == b"IDAT":
                    seen_idat = True
                elif seen_idat and ctype in PNG_META_CHUNKS:
                    return True
                f.seek(int.from_bytes(head[:4], "big") + 4, 1)   # chunk data + CRC
    except OSError:
        log.debug("png_meta_after_idat: OSError caught for %s", path, exc_info=True)   # remark 81
        return True


def _orientation(meta: Image.Image, path: Path) -> int:
    """EXIF orientation (1 = as stored).  Remark 101: a PNG whose metadata all stands before the image data is
    read from ``meta.info`` without decoding the pixels (OpenCV decodes them once afterwards)."""
    if meta.format == "PNG" and not png_meta_after_idat(path):
        return Image.Image.getexif(meta).get(0x0112, 1)
    return meta.getexif().get(0x0112, 1)


# Remark 132: a JPEG bigger than the working copy is decoded already reduced (libjpeg DCT scaling 1/2, 1/4, 1/8),
# never below the working size, so a 48 MP photo no longer needs a full-size decode.  The image then carries
# the size of the photo as stored (upright) in ``info[SOURCE_SIZE_KEY]``; prepare_photo keeps the same scale,
# working size and DPI as for a full decode.
SOURCE_SIZE_KEY = "se_source_size"
JPEG_REDUCED_FLAGS = {2: cv2.IMREAD_REDUCED_COLOR_2, 4: cv2.IMREAD_REDUCED_COLOR_4, 8: cv2.IMREAD_REDUCED_COLOR_8}


def jpeg_reduction(size: Tuple[int, int], max_side: Optional[int]) -> int:
    """Largest DCT reduction (1, 2, 4, 8) that keeps the longer side at or above ``max_side``."""
    if not max_side:
        return 1
    longer = max(size)
    for f in (8, 4, 2):
        if longer // f >= max_side:
            return f
    return 1


def working_target(size: Tuple[int, int], max_side: Optional[int]) -> Optional[Tuple[int, int]]:
    """Remark 143: the working size (as in processing.prepare_photo) when ``size`` is bigger, else None."""
    w, h = size
    if not max_side or max(w, h) <= max_side:
        return None
    s = max_side / max(w, h)
    return max(1, round(w * s)), max(1, round(h * s))


PILLOW_REDUCE_MODES = {"RGB", "RGBA", "L", "LA"}


def _exif_orientation(img: Image.Image) -> int:
    try:
        return img.getexif().get(0x0112, 1)
    except Exception:  # broken EXIF must not stop loading
        log.debug("exif orientation failed", exc_info=True)
        return 1


def _reduced_by_pillow(pil: Image.Image, target: Tuple[int, int], orientation: int) -> Image.Image:
    """Remark 143: decode and reduce to ``target`` in one go (Pillow keeps only the full-size decode; RGBA is
    reduced premultiplied, so hidden pixels leave no fringe), then turn upright.  The stored size, upright,
    goes to ``info[SOURCE_SIZE_KEY]``."""
    w, h = pil.size
    img = pil.resize(target, Image.Resampling.LANCZOS)     # no reducing_gap: no big in-between copy
    if img.mode in ("L", "LA"):
        img = img.convert("RGBA" if img.mode == "LA" else "RGB")
    if orientation in ORIENTATION_TRANSPOSE:
        img = apply_orientation(img, orientation)
    img.info[SOURCE_SIZE_KEY] = (h, w) if orientation in (5, 6, 7, 8) else (w, h)
    return img


def _onto_white(bgra: np.ndarray) -> np.ndarray:
    """BGRA (8 or 16 bit) on white paper → BGR of the same depth (remark 143, before the reduction)."""
    top = 65535 if bgra.dtype == np.uint16 else 255
    wide = np.uint64 if top == 65535 else np.uint32
    out = np.empty(bgra.shape[:2] + (3,), bgra.dtype)
    for y in range(0, bgra.shape[0], 256):              # in strips: no full-size wide copy
        part = bgra[y:y + 256]
        alpha = part[:, :, 3:4].astype(wide)
        out[y:y + 256] = (part[:, :, :3].astype(wide) * alpha + top * (top - alpha)) // top
    return out


def source_size(img: Image.Image) -> Tuple[int, int]:
    """Size of the photo as stored (upright), also for a reduced decode (remark 132)."""
    return tuple(img.info.get(SOURCE_SIZE_KEY, img.size))


def load_image(path: Path, max_side: Optional[int] = None) -> Tuple[Image.Image, Optional[float]]:
    """Load an approved format. Returns (RGB/RGBA image, DPI or None). Raises ImageLoadError.
    ``max_side`` (remark 132): the working size the caller needs — a larger JPEG may come back reduced
    (never below it), with the stored size in ``info[SOURCE_SIZE_KEY]``; see :func:`source_size`.
    Remark 143: any other format (and a JPEG that can't be DCT-reduced) larger than ``max_side`` is reduced to the
    working size right after decoding, before any copy is made; a photo above :data:`MAX_PIXELS` raises
    :class:`ImageTooLargeError` before its pixels are decoded."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_EXT:
        raise ImageLoadError(path.name)
    size = None                      # remark 153: the size from the header, for the «too large» message
    try:
        if suffix in HEIF_EXT:
            if not heif_available():
                raise ImageLoadError(path.name)
            pil = _open(path)
            size = pil.size
            check_pixels(path.name, *pil.size)
            dpi = read_dpi(pil)
            target = working_target(pil.size, max_side)
            if target and pil.mode in PILLOW_REDUCE_MODES:      # remark 143
                return _reduced_by_pillow(pil, target, _exif_orientation(pil)), dpi
            pil.load()
            return _normalize(pil), dpi
        # DPI and EXIF orientation are read with Pillow (metadata only), pixels with OpenCV.
        dpi = None
        orientation = 1
        stored, reduce = None, 1
        try:
            with _open(path) as meta:
                size = meta.size
                check_pixels(path.name, *meta.size)           # remark 143: from the header, nothing decoded
                dpi = read_dpi(meta)
                orientation = _orientation(meta, path)
                if meta.format == "JPEG" and meta.mode in ("RGB", "L"):   # CMYK keeps the full decode
                    stored = meta.size
                    reduce = jpeg_reduction(stored, max_side)
                target = working_target(meta.size, max_side)
                if target and meta.format != "JPEG" and meta.mode in PILLOW_REDUCE_MODES:
                    # remark 143: a big PNG / TIFF / BMP / WebP — Pillow decodes it once (OpenCV would need
                    # twice the full size) and it is reduced before anything else is made of it
                    return _reduced_by_pillow(meta, target, orientation), dpi
        except Image.DecompressionBombError as exc:          # remark 143: above 2 × MAX_PIXELS
            raise ImageTooLargeError(path.name, _bomb_pixels(exc)) from exc
        except (ImageTooLargeError, MemoryError):
            raise                       # remark 153: no second, heavier decode through OpenCV after MemoryError
        except Exception:
            log.debug("metadata read (or the reduced Pillow decode) failed for %s", path, exc_info=True)
        data = np.fromfile(str(path), dtype=np.uint8)
        arr = None
        if reduce > 1 and data.size:
            # the EXIF turn is applied below, as for the full decode
            arr = cv2.imdecode(data, JPEG_REDUCED_FLAGS[reduce] | cv2.IMREAD_IGNORE_ORIENTATION)
            if arr is None or max(arr.shape[:2]) < max_side:
                log.debug("reduced JPEG decode unusable for %s, decoding in full", path)
                arr, reduce = None, 1
        if arr is None:
            arr = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data.size else None
        if arr is None:
            raise ImageLoadError(path.name)
        if np.issubdtype(arr.dtype, np.floating):
            arr = to_uint8(arr)         # remark 189: before the white backing / resize, which expect 0…255
        if reduce == 1:
            stored = None
            check_pixels(path.name, arr.shape[1], arr.shape[0])   # a header Pillow couldn't read
            target = working_target((arr.shape[1], arr.shape[0]), max_side)
            if target:                  # remark 143: reduced at once, the full-size array is dropped
                stored = (arr.shape[1], arr.shape[0])
                if arr.ndim == 3 and arr.shape[2] == 4:
                    arr = _onto_white(arr)  # as prepare_photo does, so no dark fringe from hidden pixels
                arr = cv2.resize(arr, target, interpolation=cv2.INTER_AREA)
        if arr.dtype != np.uint8:  # 16-bit PNG / TIFF, float TIFF
            arr = to_uint8(arr)
        if arr.ndim == 2:
            img = Image.fromarray(arr, "L").convert("RGB")
        elif arr.shape[2] == 4:
            img = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA), "RGBA")
        else:
            img = Image.fromarray(cv2.cvtColor(arr[:, :, :3], cv2.COLOR_BGR2RGB), "RGB")
        img = apply_orientation(img, orientation)
        if stored is not None:          # decoded or resized smaller than stored (remarks 132, 143)
            w, h = stored
            img.info[SOURCE_SIZE_KEY] = (h, w) if orientation in (5, 6, 7, 8) else (w, h)
        return img, dpi
    except ImageLoadError:
        raise
    except MemoryError as exc:
        # remark 153: a 16-bit / CMYK / palette scan under 500 MP can still need more memory than the PC has
        log.warning("not enough memory to load %s (%s)", path, "×".join(map(str, size)) if size else "size unknown",
                    exc_info=True)
        if size:
            raise ImageTooLargeError(path.name, max(1, round(size[0] * size[1] / 1e6))) from exc
        raise ImageLoadError(path.name) from exc
    except Exception as exc:
        log.warning("cannot load %s", path, exc_info=True)
        raise ImageLoadError(path.name) from exc


def load_image_bytes(data: bytes) -> Tuple[Image.Image, Optional[float]]:
    """Test hook (remark 106): used only by tests/test_processing.py; the clipboard is read with ImageGrab."""
    heif_available()
    try:
        pil = Image.open(io.BytesIO(data))
        pil.load()
    except Exception as exc:
        raise ImageLoadError("clipboard") from exc
    return _normalize(pil), read_dpi(pil)
