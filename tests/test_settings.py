"""Tests of settings."""
from __future__ import annotations

import importlib
import json
import time
from pathlib import Path

import pytest

from core import export as ex
from core import settings as CS


@pytest.fixture()
def settings_mod(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import core.settings as mod
    return importlib.reload(mod)


def test_r163_last_export_is_kept_for_this_run_only(settings_mod, tmp_path):
    s = settings_mod.SettingsManager([])
    s.set("last_export", {"formats": ["SVG"], "size": "original", "png_dpi": 600})
    assert s.get("last_export")["png_dpi"] == 600                   # this run: screen 3 remembers it
    s.set("theme", "dark")                                          # any later save does not write it either
    saved = json.loads((tmp_path / "Signature Extractor" / "settings.json").read_text(encoding="utf-8"))
    assert "last_export" not in saved and saved["theme"] == "dark"
    s2 = settings_mod.SettingsManager([])                            # a new launch: the Settings defaults
    assert s2.get("last_export") == {}


def test_r163_old_last_export_is_dropped_from_the_file(settings_mod, tmp_path):
    f = tmp_path / "Signature Extractor" / "settings.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"settings_version": settings_mod.SETTINGS_VERSION, "dxf_line_mm": 0.3,
                             "last_export": {"dxf_line_mm": 0.5, "formats": ["SVG"]}}), encoding="utf-8")
    s = settings_mod.SettingsManager([])
    assert s.get("last_export") == {} and s.get("dxf_line_mm") == 0.3
    assert ex.resolve_dxf_line(s.get("last_export"), s.get("dxf_line_mm")) == 0.3
    saved = json.loads(f.read_text(encoding="utf-8"))
    assert "last_export" not in saved and saved["dxf_line_mm"] == 0.3
    assert saved["settings_version"] == settings_mod.SETTINGS_VERSION == 5      # no version bump needed


def test_r163_merge_on_save_never_writes_last_export(settings_mod, tmp_path):
    a = settings_mod.SettingsManager([])
    b = settings_mod.SettingsManager([])                            # a second window (remark 144)
    a.set("last_export", {"formats": ["DXF"]})
    b.set("theme", "dark")
    a.set_export_default("png_resolution", 600)
    saved = json.loads((tmp_path / "Signature Extractor" / "settings.json").read_text(encoding="utf-8"))
    assert "last_export" not in saved and saved["theme"] == "dark" and saved["png_resolution"] == 600
    assert a.get("last_export") == {"formats": ["DXF"]} and b.get("last_export") == {}


def test_settings_default_resets_remembered_value(settings_mod):
    s = settings_mod.SettingsManager([])
    s.set("last_export", {"formats": ["SVG"], "size": "custom", "png_dpi": 150, "custom_w": 30, "custom_h": 9})
    s.set_export_default("png_resolution", 300)
    last = s.get("last_export")
    assert "png_dpi" not in last and last["formats"] == ["SVG"] and last["size"] == "custom"
    s.set_export_default("default_formats", ["PNG"])
    assert "formats" not in s.get("last_export")
    s.set_export_default("default_size", "15x5")
    assert s.get("last_export") == {}
    # the default is saved; the remembered values are not (remark 163)
    s2 = settings_mod.SettingsManager([])
    assert s2.get("png_resolution") == 300 and s2.get("last_export") == {}


def test_unlinked_setting_keeps_last_export(settings_mod):
    s = settings_mod.SettingsManager([])
    s.set("last_export", {"png_dpi": 150})
    s.set_export_default("default_color", "black")
    assert s.get("last_export") == {"png_dpi": 150}


def test_new_defaults(settings_mod):
    s = settings_mod.SettingsManager([])
    assert s.get("crop_margin_mm") == 0.1          # remark 154
    assert s.get("dxf_line_mm") == 0.18


