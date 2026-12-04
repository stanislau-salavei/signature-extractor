"""core/ruling.py: ruled lines under and through a signature (remark 72)."""
import cv2
import numpy as np
from PIL import Image
from PIL import ImageDraw

from core import processing as P
from core import ruling as R


PAPER = (246, 245, 241)


BLUE = (30, 45, 140)


PPM = 300 / 25.4


def _process(img, dpi=300.0):
    ph = P.prepare_photo(img, dpi, "t.png")
    return ph, P.process(ph, P.ProcessParams())


def _sig(d, ox=0, oy=0, color=BLUE, width=8):
    pts = [(400 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


# ------------------------------------------------------------------ 72
def _ruled(underline=False, own_stroke=False):
    im = Image.new("RGB", (1800, 700), PAPER)
    d = ImageDraw.Draw(im)
    _sig(d)
    if underline:           # ink-coloured ruler line far past both ends of the signature
        d.line((60, 330, 1740, 330), fill=BLUE, width=5)
    if own_stroke:          # the signature's own straight final stroke: starts inside the signature
        d.line((840, 300, 1060, 300), fill=BLUE, width=8)
    return im


def test_r72_ink_coloured_ruling_goes_crossings_stay_frame_is_the_signature():
    _, base = _process(_ruled())
    _, r = _process(_ruled(underline=True))
    bx, by, bw, bh = base.frame
    fx, fy, fw, fh = r.frame
    assert fx >= bx - 40 and fx + fw <= bx + bw + 40          # the line does not widen the frame
    assert r.mask[328:333, 60:300].sum() == 0 and r.mask[328:333, 1000:1740].sum() == 0
    assert r.stroke_count <= base.stroke_count + 1            # crossings kept: the signature is not cut apart
    assert r.mask.sum() >= 0.9 * base.mask.sum()
    assert "several" not in r.doubts


def test_r72_signatures_own_straight_stroke_stays():
    _, base = _process(_ruled())
    _, r = _process(_ruled(own_stroke=True))
    assert r.mask[296:305, 900:1050].sum() > 0.8 * 150 * 8      # the stroke is part of the signature
    assert r.frame[0] + r.frame[2] >= 1050


def test_r72_ruling_function_keeps_crossing_pixels():
    m = np.zeros((600, 1800), bool)
    m[300:305, 50:1750] = True                                   # ruling
    st = np.zeros((600, 1800), np.uint8)
    cv2.line(st, (850, 150), (950, 450), 1, 8)                  # a stroke crossing it
    m |= st > 0
    rl = R.ruling(m, PPM)
    assert rl is not None
    assert rl[300:305, 60:800].all() and rl[300:305, 1000:1740].all()
    assert not (rl & (st > 0))[300:305].any()                   # crossing pixels stay


def test_r72_short_line_inside_the_signature_is_not_ruling():
    m = np.zeros((600, 1800), bool)
    m[300:305, 700:1100] = True                                 # 34 mm, but no ink beyond: not lone, not past
    st = np.zeros((600, 1800), np.uint8)
    cv2.polylines(st, [np.array([[650 + 60 * k, 250 + (100 if k % 2 else 0)] for k in range(9)], np.int32)], False, 1, 8)
    m |= st > 0
    rl = R.ruling(m, PPM)
    assert rl is None or not rl[300:305, 720:1080].any()
