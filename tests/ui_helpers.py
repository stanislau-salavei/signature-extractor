"""Shared helpers for UI tests that need a fresh app with their own settings file (remarks 127–135)."""
import contextlib
import importlib
import json
import os
import time

import pytest


@contextlib.contextmanager
def fresh_app(tmp, settings=None, raw=None, lang="ru", theme="light", size="1280x720"):
    """A new App with ``settings`` (dict, merged into theme/language) or ``raw`` (exact file bytes/text)
    in ``tmp``/Signature Extractor/settings.json; environment restored afterwards."""
    if not os.environ.get("DISPLAY"):
        pytest.skip("no X display")
    old = {k: os.environ.get(k) for k in ("APPDATA", "USERPROFILE", "LANG", "LOCALAPPDATA")}
    os.environ["APPDATA"] = os.environ["USERPROFILE"] = os.environ["LOCALAPPDATA"] = str(tmp)
    os.environ["LANG"] = "ru_RU.UTF-8"
    d = tmp / "Signature Extractor"
    d.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        (d / "settings.json").write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
    else:
        (d / "settings.json").write_text(json.dumps({"theme": theme, "language": lang, **(settings or {})}))
    import core.settings
    importlib.reload(core.settings)
    from ui import app as A
    a = A.App([])
    a.root.geometry(f"{size}+0+0")
    a.root.update()
    try:
        yield a
    finally:
        from ui.widgets.overlay import Popup
        while Popup.current is not None:
            Popup.close_current()
        try:
            a.root.destroy()
        except Exception:
            pass
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def pump(app, ms=50, until=None, timeout=15.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            return True
        time.sleep(0.01)
    return until() if until is not None else True


def current_dialog():
    from ui.widgets.overlay import Popup
    return Popup.current
