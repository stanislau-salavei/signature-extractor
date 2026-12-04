"""The ink colour (remark 136, from core/processing.py): Lab groups of the dark pixels, blue / violet ink
preferred over stamps and print (remarks 52, 55, 63–66), the hue gate and the «excluded colour» weight."""
from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING, Optional, Sequence, Tuple

import numpy as np


try:
    import cv2
except ImportError:  # pragma: no cover - cv2 is a hard requirement of the app
    logging.getLogger(__name__).debug("module: ImportError caught", exc_info=True)   # remark 81
    cv2 = None

if TYPE_CHECKING:
    from core.processing import Photo


def detect_ink_ex(photo: Photo, core_mask: np.ndarray) -> Tuple[Optional[Tuple[int, int, int]], bool, bool]:
    """Auto ink colour: (rgb or None, separated?, «the coloured group looked like a stamp») — remark 63: a clearly
    darker group of another colour was taken as the ink instead."""
    rgb, separated = _detect_ink_raw(photo, core_mask)
    if rgb is None or not separated:
        return rgb, separated, False
    darker = _darker_other_group(photo, core_mask, rgb)
    if darker is not None:
        return darker, True, True
    return rgb, separated, False


DARKER_L_GAP = 20.0        # remark 63: the other group is ≥ 20 L* darker than the found ink …
DARKER_HUE_GAP = 40.0      # … and of another hue (or grey) …
DARKER_SHARE = 0.3         # … and holds ≥ 0.3 of the ink-coloured strokes → it is the signature
DARKER_PERCENTILE = 5.0    # its darkest 5 % give the ink colour (like the eyedropper)
BLUE_MAX_L = 48.0          # remark 64: blue / violet is preferred only when it is dark (stamps: L* 56–58)
# remark 113 (audit B4): thresholds of the auto ink colour (t21s, remarks 52, 55, 63)
COLOR_CHROMA = 14.0        # a pixel with Lab chroma above this is coloured, below it is grey / black
INK_CHROMA_MIN = 10.0      # an ink colour with chroma below this has no hue to compare (remarks 63, 65, 48)
HUE_GATE_CHROMA = 12.0     # remarks 55 / 56: the hue gate works only for an ink at least this coloured
MIN_INK_PX = 60            # fewer ink pixels than this (or coloured / blue ones) say nothing about the colour
INK_SAMPLE_PX = 40000      # the colour is estimated on at most this many ink pixels (fixed seed)
GREY_SHARE = 0.06          # less coloured ink than this share → grey-black ink
BLUE_SHARE = 0.08          # remark 52: blue / violet wins when it is at least this share of the coloured ink
KMEANS_MIN_PX = 50         # two colour groups are looked for only with more coloured pixels than this


def _lab_l(rgb: Sequence[int]) -> float:
    return float(cv2.cvtColor(np.uint8([[list(rgb)]]), cv2.COLOR_RGB2LAB)[0, 0][0]) / 2.55


def _darker_other_group(photo: Photo, core_mask: np.ndarray, ink_rgb: Sequence[int]):
    """Remark 63: a coloured stamp is usually the biggest coloured group and lighter than the pen.  When a
    group of strokes ≥ 20 L* darker and of another hue holds ≥ 0.3 of the ink-coloured strokes, the
    darkest 5 % of that group is the ink.  Returns the rgb or None."""
    hue_t, chroma_t = lab_hue_chroma(ink_rgb)
    if chroma_t < INK_CHROMA_MIN:
        return None
    t_l = _lab_l(ink_rgb)
    lab = photo.lab
    L = lab[..., 0].astype(np.float32)[core_mask] / 2.55
    a = lab[..., 1].astype(np.float32)[core_mask] - 128.0
    b = lab[..., 2].astype(np.float32)[core_mask] - 128.0
    ch = np.hypot(a, b)
    dh = np.abs((np.degrees(np.arctan2(b, a)) - hue_t + 180.0) % 360.0 - 180.0)
    other = (L < t_l - DARKER_L_GAP) & ((ch < COLOR_CHROMA) | (dh > DARKER_HUE_GAP))
    ink_like = (ch >= COLOR_CHROMA) & (dh <= DARKER_HUE_GAP)
    n_other = int(other.sum())
    if n_other < MIN_INK_PX or n_other < DARKER_SHARE * max(1, int(ink_like.sum())):
        return None
    lo = L[other]
    sel = lo <= np.percentile(lo, DARKER_PERCENTILE)
    rgb = photo.rgb[core_mask][other][sel]
    return tuple(int(v) for v in np.median(rgb, axis=0))


