"""Remark 160: while the PNG for a new «Поле рамки» / size is made, the previous one of the same photo stays
in the preview (scaled into the new frame) instead of an empty grid; the exact one replaces it."""
from __future__ import annotations

import pytest

from core import export as ex
from tests.ui_helpers import current_dialog, open_photo, pump, signature_sheet


@pytest.fixture
def page(app, tmp_path):
    while current_dialog() is not None:
        current_dialog().close()
    if app.settings_open:
        app.close_settings()
    open_photo(app, [signature_sheet(tmp_path / "e.png")])
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=10)
    pg = app.export_page
    keys = [k for k, _ in pg.size_options()]
    pg.select_size_index(keys.index(ex.SIZE_15X5))
    pg.tab = "PNG"
    assert pg.apply_margin("0,1")
    assert pump(app, until=lambda: pg.png_ready(pg.geometry_safe()), timeout=15)
    return app, pg


def _drawn(pg, monkeypatch):
    calls = []
    box = pg.preview.box
    real = box._draw_png
    monkeypatch.setattr(box, "_draw_png", lambda img, *f: calls.append(f) or real(img, *f))
    box.draw()
    return calls


def test_r160_previous_png_stays_while_the_new_margin_renders(page, monkeypatch):
    app, pg = page
    old_png = pg.model.png
    assert pg.apply_margin("0,5")                 # the PNG job is only scheduled (40 ms) — not ready yet
    g = pg.geometry_safe()
    assert not pg.png_ready(g) and pg.model.png is old_png
    calls = _drawn(pg, monkeypatch)
    assert len(calls) == 1                       # drawn, not an empty grid
    assert pg.tag_text(g) is None                 # the size badge waits for the exact PNG (as before)
    assert pump(app, until=lambda: pg.png_ready(pg.geometry_safe()), timeout=15)
    assert pg.model.png is not old_png and pg.tag_text(pg.geometry_safe())
    assert len(_drawn(pg, monkeypatch)) == 1     # the exact PNG now


def test_r160_previous_png_follows_a_new_size_frame(page, monkeypatch):
    app, pg = page
    keys = [k for k, _ in pg.size_options()]
    pg.select_size_index(keys.index(ex.SIZE_ORIGINAL))
    g = pg.geometry_safe()
    if pg.png_ready(g):
        pytest.skip("the size choice rendered synchronously")
    calls = _drawn(pg, monkeypatch)
    assert len(calls) == 1
    fx, fy, fw, fh = calls[0]
    assert fw / fh == pytest.approx(g.file_w_mm / g.file_h_mm, rel=1e-6)   # the new frame, not the old one


def test_r160_no_png_of_another_photo(page, monkeypatch):
    app, pg = page
    pg.model.reset()                               # a new photo: nothing to keep
    assert pg.apply_margin("0,3")
    assert not pg.model.png_of_source(pg.source)
    assert _drawn(pg, monkeypatch) == []
    assert pump(app, until=lambda: pg.png_ready(pg.geometry_safe()), timeout=15)
