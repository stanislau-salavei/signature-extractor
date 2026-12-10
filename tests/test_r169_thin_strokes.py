"""Remark 169: a signature exported by the app and opened again (~2 px aliased strokes on a transparent
background) must keep its centreline (DXF / SVG «Заданная толщина») at the default 15 × 5 mm.

Only a synthetic look-alike is used — no real signatures."""
from __future__ import annotations

import math

import numpy as np
import pytest
from PIL import Image, ImageDraw

cv2 = pytest.importorskip("cv2")

from core import export as ex  # noqa: E402
from core import processing as P  # noqa: E402


def _thin_signature(alpha: int = 225, under=(0, 0, 0)) -> Image.Image:
    """1 px blue strokes, binary alpha, like a PNG saved by the app and drawn small."""
    im = Image.new("RGBA", (600, 400), under + (0,))
    d = ImageDraw.Draw(im)
    ink = (0, 22, 255, alpha)
    d.line([(150 + 3.2 * t + 60 * math.sin(t / 9), 200 + 120 * math.sin(t / 13) * math.cos(t / 31))
            for t in range(110)], fill=ink, width=1)
    d.line([(330 + 70 * math.cos(a / 20), 160 + 110 * math.sin(a / 20)) for a in range(130)], fill=ink, width=1)
    d.line([(200, 330), (300, 300), (480, 250), (520, 230)], fill=ink, width=1)
    return im


def _length(cl) -> float:
    return sum(sum(math.dist(a, b) for a, b in zip(p, p[1:], strict=False)) for p, _ in cl.paths)


def _source(img):
    photo = P.prepare_photo(img, None, "thin.png")
    res = P.process(photo, P.ProcessParams())
    assert res.stroke_count >= 1
    return ex.source_from_result(res)


@pytest.mark.parametrize("alpha,under", [(225, (0, 0, 0)), (255, (0, 22, 255))])
def test_thin_strokes_keep_centerline_at_15x5(alpha, under):
    src = _source(_thin_signature(alpha, under))
    sw, sh = src.size_px
    geom = ex.compute_geometry(sw, sh, src.dpi, ex.size_choice_for_key(ex.SIZE_15X5, []), ex.DEFAULT_MARGIN_MM)
    tw, th = ex.centerline_bitmap_size(src, geom)
    assert ex.centerline_upscale(src, tw, th) > 1
    cl = ex.trace_centerline(src, geom)
    # the strokes are ~28 mm long at this size; before the fix 21 dots and 2.7 mm were left
    assert _length(cl) > 25.0
    assert len(cl.paths) <= 6
    for pts, _ in cl.paths:          # the paths stay inside the content box (mapping back is right)
        for x, y in pts:
            assert -0.05 <= x <= geom.file_w_mm + 0.05 and -0.05 <= y <= geom.file_h_mm + 0.05
    svg = ex.svg_stroke_document(cl, (0, 22, 255), 0.18)
    assert svg.count("<path") + svg.count("<polyline") >= 1


def test_wide_strokes_not_upscaled():
    """A normal photo (strokes ≥ 4 px at trace size) is traced exactly as before: factor 1."""
    m8 = np.zeros((200, 400), np.uint8)
    cv2.line(m8, (20, 100), (380, 60), 1, 9)
    m = m8 > 0
    assert 7.0 <= ex.stroke_width_px(m) <= 13.0
    src = ex.ExportSource(mask=m, dpi=300.0, has_dpi=True)
    assert ex.centerline_upscale(src, 400, 200) == 1


def test_stroke_width_estimate():
    assert ex.stroke_width_px(np.zeros((10, 10), bool)) == 0.0
    m = np.zeros((50, 50), bool)
    m[25, 5:45] = True
    assert ex.stroke_width_px(m) <= 2.0


def _line_source(thickness: int):
    m8 = np.zeros((300, 600), np.uint8)
    cv2.line(m8, (20, 150), (580, 90), 1, thickness)
    return ex.ExportSource(mask=m8 > 0, dpi=300.0, has_dpi=True)


def test_r173_upscale_boundary_at_3_5_px():
    """Remark 173: the trace is enlarged only below 3.5 px; the factor is still ⌈4 / width⌉ (≤ 4)."""
    assert ex.CENTERLINE_UPSCALE_BELOW_PX == 3.5 and ex.CENTERLINE_MIN_STROKE_PX == 4.0
    src = _line_source(1)
    w0 = ex.stroke_width_px(src.mask)             # ~1.9 px at the source size
    sw, sh = src.size_px

    def factor_at(width):                        # trace bitmap sized so the stroke is ``width`` px there
        tw = int(round(sw * width / w0))
        return ex.centerline_upscale(src, tw, max(1, int(round(sh * tw / sw))))

    assert factor_at(3.6) == 1
    assert factor_at(3.8) == 1                    # was 2 before remark 173
    assert factor_at(3.4) == 2                    # ⌈4 / 3.4⌉
    assert factor_at(3.0) == 2
    assert factor_at(1.9) == 3
    assert factor_at(0.9) == 4                    # capped at CENTERLINE_MAX_UPSCALE


def test_r173_two_px_source_lines_traced_at_1x_and_whole():
    """A 2 px line (≈ 3.8 px wide by the estimate) is no longer enlarged and still gives one piece."""
    src = _line_source(2)
    assert 3.5 <= ex.stroke_width_px(src.mask) < 4.0
    sw, sh = src.size_px
    assert ex.centerline_upscale(src, sw, sh) == 1
    geom = ex.compute_geometry(sw, sh, src.dpi, ex.size_choice_for_key(ex.SIZE_ORIGINAL, []), ex.DEFAULT_MARGIN_MM)
    cl = ex.trace_centerline(src, geom)
    assert len(cl.paths) == 1
    assert _length(cl) > 0.9 * math.hypot(560, 60) * 25.4 / 300