def test_old_margin_default_migrates(settings_mod, tmp_path):
    import json
    d = tmp_path / "Signature Extractor"
    d.mkdir(exist_ok=True)
    (d / "settings.json").write_text(json.dumps({"crop_margin_mm": 2.0, "theme": "dark"}), encoding="utf-8")
    s = settings_mod.SettingsManager([])
    assert s.get("crop_margin_mm") == 0.1 and s.get("theme") == "dark"      # v1 2.0 → 0.1 (remark 154)
    assert json.loads((d / "settings.json").read_text(encoding="utf-8"))["settings_version"] == settings_mod.SETTINGS_VERSION
    s.set("crop_margin_mm", 2.0)          # a deliberate 2 mm after the migration is kept
    assert settings_mod.SettingsManager([]).get("crop_margin_mm") == 2.0


def test_dxf_line_validation(settings_mod, tmp_path):
    import json
    d = tmp_path / "Signature Extractor"
    d.mkdir(exist_ok=True)
    (d / "settings.json").write_text(json.dumps({"dxf_line_mm": 99, "settings_version": 2}), encoding="utf-8")
    assert settings_mod.SettingsManager([]).get("dxf_line_mm") == 0.18
    (d / "settings.json").write_text(json.dumps({"dxf_line_mm": 0.35, "settings_version": 2}), encoding="utf-8")
    assert settings_mod.SettingsManager([]).get("dxf_line_mm") == 0.35


# ------------------------------------------------------------------ 126: core
def test_default_colour_is_bright_blue():
    assert ex.DEFAULT_COLOR_KEY == "bright_blue"
    assert dict(ex.BUILTIN_COLORS)["bright_blue"] == "#1D3FBF"
    assert dict(ex.BUILTIN_COLORS)["blue"] == "#1B2A8A"             # «Синий» stays a built-in colour
    assert CS.DEFAULT_SETTINGS["default_color"] == ex.DEFAULT_COLOR_KEY
    assert CS.SETTINGS_VERSION == CS.DEFAULT_SETTINGS["settings_version"] == 5     # remark 154: v5


def test_unknown_and_deleted_colours_fall_back_to_bright_blue():
    bright = ex.hex_to_rgb("#1D3FBF")
    custom = [{"id": "1", "hex": "#5B3FA0"}, {"id": "2", "hex": "zzz"}]
    for key in ("custom:404", "nonsense", "", "custom:2"):
        assert ex.resolve_color(key, custom, None) == bright, key
    assert ex.resolve_color("as_photo", custom, None) == bright       # no ink found on the photo
    assert ex.resolve_color("blue", custom, None) == ex.hex_to_rgb("#1B2A8A")
    left, default = ex.remove_custom_color(list(custom), "1", "custom:1")
    assert default == "bright_blue" and [c["id"] for c in left] == ["2"]
    assert ex.remove_custom_color(list(custom), "1", "blue")[1] == "blue"


def _write(tmp_path, data):
    d = tmp_path / "Signature Extractor"
    d.mkdir(exist_ok=True)
    f = d / "settings.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    return f


@pytest.fixture
def appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path


def test_new_user_gets_bright_blue(appdata):
    s = CS.SettingsManager([])
    assert s.first_run and s.get("default_color") == "bright_blue"
    saved = json.loads((appdata / "Signature Extractor" / "settings.json").read_text(encoding="utf-8"))
    assert saved["default_color"] == "bright_blue" and saved["settings_version"] == CS.SETTINGS_VERSION


@pytest.mark.parametrize("ver", [None, 1, 2, 3])
def test_saved_blue_default_is_migrated_once(appdata, ver):
    custom = [{"id": "1", "name": "Фиолетовый", "hex": "#5B3FA0"}]
    data = {"default_color": "blue", "custom_colors": custom, "last_export": {"color": "blue", "formats": ["PNG"]}}
    if ver is not None:
        data["settings_version"] = ver
    f = _write(appdata, data)
    s = CS.SettingsManager([])
    assert s.get("default_color") == "bright_blue"
    assert s.get("last_export") == {}                  # remark 163: an old remembered export is dropped
    assert s.get("custom_colors") == custom                                       # own colours untouched
    saved = json.loads(f.read_text(encoding="utf-8"))
    assert saved["settings_version"] == CS.SETTINGS_VERSION and saved["default_color"] == "bright_blue"
    assert "last_export" not in saved
    # the user picks «Синий» again: it stays after the next start
    s.set_export_default("default_color", "blue")
    assert CS.SettingsManager([]).get("default_color") == "blue"


