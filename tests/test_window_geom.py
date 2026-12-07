"""core/window_geom.py and the window size on start and close (remark 92)."""
import importlib
import json
import os
import time

import pytest

from core import window_geom as WG


# ================================================================== remark 92: pure logic
AREA = (0, 0, 1920, 1040)      # 1080p minus the taskbar


def test_r92_default_size_centred():
    w, h, x, y, maxi, mw, mh = WG.initial_geometry(None, AREA, (16, 39), 1.0)
    assert (w, h, maxi) == (1280, 768, False) and (mw, mh) == (1024, 648)
    assert x == (1920 - 1296) // 2 and y == (1040 - 807) // 2


def test_r92_saved_size_and_maximized_kept():
    saved = WG.to_saved(1500.4, 900.6, True)
    assert saved == {"w": 1500, "h": 901, "maximized": True}
    w, h, x, y, maxi, *_ = WG.initial_geometry(saved, AREA, (0, 0), 1.0)
    assert (w, h, maxi) == (1500, 901, True)


def test_r92_position_not_remembered():
    a = WG.initial_geometry({"w": 1100, "h": 700, "x": 5, "y": 5}, (1920, 0, 2560, 1400), (0, 0), 1.0)
    assert a[2] == 1920 + (2560 - 1100) // 2 and a[3] == (1400 - 700) // 2     # centred on that work area


def test_r92_clamped_to_screen_and_scale():
    # remembered on a 2560 × 1440 monitor, now 1366 × 728 work area at 100 %
    w, h, x, y, *_ = WG.initial_geometry({"w": 2400, "h": 1300, "maximized": False}, (0, 0, 1366, 728), (16, 39), 1.0)
    assert (w, h) == (1350, 689) and x >= 0 and y >= 0
    # the same at 150 %: logical size fits 1920 × 1032 physical
    w, h, x, y, *_ = WG.initial_geometry({"w": 2400, "h": 1300}, (0, 0, 1920, 1032), (24, 58), 1.5)
    assert (w, h) == ((1920 - 24) // 1.5, int((1032 - 58) / 1.5))
    assert round(w * 1.5) + 24 <= 1920 and round(h * 1.5) + 58 <= 1032


def test_r92_minimum_and_small_screen():
    assert WG.initial_geometry({"w": 300, "h": 200}, AREA, (0, 0), 1.0)[:2] == (1024, 648)
    w, h, x, y, maxi, mw, mh = WG.initial_geometry(None, (0, 0, 1024, 600), (16, 39), 1.25)
    assert w <= (1024 - 16) / 1.25 and h <= (600 - 39) / 1.25 and (mw, mh) == (w, h)


@pytest.mark.parametrize("bad", [None, 5, "x", [], {"w": "1"}, {"w": 1200}, {"w": True, "h": 700},
                                 {"w": 50, "h": 700}, {"w": 1e9, "h": 700}])
def test_r92_damaged_value_gives_default(bad):
    assert WG.parse_saved(bad) is None
    assert WG.initial_geometry(bad, AREA, (0, 0), 1.0)[:2] == (1280, 768)


def test_r92_settings_key_valid_and_kept_on_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import core.settings as CS
    importlib.reload(CS)
    m = CS.SettingsManager([])
    assert m.get("window") is None
    m.set("window", {"w": 1300, "h": 800, "maximized": True})
    m.reset_to_defaults()
    assert m.get("window") == {"w": 1300, "h": 800, "maximized": True}
    (tmp_path / "Signature Extractor" / "settings.json").write_text(json.dumps({"window": "big"}))
    assert CS.SettingsManager([]).get("window") is None


# ================================================================== remark 92: real window (X display)
def _make_app(tmp, window):
    from tests.ui_helpers import has_display
    if not has_display():
        pytest.skip("no X display")
    os.environ["APPDATA"] = os.environ["USERPROFILE"] = str(tmp)
    os.environ["LANG"] = "ru_RU.UTF-8"
    d = tmp / "Signature Extractor"
    d.mkdir(exist_ok=True)
    data = {"theme": "light", "language": "ru"}
    if window is not None:
        data["window"] = window
    (d / "settings.json").write_text(json.dumps(data))
    import core.settings
    importlib.reload(core.settings)
    from ui import app as A
    a = A.App([])
    pump(a, 300)
    return a


def _need_screen(a, w, h):
    """Remark 146: the Windows CI runner has a 1024 × 768 screen; these sizes don't fit there."""
    sw, sh = a.root.winfo_screenwidth(), a.root.winfo_screenheight()
    if sw < w or sh < h:
        a.root.destroy()
        pytest.skip(f"screen {sw}×{sh} is smaller than {w}×{h}")


def pump(a, ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        a.root.update()
        time.sleep(0.01)


def _saved(tmp):
    return json.loads((tmp / "Signature Extractor" / "settings.json").read_text(encoding="utf-8")).get("window")


@pytest.fixture
def env_restore():
    old = {k: os.environ.get(k) for k in ("APPDATA", "USERPROFILE", "LANG")}
    yield
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_ui_r92_size_restored_centred_and_saved_on_close(tmp_path, env_restore):
    a = _make_app(tmp_path, {"w": 1100, "h": 700, "maximized": False})
    _need_screen(a, 1300, 860)
    try:
        r = a.root
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        assert (r.winfo_width(), r.winfo_height()) == (1100, 700)
        assert abs(r.winfo_x() - (sw - 1100) // 2) <= 2 and abs(r.winfo_y() - (sh - 700) // 2) <= 2
        assert not a.is_maximized()
        r.geometry("1200x720+3+4")                     # the user resizes and moves the window
        pump(a, 200)
    finally:
        a._on_close()
    assert _saved(tmp_path) == {"w": 1200, "h": 720, "maximized": False}       # no position saved
    b = _make_app(tmp_path, _saved(tmp_path))
    try:
        r = b.root
        assert (r.winfo_width(), r.winfo_height()) == (1200, 720)
        assert abs(r.winfo_x() - (r.winfo_screenwidth() - 1200) // 2) <= 2      # centred again, not +3+4
    finally:
        b.root.destroy()


def test_ui_r92_too_big_for_screen_is_fitted(tmp_path, env_restore):
    a = _make_app(tmp_path, {"w": 9000, "h": 6000, "maximized": False})
    _need_screen(a, 1100, 800)
    try:
        r = a.root
        assert r.winfo_width() <= r.winfo_screenwidth() and r.winfo_height() <= r.winfo_screenheight()
        assert r.winfo_width() >= 1024 and r.winfo_x() >= 0 and r.winfo_y() >= 0
    finally:
        a.root.destroy()


def test_ui_r92_maximized_state_kept_with_normal_size(tmp_path, env_restore):
    a = _make_app(tmp_path, {"w": 1150, "h": 690, "maximized": False})
    _need_screen(a, 1300, 860)
    try:
        a.set_maximized(True)
        pump(a, 200)
        assert a.is_maximized()
    finally:
        a._on_close()
    assert _saved(tmp_path) == {"w": 1150, "h": 690, "maximized": True}       # normal size, not the maximized one
    b = _make_app(tmp_path, _saved(tmp_path))
    try:
        assert b.is_maximized()
        b.set_maximized(False)
        pump(b, 200)
        assert not b.is_maximized()
    finally:
        b._on_close()
    assert _saved(tmp_path) == {"w": 1150, "h": 690, "maximized": False}
