"""core/state.py: the application state behind ui.app.App."""
import time
from pathlib import Path
from types import SimpleNamespace

import pytest



ROOT = Path(__file__).resolve().parents[1]


# ================================================================== 82: state controller
def test_r82_state_module_without_ui():
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-c", "import sys, core.state; "
                        "print(sorted(m for m in sys.modules if m.split('.')[0] in ('tkinter', 'customtkinter', 'ui')))"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "[]", r.stdout + r.stderr       # no UI is loaded with it
    from core.state import AppState
    s = AppState(loaded_max=2)
    assert s.page == "import" and not s.has_photos() and not s.overlay_open() and not s.can_export()
    with pytest.raises(ValueError):
        s.set_page("nowhere")
    jobs = [SimpleNamespace(id=i, version=0, result=SimpleNamespace(empty=False)) for i in range(4)]
    s.job = jobs[0]
    s.set_page("process")
    assert s.has_photos() and s.can_export() and s.has_unsaved()
    s.mark_saved("k")
    assert not s.has_unsaved("k") and s.has_unsaved("other")
    jobs[0].version = 1
    assert s.has_unsaved("k")
    s.job = jobs[3]
    out = []
    for j in jobs:
        out += s.touch(j)
    assert out == [jobs[0], jobs[1]] and s.is_recent(jobs[3])


def test_r82_app_attributes_live_in_the_state(app):
    from core.state import AppState
    assert isinstance(app.state, AppState)
    close_all()
    app.go_home()
    pump(app, 20)
    assert app.page == app.state.page == "import" and app.job is app.state.job is None
    app.settings_open = True
    assert app.state.settings_open and app.overlay_open()
    app.settings_open = False
    app._work_token = "x"
    assert app.state.saved_token == "x"
    app._work_token = None
    from ui.app import App
    for name in ("page", "job", "batch", "saving", "settings_open", "help_open", "_load_error_shown", "_work_token"):
        assert isinstance(getattr(App, name), property), name             # stored in AppState, not on the App
    app.job = None
    assert app.state.job is None and "job" not in vars(app) and "page" not in vars(app)


def pump(app, ms=50, until=None, timeout=15.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def close_all():
    from ui.widgets.overlay import Popup
    while Popup.current is not None:
        Popup.close_current()
