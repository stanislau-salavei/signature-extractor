"""Reading photos (remark 136, from core/processing.py): supported files, the 50 MB limit, EXIF orientation,
DPI, HEIC through pi-heif and the reduced JPEG decode of remark 132."""
from __future__ import annotations

import io
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image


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


class ImageLoadError(Exception):
    """File is damaged or is not a supported image (dialog 29)."""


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


def scan_inputs(paths: Sequence[Path]) -> ScanResult:
    """Sort dropped / opened paths into photos, non-photos and files over 50 MB.
    Folders are expanded (one level, sorted by name), hidden files are ignored."""
    res = ScanResult()
    for p in paths:
        p = Path(p)
        if p.is_dir():
            try:
                children = sorted((c for c in p.iterdir() if c.is_file() and not c.name.startswith(".")),
                                  key=lambda c: c.name.lower())
            except OSError:
                log.warning("cannot list folder %s", p, exc_info=True)
                continue
            items = children
        else:
            items = [p]
        for f in items:
            if not is_supported_image(f):
                res.skipped_other.append(f)
            elif file_too_large(f):
                res.too_large.append(f)
            else:
                res.photos.append(f)
    return res


# EXIF orientation → the turn that shows the photo upright (the table of ImageOps.exif_transpose)
ORIENTATION_TRANSPOSE = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
                         4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
                         6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
                         8: Image.Transpose.ROTATE_90}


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


def source_size(img: Image.Image) -> Tuple[int, int]:
    """Size of the photo as stored (upright), also for a reduced decode (remark 132)."""
    return tuple(img.info.get(SOURCE_SIZE_KEY, img.size))


def load_image(path: Path, max_side: Optional[int] = None) -> Tuple[Image.Image, Optional[float]]:
    """Load an approved format. Returns (RGB/RGBA image, DPI or None). Raises ImageLoadError.
    ``max_side`` (remark 132): the working size the caller needs — a larger JPEG may come back reduced
    (never below it), with the stored size in ``info[SOURCE_SIZE_KEY]``; see :func:`source_size`."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_EXT:
        raise ImageLoadError(path.name)
    try:
        if suffix in HEIF_EXT:
            if not heif_available():
                raise ImageLoadError(path.name)
            pil = Image.open(path)
            pil.load()
            return _normalize(pil), read_dpi(pil)
        # DPI and EXIF orientation are read with Pillow (metadata only), pixels with OpenCV.
        dpi = None
        orientation = 1
        stored, reduce = None, 1
        try:
            with Image.open(path) as meta:
                dpi = read_dpi(meta)
                orientation = _orientation(meta, path)
                if meta.format == "JPEG" and meta.mode in ("RGB", "L"):   # CMYK keeps the full decode
                    stored = meta.size
                    reduce = jpeg_reduction(stored, max_side)
        except Exception:
            log.debug("metadata read failed for %s", path, exc_info=True)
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
        if arr.dtype != np.uint8:  # 16-bit PNG / TIFF
            arr = (arr / 257).astype(np.uint8) if arr.dtype == np.uint16 else cv2.convertScaleAbs(arr)
        if arr.ndim == 2:
            img = Image.fromarray(arr, "L").convert("RGB")
        elif arr.shape[2] == 4:
            img = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA), "RGBA")
        else:
            img = Image.fromarray(cv2.cvtColor(arr[:, :, :3], cv2.COLOR_BGR2RGB), "RGB")
        img = apply_orientation(img, orientation)
        if reduce > 1:
            w, h = stored
            img.info[SOURCE_SIZE_KEY] = (h, w) if orientation in (5, 6, 7, 8) else (w, h)
        return img, dpi
    except ImageLoadError:
        raise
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
