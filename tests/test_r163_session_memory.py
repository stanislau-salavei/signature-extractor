"""Remark 163: screen 3 remembers its values (formats, size, DPI, colour, SVG / DXF thickness …) only until the
program is closed — between photos and batches of one run; a new launch starts from the Settings defaults."""
from __future__ import annotations

import json

from core import export as ex
from tests.ui_helpers import fresh_app, open_photo, pump, signature_sheet


def _export(app, path):
    open_photo(app, [path])
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=10)
    pg = app.export_page
    if not pg.size_open:
        pg.toggle_size()                    # the «Поле рамки» row
    pump(app, 30)
    return pg


def test_r163_remembered_in_the_run_defaults_after_restart(tmp_path):
    photo = signature_sheet(tmp_path / "a.png")
    photo2 = signature_sheet(tmp_path / "b.png", shift=20)
    f = tmp_path / "Signature Extractor" / "settings.json"
    with fresh_app(tmp_path) as app:
        pg = _export(app, photo)
        assert pg.dxf_line_mm == 0.18 and list(pg.selected_formats()) == ["PNG", "DXF"]
        keys = [k for k, _ in pg.size_options()]
        pg.select_size_index(keys.index(ex.SIZE_ORIGINAL))
        pg.toggle_format("SVG", True)
        pg.set_svg_mode("stroke")
        assert pg.apply_dxf_line("0,3") and pg.apply_svg_line("0,4")
        pg.select_color("black")
        pg.remember()                                   # as after «Сохранить»
        pump(app, 50)
        pg = _export(app, photo2)                       # the next photo of this run: the same values
        assert pg.size_key == ex.SIZE_ORIGINAL and list(pg.selected_formats()) == ["PNG", "SVG", "DXF"]
        assert pg.dxf_line_mm == 0.3 and pg.svg_line_mm == 0.4 and pg.svg_mode == "stroke"
        assert pg.color_key == "black"
        saved = f.read_text(encoding="utf-8")
        assert "last_export" not in json.loads(saved)
    with fresh_app(tmp_path, raw=saved) as app:        # restart with the file the run left
        pg = _export(app, photo)
        assert pg.size_key == ex.SIZE_15X5 and list(pg.selected_formats()) == ["PNG", "DXF"]
        assert pg.dxf_line_mm == 0.18 and pg.svg_line_mm == 0.18 and pg.svg_mode == "original"
        assert pg.color_key == ex.DEFAULT_COLOR_KEY


def test_r163_old_file_last_export_is_ignored_and_settings_still_override(tmp_path):
    photo = signature_sheet(tmp_path / "a.png")
    old = {"settings_version": 5, "dxf_line_mm": 0.25,
           "last_export": {"dxf_line_mm": 0.5, "formats": ["SVG"], "size": "original", "png_dpi": 300}}
    with fresh_app(tmp_path, settings=old) as app:
        pg = _export(app, photo)
        assert pg.dxf_line_mm == 0.25 and list(pg.selected_formats()) == ["PNG", "DXF"] and pg.png_dpi == 1200
        assert pg.apply_dxf_line("0,4")
        assert pg.dxf_line_mm == 0.4
        app.settings.set_export_default("dxf_line_mm", 0.2)    # a Settings change mid-run still wins
        pg = _export(app, photo)
        assert pg.dxf_line_mm == 0.2
        app.settings.flush()                                     # remark 192: writes are debounced
        saved = json.loads((tmp_path / "Signature Extractor" / "settings.json").read_text(encoding="utf-8"))
        assert "last_export" not in saved and saved["dxf_line_mm"] == 0.2


def test_r164_margin_is_remembered_for_this_run_only(tmp_path):
    """Remark 164: «Поле рамки» on screen 3 as the other values — this run only, the Settings default untouched."""
    photo = signature_sheet(tmp_path / "a.png")
    photo2 = signature_sheet(tmp_path / "b.png", shift=20)
    f = tmp_path / "Signature Extractor" / "settings.json"
    with fresh_app(tmp_path, settings={"settings_version": 5, "crop_margin_mm": 0.3}) as app:
        pg = _export(app, photo)
        assert pg.margin_mm == 0.3 and pg.c_size.margin.get() == "0,3"
        assert pg.c_size.margin.step(1) and pg.margin_mm == 0.4      # ▲ (applied at once)
        assert pg.apply_margin("1,2") and pg.margin_mm == 1.2
        assert app.settings.get("crop_margin_mm") == 0.3              # the Settings default stays
        pg = _export(app, photo2)                                     # the next photo of this run
        assert pg.margin_mm == 1.2 and pg.c_size.margin.get() == "1,2"
        if not app.settings_open:
            app.open_settings()
        pump(app, 80)
        assert app.settings_page.margin_box.get() == "0,3"            # Settings shows its own default
        app.close_settings()
        pump(app, 60)
        saved = f.read_text(encoding="utf-8")
        assert json.loads(saved)["crop_margin_mm"] == 0.3 and "last_export" not in json.loads(saved)
    with fresh_app(tmp_path, raw=saved) as app:                       # restart
        pg = _export(app, photo)
        assert pg.margin_mm == 0.3 and pg.c_size.margin.get() == "0,3"


def test_r164_settings_margin_overrides_the_remembered_one(tmp_path):
    photo = signature_sheet(tmp_path / "a.png")
    with fresh_app(tmp_path, settings={"settings_version": 5}) as app:
        pg = _export(app, photo)
        assert pg.apply_margin("1,5") and pg.margin_mm == 1.5
        app.open_settings()
        pump(app, 80)
        sp = app.settings_page
        assert sp._apply_margin("0,7")                                # a Settings change mid-run
        app.close_settings()
        pump(app, 80)
        pg = app.export_page
        pump(app, 30)
        assert pg.margin_mm == 0.7 and pg.c_size.margin.get() == "0,7"
        assert "margin_mm" not in app.settings.get("last_export")
        assert app.settings.get("crop_margin_mm") == 0.7
