"""Remark 200: the accent follows the Windows accent colour (DWM registry); fallback to the app's own accent."""
import contextlib
import sys
import types

import pytest

from tests import conftest
from tests.ui_helpers import pump
from ui import platform_win, theme
from ui.theme import DEFAULT_ACCENT, TOKENS, Theme, contrast, derive_accent

COLORS = ["#0078D4", "#FFB900", "#E81123", "#00FF00", "#881798", "#FFFFFF", "#000000", "#808080", "#00FFFF"]


@pytest.fixture(autouse=True)
def restore_accent():
    yield
    Theme.set_accent(None)


def test_r200_registry_byte_order():
    # 0xFFD47800 little-endian → R=00, G=78, B=D4
    assert platform_win.accent_from_registry("AccentColor", 0xFFD47800, 4, 4) == "#0078D4"
    assert platform_win.accent_from_registry("ColorizationColor", 0xC40078D4, 4, 4) == "#0078D4"
    assert platform_win.accent_from_registry("AccentColor", 0xFF000000 - 0x100000000, 4, 4) == "#000000"
    for value, kind in (("blue", 4), (None, 4), (123, 1), (True, 4), (0x100000000, 4)):
        assert platform_win.accent_from_registry("AccentColor", value, kind, 4) is None


def _fake_registry(monkeypatch, values, missing=False):
    reg = types.ModuleType("winreg")
    reg.HKEY_CURRENT_USER, reg.REG_DWORD = object(), 4

    @contextlib.contextmanager
    def open_key(root, path):
        assert root is reg.HKEY_CURRENT_USER and path == r"Software\Microsoft\Windows\DWM"
        if missing:
            raise FileNotFoundError(path)
        yield "key"

    def query(key, name):
        if name not in values:
            raise FileNotFoundError(name)
        return values[name]

    reg.OpenKey, reg.QueryValueEx = open_key, query
    monkeypatch.setitem(sys.modules, "winreg", reg)
    monkeypatch.setattr(platform_win, "IS_WIN", True)


def test_r200_reads_windows_registry_and_falls_back(monkeypatch):
    read = conftest.REAL_SYSTEM_ACCENT
    _fake_registry(monkeypatch, {"AccentColor": (0xFF881798, 4)})
    assert read() == "#981788"
    _fake_registry(monkeypatch, {"ColorizationColor": (0xC4881798, 4)})
    assert read() == "#881798"
    _fake_registry(monkeypatch, {"AccentColor": ("bad", 1)})
    assert read() is None
    _fake_registry(monkeypatch, {}, missing=True)
    assert read() is None
    monkeypatch.setattr(platform_win, "IS_WIN", False)
    assert read() is None


@pytest.mark.parametrize("color", COLORS)
def test_r200_derived_shades_are_readable_in_both_themes(color):
    d = derive_accent(color)
    assert set(d) == set(theme.ACCENT_TOKENS)
    for i, backgrounds in enumerate((("#F3F3F3", "#FFFFFF"), ("#202020", "#2B2B2B"))):
        accent = d["accent"][i]
        for k in ("accent", "accent_hover", "accent_press"):
            assert contrast(d[k][i], d["on_accent"][i]) >= 4.5, (color, k, i)
        for bg in backgrounds:
            assert contrast(d["link"][i], bg) >= 4.5
            assert contrast(d["accent_text"][i], bg) >= 4.5
        assert len({accent, d["accent_hover"][i], d["accent_press"][i]}) == 3
    assert d["on_accent"] == ("#FFFFFF", "#000000")
    assert d["link"] == d["accent"]


def test_r200_keeps_a_suitable_colour_and_its_hue():
    d = derive_accent("#881798")                     # dark purple: fine for the light theme
    assert d["accent"][0] == "#881798"
    assert theme.luminance(d["accent"][1]) > theme.luminance("#881798")
    r, g, b = theme.rgb(derive_accent("#00964B")["accent"][1])
    assert g > r and g > b


def test_r200_changes_only_accent_tokens_and_restores_fallback():
    before = dict(TOKENS)
    assert Theme.set_accent("#881798")
    assert not Theme.set_accent("#881798")
    for k in TOKENS:
        if k not in theme.ACCENT_TOKENS:
            assert TOKENS[k] == before[k], k
    assert TOKENS["danger"] == ("#B22222", "#B22222")
    assert Theme.set_accent(None)
    assert {k: TOKENS[k] for k in theme.ACCENT_TOKENS} == DEFAULT_ACCENT
    assert TOKENS == before


def test_r200_app_follows_accent_changes_while_running(app, monkeypatch):
    from ui.dialogs.about import AboutDialog
    from ui.widgets.base import Registry
    from ui.widgets.controls import Link
    from tests.ui_helpers import descendants

    current = {"c": "#881798"}
    monkeypatch.setattr(platform_win, "system_accent", lambda: current["c"])
    monkeypatch.setattr(platform_win, "IS_WIN", True)
    try:
        real_after = app.root.after

        def poll():
            scheduled = []

            def after(ms, fn=None, *args):
                if fn == app._poll_system_theme:
                    scheduled.append(ms)
                    return None
                return real_after(ms, fn, *args)
            app.root.after = after
            try:
                app._poll_system_theme()
            finally:
                del app.root.after
            assert scheduled == [1500]

        poll()
        pump(app, 50)
        expected = derive_accent("#881798")
        assert Theme.c("accent") == expected["accent"][0]
        dlg = AboutDialog(app)
        pump(app, 50)
        links = [w for w in descendants(app.root) if isinstance(w, Link) and w in dlg.widgets]
        assert links
        w = links[0]
        fills = [w.itemcget(i, "fill").upper() for i in w.find_all() if w.type(i) == "text"]
        assert expected["link"][0] in fills
        current["c"] = "#107C10"
        poll()                   # deferred while the dialog is open
        assert Theme.system_accent == "#881798" and not dlg.closed
        dlg.close()
        poll()
        assert Theme.c("accent") == derive_accent("#107C10")["accent"][0]
        app.set_theme_pref("dark")
        assert Theme.c("accent") == derive_accent("#107C10")["accent"][1]
        assert Theme.c("on_accent") == "#000000"
        current["c"] = None
        poll()
        assert Theme.c("accent") == DEFAULT_ACCENT["accent"][1]
    finally:
        monkeypatch.undo()
        app.set_theme_pref("light")
        Theme.set_accent(None)
        Registry.refresh_all()
