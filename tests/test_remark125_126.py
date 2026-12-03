"""Remark 125: all help text is in the text colour (paragraphs were muted).
Remark 126: the default signature colour is «Яркий синий» (bright_blue, #1D3FBF) instead of «Синий»; saved
settings v3 with «Синий» as the default are switched once (settings_version 4)."""
from __future__ import annotations

import json
import re

import pytest

from core import export as ex
from core import settings as CS


# ------------------------------------------------------------------ 126: core
def test_default_colour_is_bright_blue():
    assert ex.DEFAULT_COLOR_KEY == "bright_blue"
    assert dict(ex.BUILTIN_COLORS)["bright_blue"] == "#1D3FBF"
    assert dict(ex.BUILTIN_COLORS)["blue"] == "#1B2A8A"             # «Синий» stays a built-in colour
    assert CS.DEFAULT_SETTINGS["default_color"] == ex.DEFAULT_COLOR_KEY
    assert CS.SETTINGS_VERSION == CS.DEFAULT_SETTINGS["settings_version"] == 4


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
    assert saved["default_color"] == "bright_blue" and saved["settings_version"] == 4


@pytest.mark.parametrize("ver", [None, 1, 2, 3])
def test_saved_blue_default_is_migrated_once(appdata, ver):
    custom = [{"id": "1", "name": "Фиолетовый", "hex": "#5B3FA0"}]
    data = {"default_color": "blue", "custom_colors": custom, "last_export": {"color": "blue", "formats": ["PNG"]}}
    if ver is not None:
        data["settings_version"] = ver
    f = _write(appdata, data)
    s = CS.SettingsManager([])
    assert s.get("default_color") == "bright_blue"
    assert s.get("last_export") == {"color": "bright_blue", "formats": ["PNG"]}    # screen 3 follows
    assert s.get("custom_colors") == custom                                       # own colours untouched
    saved = json.loads(f.read_text(encoding="utf-8"))
    assert saved["settings_version"] == 4 and saved["default_color"] == "bright_blue"
    # the user picks «Синий» again: it stays after the next start
    s.set_export_default("default_color", "blue")
    assert CS.SettingsManager([]).get("default_color") == "blue"


@pytest.mark.parametrize("default", ["black", "ink_blue", "bright_blue", "as_photo", "custom:1"])
def test_other_defaults_are_kept(appdata, default):
    _write(appdata, {"settings_version": 3, "default_color": default,
                     "custom_colors": [{"id": "1", "hex": "#5B3FA0"}], "last_export": {"color": "blue"}})
    s = CS.SettingsManager([])
    assert s.get("default_color") == default
    assert s.get("last_export") == {"color": "blue"}         # a deliberate «Синий» on screen 3 stays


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
    assert s.get("default_color") == "bright_blue" and s.get("settings_version") == 4


# ------------------------------------------------------------------ Tk: 126 UI, 125 help colours
from tests.test_stage5 import app, pump  # noqa: E402,F401  (module-scoped app fixture, RU light)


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


def _fills(box):
    return {box.itemcget(i, "fill") for i in box.find_all() if box.type(i) == "text"}


def _help_boxes(app, topic, page):
    from ui.dialogs.formats_help import _Content, formats_blocks, topic_blocks
    blocks = formats_blocks(app.t) if topic == "formats" else topic_blocks(app, topic)
    c = _Content(app.root, blocks, page=page) if not page else _Content(app.root, blocks, page=True, text_w=760)
    h = c.measure()
    c.geom(0, 0, (760 if page else c.text_w) + 2 * c.pad_l, h)
    c.redraw()
    return c


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_r125_help_text_has_no_muted_colour(app, theme):
    from ui.theme import F, Theme
    old = app.settings.get("theme")
    app.set_theme_pref(theme)
    pump(app, 30)
    try:
        muted, text = Theme.c("muted"), Theme.c("text")
        assert muted != text
        semibold = str(F(13, "semibold"))
        for topic in ("start", "prep", "process", "batch", "formats"):
            for page in (True, False):
                c = _help_boxes(app, topic, page)
                try:
                    fills = _fills(c)
                    assert muted not in fills, (theme, topic, page)
                    assert text in fills
                    # «quoted» UI names stay semibold inside the now-dark paragraphs
                    if topic == "process":
                        quoted = [i for i in c.find_all() if c.type(i) == "text"
                                  and re.fullmatch(r"«[^»]+»", c.itemcget(i, "text"))]
                        assert len(quoted) >= 10
                        assert all(c.itemcget(i, "font") == semibold for i in quoted)
                        assert all(c.itemcget(i, "fill") == text for i in quoted)
                finally:
                    c.destroy()
    finally:
        app.set_theme_pref(old or "light")
        pump(app, 30)


def test_r125_help_page_and_formats_window_render_dark_text(app):
    from ui.dialogs.formats_help import HelpWindow, _Content
    from ui.theme import Theme
    from ui.widgets.overlay import Popup
    app.open_help("process")
    pump(app, 100)
    contents = [w for w in app.help_page.area.inner.winfo_children() if isinstance(w, _Content)]
    assert contents and Theme.c("muted") not in _fills(contents[0])
    HelpWindow.open(app, "formats")
    pump(app, 100)
    dlg = Popup.current

    def walk(w):
        for ch in w.winfo_children():
            yield ch
            yield from walk(ch)
    boxes = [w for w in walk(app.root) if isinstance(w, _Content)]
    assert boxes and all(Theme.c("muted") not in _fills(b) for b in boxes)
    dlg.close()
    pump(app, 30)