@pytest.mark.parametrize("default", ["black", "ink_blue", "bright_blue", "as_photo", "custom:1"])
def test_other_defaults_are_kept(appdata, default):
    _write(appdata, {"settings_version": 3, "default_color": default,
                     "custom_colors": [{"id": "1", "hex": "#5B3FA0"}], "last_export": {"color": "blue"}})
    s = CS.SettingsManager([])
    assert s.get("default_color") == default
    assert s.get("last_export") == {}                         # remark 163: not read from the file


def test_v3_file_without_default_colour_and_v4_blue(appdata):
    _write(appdata, {"settings_version": 3})
    assert CS.SettingsManager([]).get("default_color") == "bright_blue"
    _write(appdata, {"settings_version": 4, "default_color": "blue"})
    assert CS.SettingsManager([]).get("default_color") == "blue"                  # already migrated


def test_reset_and_deleting_own_default_colour(appdata):
    _write(appdata, {"settings_version": 4, "default_color": "custom:7",
                     "custom_colors": [{"id": "7", "hex": "#5B3FA0"}], "last_export": {"color": "custom:7"}})
    s = CS.SettingsManager([])
    assert s.delete_custom_color("custom:7") == "bright_blue"
    assert s.get("default_color") == "bright_blue" and "color" not in s.get("last_export")
    s.set_export_default("default_color", "black")
    s.reset_to_defaults()
    assert s.get("default_color") == "bright_blue" and s.get("settings_version") == CS.SETTINGS_VERSION


