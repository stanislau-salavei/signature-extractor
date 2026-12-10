"""Remark 177: every window writes its own log file (a shared file can't be rotated on Windows while another
window has it open); at start only the newest logs are kept; «Показать журнал» selects this window's file."""
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from core import logs as L

ROOT = Path(__file__).resolve().parents[1]


def test_r177_instance_name():
    t = time.mktime((2026, 12, 10, 14, 5, 33, 0, 0, -1))
    assert L.instance_log_name(t, 1234) == "signature_extractor_2026-12-10_14-05-33_1234.log"
    for name in ("signature_extractor_2026-12-10_14-05-33_1234.log", "signature_extractor_2026-12-10_14-05-33_1234.log.3",
                 "signature_extractor.log", "signature_extractor.log.1"):
        assert L._LOG_RE.match(name)
    assert not L._LOG_RE.match("signature_extractor_notes.txt") and not L._LOG_RE.match("settings.json")


def test_r177_two_windows_write_two_files(tmp_path):
    code = ("import sys, logging; sys.path.insert(0, %r); from core import logs as L; "
            "p = L.setup_logging(%r); logging.getLogger('ui.x').warning('hello from %%s', p.name); print(p.name)"
            % (str(ROOT), str(tmp_path)))
    env = dict(os.environ, APPDATA=str(tmp_path))
    names = [subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True,
                            timeout=60).stdout.strip() for _ in range(2)]
    assert len(set(names)) == 2
    for n in names:
        assert f"hello from {n}" in (tmp_path / n).read_text(encoding="utf-8")


def _touch(path, age):
    path.write_text("x", encoding="utf-8")
    t = time.time() - age
    os.utime(path, (t, t))


def test_r177_old_logs_are_cleaned_newest_kept(tmp_path):
    now = time.time()
    logs = [L.instance_log_name(now - 3600 * k, 100 + k) for k in range(14)]
    for k, n in enumerate(logs):
        _touch(tmp_path / n, 3600 * k)
    _touch(tmp_path / (logs[12] + ".1"), 3600 * 12)          # a backup goes with its log
    _touch(tmp_path / L.LOG_NAME, 3600 * 20)                  # the shared log of 1.0.3 (oldest)
    _touch(tmp_path / (L.LOG_NAME + ".2"), 3600 * 21)
    _touch(tmp_path / logs[13], 30)                           # a long-running window writes its old-named file
    other = tmp_path / "signature_extractor_notes.txt"
    _touch(other, 99999)
    current = tmp_path / L.instance_log_name(now, 999)        # this window (not created yet: delay=True)
    removed = L.clean_old_logs(tmp_path, current=current)
    left = sorted(p.name for p in tmp_path.iterdir())
    kept = [logs[13]] + logs[:8]                              # the 9 newest + this window = 10
    assert sorted(kept + [other.name]) == left and removed == 14 + 3 - 9
    assert L.KEEP_LOGS == 10


def test_r177_show_log_selects_this_windows_file(tmp_path, monkeypatch):
    from ui import app as A
    from ui import platform_win
    root = logging.getLogger()
    before = list(root.handlers)
    saved = (root.level, sys.excepthook, __import__("threading").excepthook)
    try:
        path = L.setup_logging(tmp_path)
        logging.getLogger("ui.t").warning("x")
        shown = []
        monkeypatch.setattr(platform_win, "reveal_file", lambda p: shown.append(Path(p)) or True)
        fake = type("F", (), {})()
        assert A.App.show_log_file(fake) and shown == [path]
    finally:
        for h in list(root.handlers):
            if h not in before:
                root.removeHandler(h)
                h.close()
        root.setLevel(saved[0])
        sys.excepthook = saved[1]
        __import__("threading").excepthook = saved[2]
        L._handler = None
        L._path = None
