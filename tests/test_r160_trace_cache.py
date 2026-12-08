"""Remark 160: the centreline is traced once per photo and bitmap size and only mapped to millimetres for a
new «Поле рамки» / size — the saved DXF and SVG «линия» stay byte-identical to tracing again."""
from __future__ import annotations

import math
import re

import numpy as np
import pytest

from core import export as ex
from core.centerline import centerline_paths
from core.export_preview import ExportPreviewModel, geom_key

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None
from PIL import Image


def _old_trace_centerline(source, geom):
    """The code of ``trace_centerline`` before remark 160 (verbatim) — the reference."""
    ppm = ex._trace_resolution(source, geom)
    tw = max(1, int(round(geom.content_w_mm * ppm)))
    th = max(1, int(round(geom.content_h_mm * ppm)))
    alpha = np.asarray(Image.fromarray(source.mask.astype(np.uint8) * 255, "L").resize((tw, th), Image.Resampling.LANCZOS))
    if cv2 is not None:
        alpha = cv2.GaussianBlur(alpha, (0, 0), 0.8)
    bm = alpha >= int(round(255 * ex.TRACE_THRESHOLD))
    ppm_x, ppm_y = tw / geom.content_w_mm, th / geom.content_h_mm
    ox, oy = geom.offset_mm
    paths = []
    for pts, closed in centerline_paths(bm):
        paths.append(([(ox + x / ppm_x, oy + y / ppm_y) for x, y in pts], closed))
    return ex.Centerline(paths, geom.file_w_mm, geom.file_h_mm)


_VOLATILE = re.compile(rb"(\$TD(?:CREATE|UPDATE)\r?\n *40\r?\n)[0-9.]+|\{[0-9A-F-]{36}\}|@ \d{4}-[0-9T:.+-]+")


def _dxf(cl, lw) -> bytes:
    """DXF bytes without what ezdxf changes on every save (creation / update time, file GUIDs) —
    two saves of the very same drawing differ only there, before and after remark 160."""
    return _VOLATILE.sub(b"*", ex.dxf_bytes(ex.dxf_document(cl, (20, 30, 120), lw)))


def _norm(outputs: dict) -> dict:
    return {k: _VOLATILE.sub(b"*", v) if k == "DXF" else v for k, v in outputs.items()}


def test_r160_dxf_differs_only_in_the_volatile_header():
    cl = ex.Centerline([([(1.0, 1.0), (2.5, 2.0)], False)], 5.0, 5.0)
    a, b = ex.dxf_bytes(ex.dxf_document(cl, (0, 0, 0), 0.1)), ex.dxf_bytes(ex.dxf_document(cl, (0, 0, 0), 0.1))
    assert _VOLATILE.sub(b"*", a) == _VOLATILE.sub(b"*", b) and b"$TDCREATE" in a


def _wave(w, h, stroke):
    m = np.zeros((h, w), dtype=bool)
    yy, xx = np.mgrid[0:h, 0:w]
    for x0 in range(20, w - 20, 2):
        y = h / 2 + (h / 3) * math.sin(x0 / (w / 17.0))
        m |= (xx - x0) ** 2 + (yy - y) ** 2 <= (stroke / 2) ** 2
    return m


@pytest.fixture(scope="module", params=["small", "large"])
def source(request):
    if request.param == "small":      # 300 dpi photo: «Как в исходнике» traces at 20 px/mm (upsampled)
        big = np.zeros((300, 700), dtype=bool)
        big[40:240, 50:650] = _wave(600, 200, 7)
        return ex.source_from_mask(big, 300, (20, 30, 120), "IMG_1")
    big = np.zeros((1300, 3600), dtype=bool)   # wide photo: hits the 3000 px trace cap
    big[50:1250, 100:3500] = _wave(3400, 1200, 14)
    return ex.source_from_mask(big, 600, (20, 30, 120), "IMG_2")


