"""Remark 202: every modal dialog dims the Windows 11 title bar like the client area; closing restores it."""
import ctypes
import sys
import types

import pytest

from tests.ui_helpers import pump
from ui import platform_win
from ui.dialogs.about import AboutDialog
from ui.dialogs.color_dialog import CustomColorDialog
from ui.dialogs.content import ContentDialog
from ui.dialogs.formats_help import HelpWindow
from ui.dialogs.sizes import SizeDialog
from ui.dialogs.update import UpdateDialog
from ui.widgets.overlay import MenuItem, MenuPopup, Popup


def _makers(app):
    return {
        "content": lambda: ContentDialog(app, "Т", "Текст", [("ОК", "primary", None)]),
        "about": lambda: AboutDialog(app),
        "help": lambda: HelpWindow(app, "formats"),
        "size": lambda: SizeDialog(app),
        "colour": lambda: CustomColorDialog(app, None, lambda n, h: None),
        "update": lambda: UpdateDialog(app, "1.1", lambda: None, lambda: None, lambda: None),
    }


@pytest.fixture
def dwm(app, monkeypatch):
    """Fake DWM: records the last value of each window attribute."""
    Popup.close_current()
    attrs = {}

    def set_attr(hwnd, attr, ptr, size):
        attrs[attr] = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint32)).contents.value
        return 0

    fake = types.SimpleNamespace(
        user32=types.SimpleNamespace(GetParent=lambda wid: 1234),
        dwmapi=types.SimpleNamespace(DwmSetWindowAttribute=set_attr))
    monkeypatch.setattr(ctypes, "windll", fake, raising=False)
    monkeypatch.setattr(platform_win, "IS_WIN", True)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: types.SimpleNamespace(build=22631), raising=False)
    from ui.theme import Theme
    platform_win.set_caption_colors(app.root, Theme.c("bg"), Theme.c("text"), Theme.dark())
    try:
        yield attrs
    finally:
        Popup.close_current()
        app.set_theme_pref("light")
        app.root._caption_dimmed = False
        pump(app, 30)


@pytest.mark.parametrize("kind", ["content", "about", "help", "size", "colour", "update"])
def test_r202_every_dialog_dims_and_restores_title(app, dwm, kind):
    normal = {35: dwm[35], 36: dwm[36]}
    d = _makers(app)[kind]()
    pump(app, 30)
    assert dwm[35] == platform_win._colorref("#ABABAB")
    assert dwm[36] == platform_win._colorref("#121212")
    d.close()
    d.close()
    assert {35: dwm[35], 36: dwm[36]} == normal


def test_r202_dialogs_in_sequence_theme_change_and_menus(app, dwm):
    from ui.theme import Theme
    make = _makers(app)
    m = MenuPopup(app, [MenuItem("Пункт", lambda: None)], 400, 100)
    assert dwm[35] == platform_win._colorref("#F3F3F3")          # a menu does not dim anything
    m.close()
    first = make["content"]()
    second = make["about"]()                                  # replaces the first dialog
    assert first.closed and dwm[35] == platform_win._colorref("#ABABAB")
    platform_win.set_caption_colors(app.root, Theme.c("bg"), Theme.c("text"), Theme.dark())
    assert dwm[35] == platform_win._colorref("#ABABAB")          # a refresh keeps the dimmed title
    app.set_theme_pref("dark")                                # closes the dialog and applies the dark theme
    assert second.closed and dwm[35] == platform_win._colorref("#202020")
    third = make["content"]()
    assert dwm[35] == platform_win._colorref("#101010") and dwm[36] == platform_win._colorref("#808080")
    third.close()
    assert dwm[35] == platform_win._colorref("#202020") and dwm[36] == platform_win._colorref("#FFFFFF")


def test_r202_windows10_and_other_systems_unchanged(app, dwm, monkeypatch):
    before = dict(dwm)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: types.SimpleNamespace(build=19045), raising=False)
    d = _makers(app)["content"]()
    assert dwm == before
    d.close()
    assert dwm == before
    monkeypatch.setattr(platform_win, "IS_WIN", False)
    d = _makers(app)["content"]()
    d.close()
    assert dwm == before