def test_r78_old_settings_file_with_ai_keys_loads(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from core import settings as S
    d = tmp_path / S.APP_DIR_NAME
    d.mkdir()
    (d / "settings.json").write_text(json.dumps({"ai_default": True, "gpu_acceleration": False, "theme": "dark",
                                                 "settings_version": 3}), encoding="utf-8")
    m = S.SettingsManager([])
    assert m.get("theme") == "dark" and "ai_default" not in m.data
    m.set("theme", "light")
    saved = json.loads((d / "settings.json").read_text(encoding="utf-8"))
    assert "ai_default" not in saved and "gpu_acceleration" not in saved


# ================================================================== 83: save folder
def test_r83_save_folder_fixed_at_first_launch(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from core import settings as S
    m = S.SettingsManager([])
    assert m.first_run and m.get("save_folder") is None
    f = m.fix_save_folder("Подписи")
    assert f == S.documents_dir() / "Подписи" and m.get("save_folder") == str(f)
    assert m.fix_save_folder("Signatures") == f                  # the language changed: the folder stays
    assert S.SettingsManager([]).save_folder("Signatures") == f  # and after a restart
    m.reset_to_defaults()
    assert m.fix_save_folder("Signatures") == S.documents_dir() / "Signatures"   # «Сбросить»: chosen again
    m.set("save_folder", str(tmp_path / "my"))
    assert m.fix_save_folder("Подписи") == tmp_path / "my"       # the user's own folder is kept


def test_r83_language_switch_keeps_the_folder(app):
    close_all()
    app.go_home()
    folder = app.settings.get("save_folder")
    assert folder and folder.endswith("Подписи")
    app.set_language_pref("en")
    pump(app, 30)
    assert app.settings.get("save_folder") == folder
    assert app.settings.save_folder(app.t("export.default_folder")) == Path(folder)
    app.set_language_pref("ru")
    pump(app, 30)
    assert app.settings.get("save_folder") == folder


def pump(app, ms=50, until=None, timeout=15.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def close_all():
    from ui.widgets.overlay import Popup
    while Popup.current is not None:
        Popup.close_current()


def test_svg_settings(tmp_path, monkeypatch):
    import importlib
    import json
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import core.settings as mod
    mod = importlib.reload(mod)
    s = mod.SettingsManager([])
    assert s.get("svg_mode") == "original" and s.get("svg_line_mm") == 0.18
    s.set("svg_mode", "stroke")
    s.set("svg_line_mm", 0.3)
    s2 = mod.SettingsManager([])
    assert s2.get("svg_mode") == "stroke" and s2.get("svg_line_mm") == 0.3 and s2.get("dxf_line_mm") == 0.18
    d = tmp_path / "Signature Extractor"
    (d / "settings.json").write_text(json.dumps({"svg_mode": "thick", "svg_line_mm": 9, "settings_version": 2}),
                                     encoding="utf-8")
    s3 = mod.SettingsManager([])
    assert s3.get("svg_mode") == "original" and s3.get("svg_line_mm") == 0.18


def test_settings_default_resets_remembered_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import core.settings as mod
    mod = importlib.reload(mod)
    s = mod.SettingsManager([])
    assert "svg_mode" in mod.LAST_EXPORT_LINKS
    s.set("last_export", {"formats": ["SVG"], "svg_mode": "original"})
    s.set_export_default("svg_mode", "stroke")
    assert "svg_mode" not in s.get("last_export") and s.get("last_export")["formats"] == ["SVG"]
    assert ex.resolve_svg_mode(s.get("last_export"), s.get("svg_mode")) == "stroke"
    s2 = mod.SettingsManager([])
    assert s2.get("svg_mode") == "stroke" and s2.get("last_export") == {}       # remark 163: a new launch


def _write_r5(tmp_path, data):
    d = tmp_path / "Signature Extractor"
    d.mkdir(exist_ok=True)
    (d / "settings.json").write_text(json.dumps(data), encoding="utf-8")
    return d / "settings.json"


@pytest.mark.parametrize("saved,expected", [(150, 300), (600, 600), (300, 300), (1200, 1200)])
def test_png_dpi_migration_v2(settings_mod, tmp_path, saved, expected):
    f = _write_r5(tmp_path, {"png_resolution": saved, "settings_version": 2,
                          "last_export": {"png_dpi": 150, "formats": ["PNG"]}})
    s = settings_mod.SettingsManager([])
    assert s.get("png_resolution") == expected
    assert s.get("last_export") == {}                 # remark 163: an old remembered export is dropped
    assert json.loads(f.read_text(encoding="utf-8"))["settings_version"] == CS.SETTINGS_VERSION     # remark 126: v4, 154: v5


@pytest.mark.parametrize("ver", [None, 1, 2])
def test_saved_600_is_kept_and_used_on_export(settings_mod, tmp_path, ver):
    """User decision 2026-11-17: 600 DPI set in Settings stays 600 and is the export default."""
    data = {"png_resolution": 600}
    if ver is not None:
        data["settings_version"] = ver
    _write_r5(tmp_path, data)
    s = settings_mod.SettingsManager([])
    assert s.get("png_resolution") == 600
    last = s.get("last_export") or {}
    dpi = int(last.get("png_dpi") or s.get("png_resolution", ex.DEFAULT_PNG_DPI))   # as ExportPage.on_show
    assert (dpi if dpi in ex.DPI_CHOICES else ex.DEFAULT_PNG_DPI) == 600
    assert not hasattr(settings_mod, "OLD_PNG_DPI_DEFAULT")


def test_missing_dpi_gets_default_1200(settings_mod, tmp_path):
    _write_r5(tmp_path, {"theme": "dark", "settings_version": 2})
    assert settings_mod.SettingsManager([]).get("png_resolution") == 1200


def test_png_dpi_migration_runs_once(settings_mod, tmp_path):
    _write_r5(tmp_path, {"png_resolution": 600, "settings_version": 3})
    assert settings_mod.SettingsManager([]).get("png_resolution") == 600     # v3: 600 is the user's choice
    _write_r5(tmp_path, {"png_resolution": 150, "settings_version": 3})
    assert settings_mod.SettingsManager([]).get("png_resolution") == 1200    # invalid now → default


def test_new_install_default_1200(settings_mod):
    assert settings_mod.SettingsManager([]).get("png_resolution") == 1200


def test_settings_svg_line_resets_remembered(settings_mod):
    s = settings_mod.SettingsManager([])
    s.set("last_export", {"svg_line_mm": 0.5, "svg_mode": "stroke"})
    s.set_export_default("svg_line_mm", 0.35)
    assert s.get("svg_line_mm") == 0.35 and s.get("last_export") == {"svg_mode": "stroke"}


def test_if_exists_default_is_ask(settings_mod):
    assert settings_mod.DEFAULT_SETTINGS["if_exists"] == "ask"
    assert settings_mod.SettingsManager([]).get("if_exists") == "ask"


def test_saved_if_exists_choice_is_kept(settings_mod, tmp_path):
    d = tmp_path / "Signature Extractor"
    d.mkdir()
    (d / "settings.json").write_text(json.dumps({"if_exists": "add_number", "settings_version": 3}))
    assert settings_mod.SettingsManager([]).get("if_exists") == "add_number"


def test_reset_keeps_own_sizes_and_colours(settings_mod):
    s = settings_mod.SettingsManager([])
    sizes = [{"id": "s1", "name": "Мой", "w_mm": 30, "h_mm": 9}]      # the shapes the app writes (remark 128)
    colors = [{"id": "c1", "name": "Синий", "hex": "#102030"}]
    s.set("custom_sizes", sizes)
    s.set("custom_colors", colors)
    s.set("last_export", {"formats": ["SVG"]})
    s.set("theme", "dark")
    s.set("language", "en")
    s.set("if_exists", "replace")
    s.set("crop_margin_mm", 3.0)
    s.reset_to_defaults()
    d = settings_mod.DEFAULT_SETTINGS
    assert s.get("custom_sizes") == sizes and s.get("custom_colors") == colors
    assert s.get("last_export") == {} and s.get("theme") == d["theme"] and s.get("language") == d["language"]
    assert s.get("if_exists") == "ask" and s.get("crop_margin_mm") == d["crop_margin_mm"]
    s2 = settings_mod.SettingsManager([])                 # saved to disk
    assert s2.get("custom_sizes") == sizes and s2.get("if_exists") == "ask"


# ------------------------------------------------------------------ 154: «Поле рамки» 0.5 → 0.1 once
@pytest.mark.parametrize("ver,saved,expected", [
    (4, 0.5, 0.1),          # the old default (every earlier version saved it) → the new default
    (4, 1.0, 1.0),          # the user's choice stays
    (4, 0.0, 0.0),
    (3, 0.5, 0.1),
    (None, 2.0, 0.1),       # v1 file with its 2.0 default ends at the new default too
    (1, 2.0, 0.1),
    (1, 0.5, 0.1),
    (5, 0.5, 0.5),          # already v5: a deliberate 0.5 stays
])
def test_r154_margin_migration(appdata, ver, saved, expected):
    data = {"crop_margin_mm": saved, "theme": "dark"}
    if ver is not None:
        data["settings_version"] = ver
    f = _write(appdata, data)
    s = CS.SettingsManager([])
    assert s.get("crop_margin_mm") == expected and s.get("theme") == "dark"
    disk = json.loads(f.read_text(encoding="utf-8"))
    assert disk["crop_margin_mm"] == expected and disk["settings_version"] == 5


def test_r154_migration_runs_once_and_merge_keeps_it(appdata):
    f = _write(appdata, {"crop_margin_mm": 0.5, "settings_version": 4})
    a = CS.SettingsManager([])
    assert a.get("crop_margin_mm") == 0.1
    b = CS.SettingsManager([])                     # a second window starts after the migration
    a.set("theme", "dark")                         # remark 144: saving other keys doesn't bring 0.5 back
    b.set("png_resolution", 300)
    disk = json.loads(f.read_text(encoding="utf-8"))
    assert disk["crop_margin_mm"] == 0.1 and disk["theme"] == "dark" and disk["png_resolution"] == 300
    a.set("crop_margin_mm", 0.5)                   # the user sets 0.5 again: kept after the next start
    assert CS.SettingsManager([]).get("crop_margin_mm") == 0.5


def test_r154_default_margin_constants():
    assert ex.DEFAULT_MARGIN_MM == CS.DEFAULT_SETTINGS["crop_margin_mm"] == 0.1
    assert CS.OLD_MARGIN_DEFAULT_V4 == 0.5 and CS.OLD_MARGIN_DEFAULT == 2.0
