"""Remark 144: several windows share settings.json — each writes only the keys it changed."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import settings as CS

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path / "Signature Extractor" / "settings.json"


def _disk(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_two_windows_keep_each_others_changes(appdata):
    a = CS.SettingsManager([])
    b = CS.SettingsManager([])          # opened while A is open
    a.set("png_resolution", 300)
    b.set("theme", "dark")              # B never saw A's change, it must not undo it
    disk = _disk(appdata)
    assert disk["png_resolution"] == 300 and disk["theme"] == "dark"
    a.set("crop_margin_mm", 5)
    disk = _disk(appdata)
    assert (disk["png_resolution"], disk["theme"], disk["crop_margin_mm"]) == (300, "dark", 5)
    assert b.data["png_resolution"] != 300      # the other window's screen is not changed behind its back


def test_list_added_in_one_window_survives_a_save_in_another(appdata):
    a = CS.SettingsManager([])
    b = CS.SettingsManager([])
    a.data["custom_colors"].append({"id": "c1", "name": "Мой", "hex": "#112233"})
    a.save()
    b.set("window", {"w": 900, "h": 700, "maximized": False})     # B closes and remembers its size
    assert _disk(appdata)["custom_colors"] == [{"id": "c1", "name": "Мой", "hex": "#112233"}]


def test_same_key_last_writer_wins_and_unchanged_keys_are_not_written(appdata):
    a = CS.SettingsManager([])
    b = CS.SettingsManager([])
    a.set("theme", "dark")
    b.set("theme", "light")
    assert _disk(appdata)["theme"] == "light"
    assert a.changed_keys() == [] and b.changed_keys() == []


def test_unknown_keys_of_a_newer_version_are_kept(appdata):
    a = CS.SettingsManager([])
    d = _disk(appdata)
    d["from_a_newer_version"] = {"x": 1}
    appdata.write_text(json.dumps(d), encoding="utf-8")
    a.set("theme", "dark")
    assert _disk(appdata)["from_a_newer_version"] == {"x": 1}


def test_reset_writes_every_key(appdata):
    a = CS.SettingsManager([])
    b = CS.SettingsManager([])
    a.set("crop_margin_mm", 7)
    b.reset_to_defaults()               # «Сбросить» in B resets what A changed too
    assert _disk(appdata)["crop_margin_mm"] == CS.DEFAULT_SETTINGS["crop_margin_mm"]


def test_damaged_file_at_save_time_is_replaced_by_this_window(appdata):
    a = CS.SettingsManager([])
    a.data["theme"] = "dark"
    appdata.write_text("{not json", encoding="utf-8")
    a.save()
    assert _disk(appdata)["theme"] == "dark"


def test_lock_is_released_and_a_stale_one_is_ignored(appdata):
    a = CS.SettingsManager([])
    lock = appdata.with_name(CS.LOCK_NAME)
    assert not lock.exists()
    lock.write_text("")
    old = time.time() - CS.LOCK_STALE_S - 5
    os.utime(lock, (old, old))
    a.set("theme", "dark")
    assert not lock.exists() and _disk(appdata)["theme"] == "dark"


def test_a_held_lock_delays_but_does_not_block_saving(appdata, monkeypatch):
    monkeypatch.setattr(CS, "LOCK_WAIT_S", 0.1)
    a = CS.SettingsManager([])
    lock = appdata.with_name(CS.LOCK_NAME)
    lock.write_text("")                 # fresh: another window is saving
    a.set("theme", "dark")
    assert _disk(appdata)["theme"] == "dark" and lock.exists()   # someone else's lock is not removed


_CHILD = r"""
import sys, time
from core import settings as CS
m = CS.SettingsManager([])
open(sys.argv[1], "w").close()                       # loaded
while not __import__("os").path.exists(sys.argv[2]):  # wait until the other process has saved
    time.sleep(0.02)
m.set(sys.argv[3], int(sys.argv[4]) if sys.argv[4].isdigit() else sys.argv[4])
"""


def test_two_processes(appdata, tmp_path):
    """Two real program instances: both load, A saves, then B saves; both changes are in the file."""
    env = dict(os.environ, APPDATA=str(tmp_path), PYTHONPATH=str(ROOT))
    CS.SettingsManager([])              # the file exists before both start
    la, lb, go = tmp_path / "a.loaded", tmp_path / "b.loaded", tmp_path / "go"
    pa = subprocess.Popen([sys.executable, "-c", _CHILD, str(la), str(lb), "png_resolution", "300"], env=env)
    pb = subprocess.Popen([sys.executable, "-c", _CHILD, str(lb), str(go), "theme", "dark"], env=env)
    assert pa.wait(30) == 0             # A waits for B to load, then saves
    go.touch()
    assert pb.wait(30) == 0
    disk = _disk(appdata)
    assert disk["png_resolution"] == 300 and disk["theme"] == "dark"
