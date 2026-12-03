"""Remark 123: turning the photo on screen 2 by 90° steps (no Tk).

The rotation is applied on top of the EXIF orientation (``core.processing.load_image`` already shows the
photo upright).  The crop frame and the eraser strokes of ``core.batch.EditState`` are kept in the
coordinates of the turned photo, so a turn maps them with the photo.  Angles are clockwise degrees
(0, 90, 180, 270); ``turns`` are quarter turns, clockwise positive."""
from __future__ import annotations

from dataclasses import replace
from typing import Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from core import processing as P

Size = Tuple[int, int]
Frame = Tuple[int, int, int, int]


def norm_angle(angle: int) -> int:
    """0, 90, 180 or 270."""
    return (int(angle) // 90 * 90) % 360


def quarter_turns(angle: int) -> int:
    """Clockwise quarter turns 0..3 for ``angle``."""
    return norm_angle(angle) // 90


def turned_size(size: Size, turns: int) -> Size:
    w, h = size
    return (h, w) if turns % 2 else (w, h)


def turn_point(x: float, y: float, size: Size, turns: int) -> Tuple[float, float]:
    """A pixel position (as used by the eraser, pixel index space) after ``turns`` clockwise quarter turns
    of a photo of ``size``."""
    w, h = size
    for _ in range(turns % 4):
        x, y = h - 1 - y, x
        w, h = h, w
    return x, y


def turn_frame(frame: Optional[Frame], size: Size, turns: int) -> Optional[Frame]:
    """A crop frame (x, y, w, h — pixel edges) after ``turns`` clockwise quarter turns.  None (automatic
    frame) stays None: the frame is found again on the turned photo."""
    if frame is None:
        return None
    x, y, fw, fh = frame
    w, h = size
    for _ in range(turns % 4):
        x, y, fw, fh = h - y - fh, x, fh, fw
        w, h = h, w
    return int(x), int(y), int(fw), int(fh)


def turn_strokes(strokes: Sequence[P.EraserStroke], size: Size, turns: int) -> tuple:
    """Eraser strokes after ``turns`` clockwise quarter turns (radius unchanged)."""
    if turns % 4 == 0:
        return tuple(strokes)
    return tuple(P.EraserStroke(tuple(turn_point(x, y, size, turns) for x, y in s.points), s.radius)
                 for s in strokes)


def _turn_array(a: np.ndarray, turns: int) -> np.ndarray:
    return np.ascontiguousarray(np.rot90(a, -(turns % 4)))   # np.rot90 turns counter-clockwise for k > 0


def oriented_photo(photo: P.Photo, angle: int) -> P.Photo:
    """``photo`` (any orientation) shown at ``angle`` relative to its upright (EXIF-corrected) copy."""
    base = photo.upright
    turns = quarter_turns(angle)
    if turns == 0:
        return base
    if photo.rotation == norm_angle(angle):
        return photo
    rgb = _turn_array(base.rgb, turns)
    lab = _turn_array(base.lab, turns)
    return replace(base, image=Image.fromarray(rgb), rgb=rgb, lab=lab, rotation=norm_angle(angle), base=base)


def turn_result(result: P.ProcessResult, size: Size, turns: int) -> P.ProcessResult:
    """The last result shown turned at once (the real processing of the turned photo follows), so the
    preview, the frame and the export source never mix two orientations."""
    turns %= 4
    if turns == 0:
        return result
    w_mm, h_mm = result.size_mm
    return replace(result, alpha=_turn_array(result.alpha, turns), mask=_turn_array(result.mask, turns),
                   frame=turn_frame(result.frame, size, turns), auto_frame=turn_frame(result.auto_frame, size, turns),
                   size_mm=(h_mm, w_mm) if turns % 2 else (w_mm, h_mm))
