"""Remark 81: the log file in %APPDATA%\\Signature Extractor (rotating, UTF-8).

Remark 177: every window (process) writes its own file ``signature_extractor_<date>_<time>_<pid>.log`` with
its own backups ``.1`` … ``.3`` — on Windows a rename at 1 MB fails while another process has the file open,
so one shared file stopped rotating with two windows open.  At start the 10 newest logs are kept
(:data:`KEEP_LOGS`, with their backups; the single ``signature_extractor.log`` of 1.0.3 and older counts as
one of them), older ones are removed; a file another window still holds is skipped.

Every caught error is written there (``log.debug`` for expected ones, ``log.warning`` / ``log.exception`` for
real failures); the app's own loggers (``core.*``, ``ui.*``, ``main``) go to the file from DEBUG, other
libraries from WARNING.  Uncaught errors of the main thread, worker threads and Tk callbacks are logged too.
The windowed exe has no console, so stderr is used only when there is one."""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from core.settings import get_app_data_dir

LOG_PREFIX = "signature_extractor"
LOG_NAME = LOG_PREFIX + ".log"   # the one file of 1.0.3 and older (removed by the clean-up in time)
LOG_GLOB = LOG_PREFIX + "*.log*"  # every log and backup, old and new (the uninstaller removes these)
MAX_BYTES = 1_000_000          # ~1 MB per file
BACKUPS = 3                    # <log>.1 … .3
KEEP_LOGS = 10                 # remark 177: logs of the last windows kept at start (with their backups)
FORMAT = "%(asctime)s %(levelname)s %(name)s [%(threadName)s]: %(message)s"
OWN = ("core", "ui", "main", "__main__")

_handler: Optional[RotatingFileHandler] = None
_path: Optional[Path] = None
_LOG_RE = re.compile(r"^" + re.escape(LOG_PREFIX) + r"(_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_\d+)?\.log(\.\d+)?$")


def instance_log_name(now: Optional[float] = None, pid: Optional[int] = None) -> str:
    """Remark 177: ``signature_extractor_2026-12-10_14-05-33_1234.log`` — this window's own log."""
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(time.time() if now is None else now))
    return f"{LOG_PREFIX}_{stamp}_{os.getpid() if pid is None else pid}.log"


def log_path(app_dir: Optional[Path] = None) -> Path:
    """This window's log file (after :func:`setup_logging`); otherwise a new instance name in ``app_dir``."""
    if app_dir is None and _path is not None:
        return _path
    if app_dir is None:
        app_dir = get_app_data_dir()
    return Path(app_dir) / instance_log_name()


def clean_old_logs(app_dir: Path, keep: int = KEEP_LOGS, current: Optional[Path] = None) -> int:
    """Remark 177: remove all but the ``keep`` newest logs (a log = its file and its backups, newest by the
    latest change of any of them); ``current`` is never removed.  Returns the number of files removed."""
    groups: dict = {}
    try:
        entries = list(os.scandir(app_dir))
    except OSError:
        logging.getLogger(__name__).debug("clean_old_logs: cannot list %s", app_dir, exc_info=True)
        return 0
    for e in entries:
        m = _LOG_RE.match(e.name)
        if not m:
            continue
        base = e.name[: len(e.name) - len(m.group(2) or "")]
        try:
            mtime = e.stat(follow_symlinks=False).st_mtime
        except OSError:
            logging.getLogger(__name__).debug("clean_old_logs: cannot read %s", e.path, exc_info=True)
            continue
        files, newest = groups.get(base, ([], 0.0))
        files.append(e.path)
        groups[base] = (files, max(newest, mtime))
    if current is not None:
        groups.pop(Path(current).name, None)
        keep -= 1
    order = sorted(groups.items(), key=lambda kv: (kv[1][1], kv[0]), reverse=True)
    removed = 0
    for _, (files, _) in order[max(0, keep):]:
        for f in files:
            try:
                os.unlink(f)
                removed += 1
            except OSError:            # another window still writes it (Windows): next time
                logging.getLogger(__name__).debug("cannot remove old log %s", f, exc_info=True)
    return removed


def setup_logging(app_dir: Optional[Path] = None) -> Path:
    """Attach the rotating file handler (once per process) and the hooks for uncaught errors."""
    global _handler, _path
    folder = Path(app_dir) if app_dir is not None else get_app_data_dir()
    path = folder / instance_log_name()
    root = logging.getLogger()
    if _handler is not None:
        root.removeHandler(_handler)
        _handler.close()
    root.setLevel(logging.WARNING)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8", delay=True)
        _handler.setFormatter(logging.Formatter(FORMAT))
        _handler.setLevel(logging.DEBUG)
        root.addHandler(_handler)
        _path = path
    except OSError:
        _handler = None
        _path = None
        logging.getLogger(__name__).warning("cannot open the log file %s", path, exc_info=True)
    if sys.stderr is not None and not any(type(h) is logging.StreamHandler for h in root.handlers):
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter(FORMAT))
        sh.setLevel(logging.INFO)
        root.addHandler(sh)
    for name in OWN:
        logging.getLogger(name).setLevel(logging.DEBUG)
    _install_hooks()
    removed = clean_old_logs(folder, current=path)
    if removed:
        logging.getLogger(__name__).info("removed %d old log file(s)", removed)
    return path


def _install_hooks() -> None:
    log = logging.getLogger("main")

    def excepthook(tp, val, tb):
        log.critical("uncaught error", exc_info=(tp, val, tb))

    def thread_hook(args):
        log.error("uncaught error in thread %s", getattr(args.thread, "name", "?"),
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    sys.excepthook = excepthook
    threading.excepthook = thread_hook


def tk_callback_error(tp, val, tb) -> None:
    """Tk's report_callback_exception: an error in a button / timer callback goes to the log."""
    logging.getLogger("ui").error("error in a Tk callback", exc_info=(tp, val, tb))
