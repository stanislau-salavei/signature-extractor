"""Remark 162 (approved mockup r162): PNG, SVG and DXF all off — the preview box shows only a centred muted hint."""
from __future__ import annotations

import pytest

from tests.ui_helpers import current_dialog, open_photo, pump, signature_sheet
from ui.theme import S, Theme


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
    yield app, pg
    for c in ("PNG", "DXF"):
        pg.toggle_format(c, True)
    pg.toggle_format("SVG", False)
    pump(app, 30)


def _texts(box):
    return [(box.itemcget(i, "text"), box.itemcget(i, "fill"), box.itemcget(i, "width"), box.coords(i))
            for i in box.find_all() if box.type(i) == "text"]


def test_r162_hint_instead_of_the_frame(page, monkeypatch):
    app, pg = page
    box = pg.preview.box
    calls = []
    for name in ("_draw_png", "_draw_vector", "_draw_badge"):
        monkeypatch.setattr(box, name, lambda *a, _n=name, **k: calls.append(_n) or False)
    for c in ("PNG", "SVG", "DXF"):
        pg.toggle_format(c, False)
    pump(app, 60)
    calls.clear()
    box.redraw()
    assert calls == []                                          # no grid / frame / caption / dims / badge
    texts = _texts(box)
    assert len(texts) == 1
    text, fill, width, (x, y) = texts[0]
    assert text == app.t("export.preview.no_format") == "Выберите хотя бы один формат: PNG, SVG или DXF"
    assert fill.lower() == Theme.c("muted").lower()
    assert float(width) == pytest.approx(S(box.lw - 48), abs=1)
    assert x == pytest.approx(S(box.lw / 2), abs=1) and y == pytest.approx(S(box.lh / 2), abs=1)
    assert not pg.preview.tabs.visible


def test_r162_one_format_brings_the_preview_back(page):
    app, pg = page
    for c in ("PNG", "SVG", "DXF"):
        pg.toggle_format(c, False)
    pump(app, 40)
    pg.toggle_format("PNG", True)
    pump(app, 60)
    pg.preview.box.redraw()
    assert all(t[0] != app.t("export.preview.no_format") for t in _texts(pg.preview.box))


def test_r162_texts():
    from pathlib import Path

    from core.i18n import I18n
    i = I18n(Path(__file__).resolve().parents[1] / "i18n" / "strings_ru_en.csv", "en")
    assert i.t("export.preview.no_format") == "Select at least one format: PNG, SVG or DXF"
