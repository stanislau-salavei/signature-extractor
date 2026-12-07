"""Shared helpers for UI tests that need a fresh app with their own settings file (remarks 127–135)."""
import contextlib
import importlib
import json
import os
import time

import pytest


def has_display() -> bool:
    """Remark 146: Windows always has a desktop for Tk (the CI runner too); elsewhere an X display is needed."""
    return os.name == "nt" or bool(os.environ.get("DISPLAY"))


@contextlib.contextmanager
def fresh_app(tmp, settings=None, raw=None, lang="ru", theme="light", size="1280x720"):
    """A new App with ``settings`` (dict, merged into theme/language) or ``raw`` (exact file bytes/text)
    in ``tmp``/Signature Extractor/settings.json; environment restored afterwards."""
    if not has_display():
        pytest.skip("no X display")
    old = {k: os.environ.get(k) for k in ("APPDATA", "USERPROFILE", "LANG", "LOCALAPPDATA", "SE_SYSTEM_LANGUAGE")}
    os.environ["APPDATA"] = os.environ["USERPROFILE"] = os.environ["LOCALAPPDATA"] = str(tmp)
    os.environ["LANG"] = "ru_RU.UTF-8"
    os.environ["SE_SYSTEM_LANGUAGE"] = "ru"      # remark 146: a Russian «system» on the English Windows runner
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


def descendants(widget):
    """Every Tk widget under ``widget`` (depth first)."""
    out, stack = [], list(widget.winfo_children())
    while stack:
        w = stack.pop()
        out.append(w)
        stack.extend(w.winfo_children())
    return out


def open_photo(app, paths, timeout=25):
    """Open ``paths`` and wait for screen 2 with a result."""
    while current_dialog() is not None:
        current_dialog().close()
    app.go_home()
    app.open_paths(list(paths))
    assert pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.result is not None,
                timeout=timeout)


def signature_sheet(path, shift=0, size=(900, 600)):
    """A paper-coloured photo with one blue zigzag «signature», saved at 300 DPI."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, (236, 232, 222))
    ImageDraw.Draw(im).line([(120 + 50 * k, 200 + shift + (45 if k % 2 else -45)) for k in range(8)],
                            fill=(30, 50, 150), width=8)
    im.save(path, dpi=(300, 300))
    return path
