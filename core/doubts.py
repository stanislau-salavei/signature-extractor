"""«Требует внимания» when the app is not sure (remark 48; remark 136, from core/processing.py)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, List, Optional, Sequence, Tuple

import numpy as np

from core.auto_frame import _components, _same_column_only
from core.ink import BLUE_HUE, COLOR_CHROMA, INK_CHROMA_MIN, STAMP_HUE, _lab_l, lab_hue_chroma

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 is a hard requirement of the app
    logging.getLogger(__name__).debug("module: ImportError caught", exc_info=True)   # remark 81
    cv2 = None

if TYPE_CHECKING:
    from core.processing import Photo


# --------------------------------------------------------------------------- remark 48: doubts
# «Требует внимания» also when the app is not sure (help.batch.attention_text); export is not blocked.
# Thresholds were checked on p3 / p4 (stamp, three signatures) and 59 clean Photoshop PNGs
# (/workspace/rewrite/r48_try/zip3_out).  Everything is measured in pixels and shares, not in mm.
DOUBT_CONTRAST = 45.0        # 1 pale: median stroke darkness − paper darkness (0…255)
DOUBT_FRAGMENTS = 40         # 2 busy background: more than 40 separate fragments …
DOUBT_FRAGMENT_MM2 = 1.0     # … counting only fragments larger than 1 mm² (remark 68: microtext, guilloche)
DOUBT_STAMP_L = 48.0         # 8 the auto ink is light (L* > 48) and blue — a stamp colour (remark 65)
DOUBT_CUT = 0.01             # 3 the frame cuts strokes: > 1 % of the ink of crossed strokes lies outside
DOUBT_FEW_SHARE = 0.001      # 4 too few strokes: < 0.1 % of the photo, or 1–2 fragments under 2 mm²
DOUBT_DENSITY = 0.25         # 5 strokes cover > 25 % of the frame
DOUBT_STAMP_SHARE = 0.25     # 6 stamp under the signature: red / orange lines ≥ 25 % of the signature ink
DOUBT_OTHER_GROUP = 0.25     # 7 several signatures: a stroke group outside the frame ≥ 0.25 of the chosen one
DOUBT_CODES = ("pale", "busy", "cut", "few", "dense", "stamp_ink", "several", "ink_stamp")


def assess_doubts(photo: Photo, dark: np.ndarray, mask: np.ndarray, frame: Tuple[int, int, int, int],
                  pre_frame: np.ndarray, auto_ink: Optional[Sequence[int]], auto_frame: bool = True,
                  core: Optional[np.ndarray] = None, stamp_like: bool = False,
                  lines: Optional[np.ndarray] = None, cells=None) -> Tuple[str, ...]:
    """Remark 48: the reasons the result looks doubtful.  ``mask`` = final signature mask, ``pre_frame`` =
    the same filters on the whole photo, ``auto_ink`` = the automatically found ink colour (None when the
    colour was picked by hand or the filter is off).  Criteria 3 and 7 are about the automatic frame and are
    skipped for a frame the user drew."""
    h, w = mask.shape
    fx, fy, fw, fh = frame
    ink = int(mask.sum())
    out: List[str] = []
    if ink == 0:
        return ()
    inside = np.zeros((h, w), dtype=bool)
    inside[fy:fy + fh, fx:fx + fw] = True
    paper = inside & ~mask
    # 1 pale
    if paper.any():
        contrast = float(np.median(dark[mask])) - float(np.median(dark[paper]))
        if contrast < DOUBT_CONTRAST:
            out.append("pale")
    # 2 busy background
    n, _l, st, _ = _components(mask)
    ppm = photo.work_dpi / 25.4
    if int(np.count_nonzero(st[1:, cv2.CC_STAT_AREA] > DOUBT_FRAGMENT_MM2 * ppm * ppm)) > DOUBT_FRAGMENTS:
        out.append("busy")
    # table borders (remark 67) are not strokes for criteria 3 and 7
    if lines is not None:
        pre_frame = pre_frame & ~lines
    # 3 the frame cuts strokes (the photo edge does not count: nothing is cut there)
    if auto_frame:
        pn, pl, _pst, _ = _components(pre_frame)
        crossing = np.unique(pl[pre_frame & inside])
        crossing = crossing[crossing != 0]
        if crossing.size:
            g = np.isin(pl, crossing) & pre_frame
            if float((g & ~inside).sum()) / max(1, int(g.sum())) > DOUBT_CUT:
                out.append("cut")
    # 4 too few strokes
    if ink < DOUBT_FEW_SHARE * w * h or (n - 1 <= 2 and ink < 2.0 * ppm * ppm):
        out.append("few")
    # 5 dense
    if ink / max(1, fw * fh) > DOUBT_DENSITY:
        out.append("dense")
    # 6 stamp: the ink found automatically has a stamp colour (red / orange), or the signature lies on a
    # stamp — dark red / orange lines inside the frame of at least DOUBT_STAMP_SHARE of the signature ink
    # (the colours were separated, but that is exactly where it can go wrong)
    if auto_ink is not None:
        hue, chroma = lab_hue_chroma(auto_ink)
        if chroma >= INK_CHROMA_MIN and STAMP_HUE[0] <= hue <= STAMP_HUE[1]:
            out.append("stamp_ink")
    if "stamp_ink" not in out and core is not None:
        sub = photo.lab[fy:fy + fh, fx:fx + fw].astype(np.float32)
        a, b = sub[..., 1] - 128.0, sub[..., 2] - 128.0
        hue_px = np.degrees(np.arctan2(b, a))
        red = core[fy:fy + fh, fx:fx + fw] & (np.hypot(a, b) >= COLOR_CHROMA) & (hue_px >= STAMP_HUE[0]) & (hue_px <= STAMP_HUE[1])
        if float(red.sum()) >= DOUBT_STAMP_SHARE * ink:
            out.append("stamp_ink")
    # 7 several signatures
    if auto_frame:
        k = max(3, int(round(ppm * 4.0)))
        mg = cv2.dilate(pre_frame.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        gn, gl, _gst, _ = _components(mg)
        per = np.bincount(gl[pre_frame], minlength=gn)
        per[0] = 0
        touching = np.unique(gl[pre_frame & inside])
        per[touching] = 0
        if cells is not None and per.max(initial=0) > 0:
            per = _same_column_only(per, gl, pre_frame, inside, cells)
        if per.max(initial=0) >= DOUBT_OTHER_GROUP * ink:
            out.append("several")
    # 8 the ink looks like a stamp (remark 65): a darker group was taken instead of a stamp-coloured one
    # (remark 63), or the auto ink is light blue.  Criterion 6 stays red / orange only.
    if auto_ink is not None:
        hue, chroma = lab_hue_chroma(auto_ink)
        if stamp_like or (chroma >= INK_CHROMA_MIN and BLUE_HUE[0] <= hue <= BLUE_HUE[1] and _lab_l(auto_ink) > DOUBT_STAMP_L):
            out.append("ink_stamp")
    return tuple(out)
