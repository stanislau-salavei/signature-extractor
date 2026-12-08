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
    return app.export_page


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
        saved = json.loads((tmp_path / "Signature Extractor" / "settings.json").read_text(encoding="utf-8"))
        assert "last_export" not in saved and saved["dxf_line_mm"] == 0.2