SIZES = [ex.SizeChoice("box", 15.0, 5.0, True), ex.SizeChoice("box", 40.0, 20.0),
         ex.SizeChoice("box", 128.2, 60.0), ex.SizeChoice.original()]
MARGINS = [0.0, 0.1, 0.5, 2.0, 20.0]


def _geoms(source):
    sw, sh = source.size_px
    out = []
    for size in SIZES:
        for m in MARGINS:
            try:
                g = ex.compute_geometry(sw, sh, source.dpi, size, m)
            except (ValueError, ZeroDivisionError):
                continue
            if g.content_w_mm > 0 and g.content_h_mm > 0:
                out.append((size, m, g))
    return out


def test_r160_cached_trace_is_identical_to_tracing_again(source, monkeypatch):
    calls = []
    real = ex.centerline_pixel_paths
    monkeypatch.setattr(ex, "centerline_pixel_paths", lambda *a: calls.append(a[1:]) or real(*a))
    cache: dict = {}
    geoms = _geoms(source)
    assert len(geoms) >= 14
    for _size, _m, g in geoms + geoms[::-1]:          # every geometry after others filled the cache
        old = _old_trace_centerline(source, g)
        new = ex.trace_centerline(source, g, cache)
        assert new.paths == old.paths and (new.file_w_mm, new.file_h_mm) == (old.file_w_mm, old.file_h_mm)
        for lw in (0.01, 0.18, 0.5, 5.0):
            assert _dxf(new, lw) == _dxf(old, lw)
            assert ex.svg_stroke_document(new, (20, 30, 120), lw) == ex.svg_stroke_document(old, (20, 30, 120), lw)
    sizes = {ex.centerline_bitmap_size(source, g) for _, _, g in geoms}
    assert set(calls) == sizes                             # traced again only for a new bitmap size
    assert len(calls) < 2 * len(geoms)                     # (LRU of 4: the reverse pass reuses the last ones)


def test_r160_margin_and_box_keep_the_bitmap_when_the_photo_sets_the_resolution(source):
    """Wherever the photo has ≥ 20 px/mm in the box (remark 40: its own resolution, capped at 3000 px) the
    bitmap does not depend on the margin or the box, so a new one never traces again.  Below that the
    bitmap is upsampled to 20 px/mm of the content and a new margin needs a new trace (as before)."""
    sw, sh = source.size_px
    own = {ex.centerline_bitmap_size(source, g) for _, _, g in _geoms(source) if sw / g.content_w_mm >= 20}
    assert len(own) == 1 and own <= {(sw, sh), (3000, round(3000 * sh / sw))}


def test_r160_preview_model_reuses_the_trace_and_save_bytes_match(source, monkeypatch):
    calls = []
    real = ex.centerline_pixel_paths
    monkeypatch.setattr(ex, "centerline_pixel_paths", lambda *a: calls.append(1) or real(*a))
    model = ExportPreviewModel()
    sw, sh = source.size_px
    size = ex.SizeChoice("box", 40.0, 20.0)
    for m in (0.1, 0.2, 0.3, 0.5, 2.0):
        g = ex.compute_geometry(sw, sh, source.dpi, size, m)
        model.set_trace(model.trace_job(source, g, ("DXF", "SVG"), "stroke")())
        assert model.trace[0] == geom_key(source, g)
        job = ex.ExportJob(source, size, m, (20, 30, 120), 600, ("DXF", "SVG"), 0.25, "stroke", 0.3)
        old = _norm(ex.build_outputs(job, centerline=_old_trace_centerline(source, g)))
        assert _norm(ex.build_outputs(job, centerline=model.centerline)) == old
        n = len(calls)
        assert _norm(ex.build_outputs(job)) == old            # save without a ready preview trace: traces itself
        assert len(calls) == n + 1
        del calls[n:]
    assert len(calls) == len({ex.centerline_bitmap_size(source, ex.compute_geometry(sw, sh, source.dpi, size, m))
                              for m in (0.1, 0.2, 0.3, 0.5, 2.0)})
    model.reset()
    assert model.cl_cache == {}
