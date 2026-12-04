"""Remark 128: a locked settings file is retried and never overwritten; a damaged one is kept as
settings.broken-<date>.json before the defaults are written, and the user is told once; broken entries of the
own colours / sizes lists are skipped while the rest of the file is kept."""
import importlib
import json
from pathlib import Path

import pytest

from core import export as ex
from tests.ui_helpers import current_dialog, fresh_app, pump


@pytest.fixture()
def S(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import core.settings as mod
    mod = importlib.reload(mod)
    monkeypatch.setattr(mod, "READ_RETRY_S", 0)
    return mod


def _file(tmp_path):
    d = tmp_path / "Signature Extractor"
    d.mkdir(exist_ok=True)
    return d / "settings.json"


GOOD = {"theme": "dark", "language": "en", "settings_version": 4, "crop_margin_mm": 1.5,
        "custom_colors": [{"id": "1", "name": "Mine", "hex": "#123456"}],
        "custom_sizes": [{"id": "1", "name": "Box", "w_mm": 40, "h_mm": 12.5}]}


@pytest.mark.parametrize("raw", [b'{"theme": "dark", "custom_colors": [', b"\xff\xfe\x00garbage", b"[1, 2, 3]", b""])
def test_damaged_file_is_kept_as_a_copy_then_defaults(S, tmp_path, raw):
    f = _file(tmp_path)
    f.write_bytes(raw)
    s = S.SettingsManager([])
    assert s.reset_notice is not None and s.reset_notice.parent == f.parent
    assert s.reset_notice.name.startswith("settings.broken-") and s.reset_notice.suffix == ".json"
    assert s.reset_notice.read_bytes() == raw                  # the old content, byte for byte
    assert s.get("theme") == "system" and json.loads(f.read_text(encoding="utf-8"))["theme"] == "system"
    assert not s.read_failed


def test_two_damaged_starts_keep_two_copies(S, tmp_path):
    f = _file(tmp_path)
    f.write_text("{oops")
    a = S.SettingsManager([]).reset_notice
    f.write_text("{oops again")
    b = S.SettingsManager([]).reset_notice
    assert a != b and a.read_text() == "{oops" and b.read_text() == "{oops again"


def test_a_good_file_has_no_notice_and_no_copy(S, tmp_path):
    f = _file(tmp_path)
    f.write_text(json.dumps(GOOD))
    s = S.SettingsManager([])
    assert s.reset_notice is None and s.get("theme") == "dark" and s.get("crop_margin_mm") == 1.5
    assert sorted(p.name for p in f.parent.iterdir()) == ["settings.json"]


def test_bom_is_accepted(S, tmp_path):
    _file(tmp_path).write_bytes(b"\xef\xbb\xbf" + json.dumps(GOOD).encode())
    s = S.SettingsManager([])
    assert s.reset_notice is None and s.get("theme") == "dark"


def _lock(monkeypatch, path, times):
    real = Path.read_bytes
    calls = {"n": 0, "times": times}

    def read_bytes(self):
        if self == path and calls["times"]:
            calls["n"] += 1
            if calls["n"] <= calls["times"]:
                raise PermissionError(32, "The process cannot access the file because it is being used")
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return calls


def test_locked_file_is_retried_then_read(S, tmp_path, monkeypatch):
    f = _file(tmp_path)
    f.write_text(json.dumps(GOOD))
    calls = _lock(monkeypatch, f, times=2)
    s = S.SettingsManager([])
    assert calls["n"] == 3 and not s.read_failed and s.get("theme") == "dark"


def test_file_locked_for_good_is_never_overwritten(S, tmp_path, monkeypatch):
    f = _file(tmp_path)
    f.write_text(json.dumps(GOOD))
    before = f.read_bytes()
    calls = _lock(monkeypatch, f, times=10 ** 6)
    s = S.SettingsManager([])
    assert calls["n"] == S.READ_ATTEMPTS and s.read_failed and s.reset_notice is None
    assert s.get("theme") == "system"                          # defaults for this session only
    s.set("theme", "light")
    s.reset_to_defaults()
    calls["times"] = 0                                         # unlock to compare
    assert f.read_bytes() == before                            # the user's file is untouched
    assert sorted(p.name for p in f.parent.iterdir()) == ["settings.json"]   # no copy, no temp files


def test_broken_list_entries_are_skipped_and_the_rest_is_kept(S, tmp_path):
    f = _file(tmp_path)
    data = dict(GOOD)
    data["custom_colors"] = ["oops", {"id": "1", "name": "Mine", "hex": "#123456"}, {"id": "2", "hex": "blue"},
                             {"id": True, "hex": "#000000"}, {"hex": "#000000"}, 7, None, {"id": 3, "hex": "#ABCDEF"}]
    data["custom_sizes"] = [{"id": "1", "name": "Box", "w_mm": 40, "h_mm": 12.5}, {"id": "2", "w_mm": "40", "h_mm": 1},
                            {"id": "3", "w_mm": 0, "h_mm": 5}, {"id": "4", "w_mm": True, "h_mm": 5}, []]
    f.write_text(json.dumps(data))
    s = S.SettingsManager([])
    assert s.reset_notice is None and s.get("theme") == "dark" and s.get("crop_margin_mm") == 1.5
    assert [c["id"] for c in s.get("custom_colors")] == ["1", 3]
    assert [z["id"] for z in s.get("custom_sizes")] == ["1"]
    saved = json.loads(f.read_text(encoding="utf-8"))           # cleaned on disk too
    assert len(saved["custom_colors"]) == 2 and len(saved["custom_sizes"]) == 1


def test_lookups_survive_entries_that_are_not_dicts():
    colors = ["oops", None, {"id": "1", "hex": "#102030"}]
    assert ex.resolve_color("custom:1", colors, None) == (16, 32, 48)
    assert ex.resolve_color("custom:9", colors, None) == ex.hex_to_rgb(dict(ex.BUILTIN_COLORS)[ex.DEFAULT_COLOR_KEY])
    left, _ = ex.remove_custom_color(colors, "1", "custom:1")
    assert left == []
    sizes = [5, {"id": "1", "w_mm": 30, "h_mm": 10}]
    assert ex.size_choice_for_key(ex.TEMPLATE_PREFIX + "1", sizes) == ex.SizeChoice.box(30.0, 10.0)
    assert ex.remove_custom_size(sizes, "1", "15x5")[0] == []


# ------------------------------------------------------------------ the notice at start (UI)
def test_notice_once_at_start_with_open_folder_and_ok(tmp_path, monkeypatch):
    shown = []
    from ui import platform_win
    monkeypatch.setattr(platform_win, "reveal_file", lambda p: shown.append(Path(p)) or True)
    with fresh_app(tmp_path, raw='{"theme": "light", "language": "ru", "custom_colors": [') as app:
        assert pump(app, until=lambda: current_dialog() is not None, timeout=5)
        dlg = current_dialog()
        assert dlg.title == "Настройки сброшены"
        assert "".join(t for line in dlg.lines for t, _ in line).replace("  ", " ") == (
            "Файл настроек был повреждён, поэтому восстановлены настройки по умолчанию. Копия старого файла "
            "сохранена рядом.")
        assert [(b[0], b[1]) for b in dlg.buttons_spec] == [("Открыть папку", "secondary"), ("ОК", "primary")]
        assert dlg.enter_index == 1
        dlg._activate(0)
        pump(app, 30)
        assert len(shown) == 1 and shown[0].name.startswith("settings.broken-") and shown[0].exists()
        assert current_dialog() is None
        app.show_settings_reset_notice()                       # only once
        assert current_dialog() is None


def test_notice_in_english_and_enter_is_ok(tmp_path, monkeypatch):
    from ui import platform_win
    monkeypatch.setattr(platform_win, "reveal_file", lambda p: pytest.fail("Enter must be «OK»"))
    with fresh_app(tmp_path, raw=b"\x00\x01") as app:
        app.set_language_pref("en")
        assert pump(app, until=lambda: current_dialog() is not None, timeout=5)
        dlg = current_dialog()
        assert dlg.title == "Settings were reset" and [b[0] for b in dlg.buttons_spec] == ["Open folder", "OK"]
        dlg.cv.focus_force()
        pump(app, 30)
        dlg.cv.event_generate("<Return>")
        pump(app, 30)
        assert current_dialog() is None


def test_no_notice_for_a_good_file(tmp_path):
    with fresh_app(tmp_path) as app:
        pump(app, 600)
        assert current_dialog() is None and app.settings.reset_notice is None
