"""Screen 3 (ui/pages/export_page.py, ui/pages/export/*): cards, preview, remembered choices."""
from __future__ import annotations

import time


from core import export as ex


def test_ui_names_and_fallbacks(app):
    from ui.dialogs.colors import color_name, confirm_delete_color
    from ui.widgets.overlay import Popup
    assert color_name(app, "custom:404") == "Яркий синий"
    old = app.settings.data.copy()
    try:
        app.settings.data["custom_colors"] = [{"id": "9", "name": "Фиолетовый", "hex": "#5B3FA0"}]
        app.settings.data["default_color"] = "custom:9"
        dlg = confirm_delete_color(app, "custom:9")
        assert "По умолчанию станет Яркий синий" in "".join(t for ln in dlg.lines for t, _ in ln)
        dlg.close()
        app.settings.data["default_color"] = "black"
        dlg = confirm_delete_color(app, "custom:9")
        assert dlg.lines == []
        dlg.close()
        if not app.settings_open:
            app.open_settings()
        pump(app, 60)
        sp = app.settings_page
        app.settings.data["default_color"] = "custom:404"
        assert sp._default_color() == "bright_blue"
    finally:
        Popup.close_current()
        app.settings.data.clear()
        app.settings.data.update(old)
        if app.settings_open:
            app.close_settings()
        pump(app, 30)


def test_export_page_label_fallback(app):
    from ui.pages.export_page import ExportPage
    pg = app.export_page
    if pg is None:
        pg = ExportPage.__new__(ExportPage)          # color_label only needs app + color items
        pg.app = app
        pg.settings = app.settings
    pg.color_key = "custom:404"
    assert pg.color_label() == ("Яркий синий", "#1D3FBF")


def pump(app, ms=50, until=None, timeout=10.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def test_export_card_remembers_mode_in_last_export(app, tmp_path):
    """A quick change on screen 3 is remembered for the next export, the Settings default stays."""
    from tests.ui_helpers import open_photo, pump, signature_sheet
    open_photo(app, [signature_sheet(tmp_path / "a.png")])
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=15)
    page, s = app.export_page, app.settings
    default = s.get("svg_mode")
    other = next(m for m in ex.SVG_MODES if m != page.svg_mode)
    page.set_svg_mode(other)
    assert s.get("last_export")["svg_mode"] == other and s.get("svg_mode") == default
    s.set("last_export", {})
    page.remember()
    assert s.get("last_export")["svg_mode"] == other and s.get("svg_mode") == default


# ------------------------------------------------------------------ 31: screen 3 «Назад»
def test_export_back_button_is_secondary_like_screen_2(app, tmp_path):
    from tests.ui_helpers import descendants, open_photo, pump, signature_sheet
    from ui.widgets.controls import Button
    open_photo(app, [signature_sheet(tmp_path / "a.png")])
    pb = app.process_page.bar.back
    assert pb.kind == "secondary" and pb.icon_name == "arrow_left" and pb.label == "Назад"
    app.go_export()
    assert pump(app, until=lambda: app.page == "export", timeout=15)
    eb = app.export_page.bar.back
    assert eb.kind == "secondary" and eb.icon_name == "arrow_left" and eb.label == "Назад"
    assert not [w for w in descendants(app.export_page) if isinstance(w, Button) and w.kind == "ghost"]


def test_export_page_uses_effective_dpi_everywhere(settings_app, tmp_path, monkeypatch):
    """«Как в исходнике»: the size tag and the PNG cache key use the DPI really written, not the chosen one."""
    from tests.ui_helpers import open_photo, signature_sheet
    from tests.ui_helpers import pump as wait
    open_photo(settings_app, [signature_sheet(tmp_path / "a.png")])
    settings_app.go_export()
    assert wait(settings_app, until=lambda: settings_app.page == "export" and settings_app.export_page.source is not None, timeout=15)
    page = settings_app.export_page
    page.size_key, page.png_dpi, page.tab = ex.SIZE_ORIGINAL, 1200, "PNG"
    eff = page.png_eff_dpi()
    assert eff == ex.effective_png_dpi(page.source, page.size_choice(), 1200) < 1200
    geom = page.geometry_safe()
    monkeypatch.setattr(page, "png_ready", lambda g: True)
    monkeypatch.setattr(type(page.model), "png_kb", property(lambda m: 12))
    monkeypatch.setattr(type(page.model), "png_size_known", property(lambda m: True))
    w, h = ex.mm_to_px(geom.file_w_mm, eff), ex.mm_to_px(geom.file_h_mm, eff)
    assert page.tag_text(geom) == settings_app.t("export.file_tag", w=w, h=h, size=12)
    assert page._png_key(geom) == page.model.png_key(page.source, geom, tuple(page.current_rgb()), eff)
    assert page.c_png.dpi.labels == ["300", "600", "1200 DPI"]


def test_sizecard_x2_initialised_and_custom_row_fits(settings_app):
    from ui.pages import export_page as EP
    ep = settings_app.export_page
    assert hasattr(ep.c_size, "_x2")
    assert EP.CUSTOM_GAP == 16
    for lang in ("ru", "en"):
        settings_app.set_language_pref(lang)
        ep.size_key = ex.SIZE_CUSTOM
        ep.c_size.layout(0, 0, EP.LEFT_W)
        right = ep.c_size.h_box.lx + ep.c_size.h_box.natural_width()
        assert right <= EP.LEFT_W - 17, (lang, right)
    settings_app.set_language_pref("ru")
    ep.size_key = ex.SIZE_15X5


"""Remarks 46–58 (2026-11-18, «Вноси правки»): update «Отмена» width (46), Settings colour card (47),
«Требует внимания» for doubts (48), help texts (49), «Толщина DXF» (50), Export card order (51), blue ink
over a stamp (52), a separate flourish (53), DPI 72 (54), print / stamp next to blue ink (55, 56),
crossed strokes in the auto frame (57), swatches wrap + «Удалить цвет» on screen 3 (58)."""


def close_all():
    from ui.widgets.overlay import Popup
    while Popup.current is not None:
        Popup.close_current()


def settings(app):
    close_all()
    if not app.settings_open:
        app.open_settings()
    pump(app, 60)
    return app.settings_page


def test_r51_export_card_order(app):
    sp = settings(app)
    exp = dict(sp.groups)["shell.step.export"]
    assert exp == [sp.c_formats, sp.c_sizes, sp.c_margin, sp.c_color, sp.c_dpi, sp.c_svg, sp.c_dxf]


def test_r50_dxf_card_sets_the_default_and_screen3_remembers_quick_change(app):
    sp = settings(app)
    assert sp.dxf_line_box.get() == "0,18"
    assert str(sp.dxf_line_box.entry.cget("justify")) == "left"
    assert sp._apply_dxf_line("0,35") is True and app.settings.get("dxf_line_mm") == 0.35
    assert sp._apply_dxf_line("9") is False
    app.settings.set("last_export", {"dxf_line_mm": 0.5})
    assert ex.resolve_dxf_line(app.settings.get("last_export"), app.settings.get("dxf_line_mm")) == 0.5
    sp._apply_dxf_line("0,25")                                    # Settings change forgets the quick value
    assert "dxf_line_mm" not in app.settings.get("last_export")
    assert ex.resolve_dxf_line(app.settings.get("last_export"), app.settings.get("dxf_line_mm")) == 0.25
    app.settings.reset_to_defaults()
    assert app.settings.get("dxf_line_mm") == 0.18
