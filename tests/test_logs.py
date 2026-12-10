"""core/logs.py: the log file, warnings for unexpected exceptions, Tk callback errors."""
import ast
import logging
import sys
import threading
from pathlib import Path




ROOT = Path(__file__).resolve().parents[1]


CSV = ROOT / "i18n" / "strings_ru_en.csv"


# ================================================================== 81: log file
def test_r81_log_file_rotating_and_written(tmp_path):
    from logging.handlers import RotatingFileHandler
    from core import logs as L
    root = logging.getLogger()
    saved = (list(root.handlers), root.level, sys.excepthook, threading.excepthook,
             {n: logging.getLogger(n).level for n in L.OWN})
    try:
        path = L.setup_logging(tmp_path)
        assert path.parent == tmp_path and L._LOG_RE.match(path.name) and path.name != L.LOG_NAME   # remark 177
        assert L.log_path() == path
        h = [x for x in root.handlers if isinstance(x, RotatingFileHandler)]
        assert len(h) == 1 and h[0].maxBytes == 1_000_000 and h[0].backupCount == 3
        from core import i18n
        i18n.I18n(CSV, "ru").t("process.meta", n="{", w=1)                 # a caught formatting error
        logging.getLogger("ui.test").debug("debug from the app")
        logging.getLogger("PIL.test").debug("library debug")              # libraries: warnings only
        try:
            raise ValueError("boom")
        except ValueError:
            sys.excepthook(*sys.exc_info())
        h[0].flush()
        text = path.read_text(encoding="utf-8")
        assert "debug from the app" in text and "library debug" not in text
        assert "uncaught error" in text and "ValueError: boom" in text
    finally:
        for x in list(root.handlers):
            if x not in saved[0]:
                root.removeHandler(x)
                x.close()
        root.setLevel(saved[1])
        sys.excepthook, threading.excepthook = saved[2], saved[3]
        for n, lv in saved[4].items():
            logging.getLogger(n).setLevel(lv)
        L._handler = None


def test_r81_tk_callback_errors_go_to_the_log(app):
    from core.logs import tk_callback_error
    assert app.root.report_callback_exception is tk_callback_error
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert any(c.endswith("setup_logging") for c in calls)


def test_r115_unexpected_exceptions_warn(app, caplog, monkeypatch):
    import logging
    from core import batch as B
    from tests.ui_helpers import pump
    from ui import app as A

    def no_abspath(p):
        raise ValueError("bad path")
    caplog.set_level(logging.WARNING)
    with monkeypatch.context() as m:
        m.setattr(B.os.path, "abspath", no_abspath)
        assert B.path_key(Path("x/y.png")) == str(Path("x/y.png"))
    assert any(r.levelno == logging.WARNING and r.message.startswith("path_key") for r in caplog.records)

    def boom(root):
        raise RuntimeError("no scaling")
    monkeypatch.setattr(A.ctk.ScalingTracker, "get_window_scaling", boom)
    assert app._window_scale() == 1.0
    assert any(r.levelno == logging.WARNING and r.message.startswith("_window_scale") for r in caplog.records)

    def done(v):
        raise RuntimeError("callback bug")
    app.worker.submit("t115", lambda: 1, done, None)
    pump(app, until=lambda: any(r.message == "worker callback failed" for r in caplog.records), timeout=5)
    assert any(r.levelno == logging.ERROR and r.message == "worker callback failed" and r.exc_info
               for r in caplog.records)