def _detect_ink_raw(photo: Photo, core_mask: np.ndarray) -> Tuple[Optional[Tuple[int, int, int]], bool]:
    """Auto ink colour (t21s): Lab clustering of dark pixels.
    Returns (rgb of the coloured ink group or None, separated?).  ``separated`` is False when
    the signature colour can't be told apart from grey-black print."""
    idx = np.flatnonzero(core_mask)
    if idx.size < MIN_INK_PX:
        return None, False
    rng = np.random.default_rng(1)
    if idx.size > INK_SAMPLE_PX:
        idx = rng.choice(idx, INK_SAMPLE_PX, replace=False)
    lab = photo.lab.reshape(-1, 3)[idx].astype(np.float32)
    rgb = photo.rgb.reshape(-1, 3)[idx]
    chroma = np.sqrt((lab[:, 1] - 128) ** 2 + (lab[:, 2] - 128) ** 2)
    colored = chroma > COLOR_CHROMA
    share = float(colored.mean())
    if share < GREY_SHARE:  # practically everything is grey / black
        return tuple(int(v) for v in np.median(rgb, axis=0)), False
    # cluster the coloured pixels by hue (a, b) to find the dominant ink
    # remark 52: a stamp on the photo is usually the biggest coloured group — prefer blue / violet ink
    # (Lab hue −150…−30°) over red / orange when there is a fair amount of it
    hue = np.degrees(np.arctan2(lab[:, 2] - 128, lab[:, 1] - 128))
    blue = colored & (hue >= BLUE_HUE[0]) & (hue < BLUE_HUE[1])
    nb = int(blue.sum())
    if nb >= MIN_INK_PX and nb >= BLUE_SHARE * int(colored.sum()):
        blue_rgb = tuple(int(v) for v in np.median(rgb[blue], axis=0))
        if _lab_l(blue_rgb) <= BLUE_MAX_L:      # remark 64: a light blue group is a stamp, not a pen
            return blue_rgb, True
    ab = lab[colored][:, 1:3]
    k = 2 if ab.shape[0] > KMEANS_MIN_PX else 1
    if k == 2:
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
        cv2.setRNGSeed(12345)      # remark 76: repeatable clustering
        _, labels, centers = cv2.kmeans(ab, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
        labels = labels.ravel()
        best = int(np.argmax(np.bincount(labels, minlength=k)))
        sel = labels == best
    else:
        sel = np.ones(ab.shape[0], dtype=bool)
    ink_rgb = np.median(rgb[colored][sel], axis=0)
    return tuple(int(v) for v in ink_rgb), True


BLUE_HUE = (-150.0, -30.0)       # Lab hue angle of blue / violet ink (remark 52)
STAMP_HUE = (-30.0, 60.0)        # red / orange — stamp colours (remark 48, criterion 6)


def lab_hue_chroma(rgb: Sequence[int]) -> Tuple[float, float]:
    """(hue angle in degrees, chroma) of an RGB colour in OpenCV Lab."""
    t = cv2.cvtColor(np.uint8([[list(rgb)]]), cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)
    a, b = float(t[1]) - 128.0, float(t[2]) - 128.0
    return math.degrees(math.atan2(b, a)), math.hypot(a, b)


def _hue_gate(photo: Photo, target_rgb: Sequence[int]) -> Optional[np.ndarray]:
    """Remarks 55 / 56: with a clearly coloured auto ink, keep only pixels whose colour leans towards the
    ink hue — grey-black print (chroma ≈ 0) and red stamp lines (opposite hue) are dropped even when they
    are close in the plain Lab distance.  Chroma is measured along the ink hue, lightly smoothed."""
    _h, tc = lab_hue_chroma(target_rgb)
    if tc < HUE_GATE_CHROMA:
        return None
    t = cv2.cvtColor(np.uint8([[list(target_rgb)]]), cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)
    ta, tb = (float(t[1]) - 128.0) / tc, (float(t[2]) - 128.0) / tc
    lab = photo.lab.astype(np.float32)
    a = cv2.GaussianBlur(lab[..., 1] - 128.0, (0, 0), 1.0)
    b = cv2.GaussianBlur(lab[..., 2] - 128.0, (0, 0), 1.0)
    proj = a * ta + b * tb
    return np.clip((proj - 0.12 * tc) / (0.18 * tc), 0.0, 1.0)


EXCLUDE_SOFT = 6.0      # remark 66: soft edge (Lab units) between «ink» and «excluded colour»


def exclude_weight(photo: Photo, ink_rgb: Sequence[int], exclude_rgb: Sequence[int]) -> np.ndarray:
    """Remark 66 «Исключить цвет»: 0..1 — pixels closer (in Lab) to the excluded colour than to the ink go."""
    lab = photo.lab.astype(np.float32)
    ti = cv2.cvtColor(np.uint8([[list(ink_rgb)]]), cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)
    ts = cv2.cvtColor(np.uint8([[list(exclude_rgb)]]), cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)
    di = np.sqrt(((lab - ti) ** 2).sum(axis=-1))
    ds = np.sqrt(((lab - ts) ** 2).sum(axis=-1))
    return np.clip(0.5 + (ds - di) / (2.0 * EXCLUDE_SOFT), 0.0, 1.0)


def _color_weight(photo: Photo, target_rgb: Sequence[int], tolerance: float) -> np.ndarray:
    """0..1 weight of pixels close to the ink colour in Lab (a/b weighted more than lightness)."""
    t = cv2.cvtColor(np.uint8([[list(target_rgb)]]), cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)
    lab = photo.lab.astype(np.float32)
    da = lab[..., 1] - t[1]
    db = lab[..., 2] - t[2]
    dl = (lab[..., 0] - t[0]) * 0.35
    dist = np.sqrt(da * da + db * db + dl * dl)
    return np.clip(1.0 - (dist - tolerance) / (tolerance * 0.6), 0.0, 1.0)
