"""Remark 192: in the app a settings change is written ~300 ms after the last one (a burst of arrow repeats
is one write), and a change still waiting is always written when the window closes."""
import json

from core import settings as S
from tests.ui_helpers import fresh_app, pump


def _file(tmp_path):
    return tmp_path / "Signature Extractor" / "settings.json"


def _disk(tmp_path):
    return json.loads(_file(tmp_path).read_text(encoding="utf-8"))


def test_r192_a_burst_of_changes_is_one_write(tmp_path, monkeypatch):
    with fresh_app(tmp_path, settings={"settings_version": 5, "crop_margin_mm": 0.3}) as app:
        writes = []
        real = app.settings._write
        monkeypatch.setattr(app.settings, "_write", lambda d: (writes.append(dict(d)), real(d)))
        for k in range(1, 11):                       # ten ▲ steps, as an arrow key held down
            app.settings.set("crop_margin_mm", round(0.3 + 0.1 * k, 1))
        assert writes == [] and app.settings.save_pending
        assert _disk(tmp_path)["crop_margin_mm"] == 0.3
        assert pump(app, until=lambda: not app.settings.save_pending, timeout=3)
        assert len(writes) == 1 and writes[0]["crop_margin_mm"] == 1.3
        assert _disk(tmp_path)["crop_margin_mm"] == 1.3


def test_r192_pending_change_is_written_on_close(tmp_path):
    with fresh_app(tmp_path, settings={"settings_version": 5}) as app:
        app.settings.set("png_resolution", 600)
        assert app.settings.save_pending
        app._close_now()                             # × after the unsaved-work question
        assert not app.settings.save_pending
    assert _disk(tmp_path)["png_resolution"] == 600


def test_r192_quit_for_the_update_installer_flushes(tmp_path):
    with fresh_app(tmp_path, settings={"settings_version": 5}) as app:
        app.settings.set("png_resolution", 300)
        app.quit()
        assert not app.settings.save_pending
        assert _disk(tmp_path)["png_resolution"] == 300


def test_r192_reset_writes_at_once_and_without_the_app_nothing_waits(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    s = S.SettingsManager([])
    s.set("png_resolution", 600)                            # no window: written at once (tools, tests)
    assert not s.save_pending and _disk(tmp_path)["png_resolution"] == 600
    later = []
    s.defer_saves(lambda ms, fn: later.append((ms, fn)) or len(later), lambda h: None)
    s.set("png_resolution", 300)
    assert [ms for ms, _ in later] == [S.SAVE_DEBOUNCE_MS] and _disk(tmp_path)["png_resolution"] == 600
    s.reset_to_defaults()                            # a reset is written at once and replaces the waiting one
    assert not s.save_pending and _disk(tmp_path)["png_resolution"] == S.DEFAULT_SETTINGS["png_resolution"]
