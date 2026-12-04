"""core/export_preview.py: traces and the PNG preview cache of screen 3."""

import numpy as np
import pytest


# ================================================================== 96 + 116: plates, 97: photo cache
def _cases():
    import random
    rnd = random.Random(5)
    cols = ["#FFFFFF", "#F3F3F3", "#0067C0", "#E5E5E5", None]
    for _ in range(40):
        w, h = rnd.choice([rnd.uniform(5, 40), rnd.uniform(40, 700)]), rnd.choice([rnd.uniform(5, 40), rnd.uniform(40, 700)])
        yield w, h, dict(radius=rnd.choice([0, 4, 8, min(w, h) / 2]), fill=rnd.choice(cols), stroke=rnd.choice(cols),
                         stroke_w=rnd.choice([1, 1.5]), stroke_bottom=rnd.choice([None, "#000000"]),
                         stroke_top=rnd.choice([None, "#1F1F1F"]), bg=rnd.choice(cols),
                         fill_alpha=rnd.choice([1, 0.5]))


@pytest.mark.parametrize("factor", [1.0, 1.25, 1.5])
def test_r96_plate_same_pixels_as_whole_drawing(factor):
    from ui import gfx
    from ui.theme import Scale
    old = Scale.factor
    Scale.factor = factor
    try:
        for w, h, kw in _cases():
            st = gfx.ShapeStyle(**kw)
            W, H = max(1, int(round(w * factor))), max(1, int(round(h * factor)))
            try:
                whole = np.asarray(gfx._plate_px(W, H, st, (W, H)))
            except ValueError:          # degenerate tiny boxes fail in Pillow the same way as in 1.0
                continue
            assert np.array_equal(np.asarray(gfx.plate(w, h, st)), whole), (w, h, kw)
            assert np.array_equal(np.asarray(gfx.rrect(w, h, kw["radius"], kw["fill"], kw["stroke"], kw["stroke_w"],
                                                       kw["stroke_top"], kw["stroke_bottom"], bg=kw["bg"],
                                                       fill_alpha=kw["fill_alpha"])), whole)
        for w, h, r in [(1000, 600, 8), (300, 40, 14), (28, 28, 14), (700, 90, 2)]:
            W, H = int(round(w * factor)), int(round(h * factor))
            k = gfx.SS * factor
            seg = gfx._dash_segments(W * gfx.SS, H * gfx.SS, 1.5 * k, r * k, 4 * k, 4 * k)
            whole = np.asarray(gfx._dash_band(seg, 1.5 * k, "#0067C0", 0, 0, W, H, (W, H)))
            assert np.array_equal(np.asarray(gfx.dashed_rrect(w, h, r, "#0067C0")), whole), (w, h, r)
    finally:
        Scale.factor = old


def test_r96_large_plate_is_fast():
    import time
    from ui import gfx
    t = time.perf_counter()
    gfx.rrect(1000, 600, 8, "#FFFFFF", "#E5E5E5", bg="#F3F3F3")
    assert time.perf_counter() - t < 0.12


# ================================================================== 117, 103a, C8, B10: export preview model
@pytest.fixture(scope="module")
def ex_source():
    from core import export as ex
    m = np.zeros((300, 700), dtype=bool)
    m[100:110, 80:600] = True
    m[60:240, 300:312] = True
    return ex.source_from_mask(m, 300, (20, 30, 120), "IMG_1")


def test_r103_traces_only_what_formats_need(ex_source, monkeypatch):
    from core import export as ex
    from core import export_preview as EP
    assert EP.needed_traces(("PNG",), "original") == (False, False)
    assert EP.needed_traces(("SVG",), "original") == (True, False)
    assert EP.needed_traces(("SVG",), "stroke") == (False, True)
    assert EP.needed_traces(("PNG", "DXF"), "original") == (False, True)
    assert EP.needed_traces(("SVG", "DXF"), "original") == (True, True)
    calls = []
    real_o, real_c = ex.trace_outline, ex.trace_centerline
    monkeypatch.setattr(ex, "trace_outline", lambda *a: calls.append("o") or real_o(*a))
    monkeypatch.setattr(ex, "trace_centerline", lambda *a: calls.append("c") or real_c(*a))
    geom = ex.compute_geometry(*ex_source.size_px, ex_source.dpi, ex.SizeChoice.box(40, 15), 1.0)
    m = EP.ExportPreviewModel()
    gk = EP.geom_key(ex_source, geom)
    m.set_trace(m.trace_job(ex_source, geom, ("SVG",), "original", [("SVG", (0, 0, 0), 0.18, "original", 0.18)])())
    assert calls == ["o"] and m.trace_ready(gk, ("SVG",), "original") and not m.trace_ready(gk, ("DXF",), "original")
    assert m.vector_kb("SVG", (0, 0, 0), 0.18, "original", 0.18) == \
        ex.vector_sizes_kb(m.outline, None, (0, 0, 0))["SVG"]                       # C8: made in the job
    assert calls == ["o"]
    m.set_trace(m.trace_job(ex_source, geom, ("SVG", "DXF"), "original")())       # only the missing one
    assert calls == ["o", "c"] and m.trace_ready(gk, ("SVG", "DXF"), "stroke")
    assert m.vector_kb("DXF", (0, 0, 0), 0.18, "original", 0.18) == \
        ex.vector_sizes_kb(None, m.centerline, (0, 0, 0), 0.18)["DXF"]


def test_b10_preview_png_reused_only_for_same_file(ex_source):
    from core import export as ex
    from core import export_preview as EP
    size = ex.SizeChoice.box(40, 15)
    geom = ex.compute_geometry(*ex_source.size_px, ex_source.dpi, size, 1.0)
    m = EP.ExportPreviewModel()
    dpi = ex.effective_png_dpi(ex_source, size, 600)
    m.set_png(m.png_job(ex_source, geom, (20, 30, 120), dpi)())
    data = m.png_bytes_for(ex_source, geom, (20, 30, 120), dpi)
    job = ex.ExportJob(ex_source, size, 1.0, (20, 30, 120), 600, ("PNG",))
    assert data is not None and data == ex.build_outputs(job)["PNG"]
    assert ex.build_outputs(job, png=data)["PNG"] is data
    assert m.png_bytes_for(ex_source, geom, (20, 30, 121), dpi) is None
    assert m.png_bytes_for(ex_source, geom, (20, 30, 120), 300) is None
    g2 = ex.compute_geometry(*ex_source.size_px, ex_source.dpi, size, 2.0)
    assert m.png_bytes_for(ex_source, g2, (20, 30, 120), dpi) is None
