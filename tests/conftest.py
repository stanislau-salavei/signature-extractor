import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import os  # noqa: E402

# stage 5: the app must not ask GitHub for updates while the tests run (the silent start-up check)
os.environ.setdefault("SE_NO_UPDATE_CHECK", "1")

import pytest  # noqa: E402

from tests.ui_helpers import fresh_app, pump  # noqa: E402

from ui import platform_win as _platform_win  # noqa: E402
REAL_SYSTEM_ACCENT = _platform_win.system_accent  # noqa: E402


# Shared UI fixtures (remark 137): one new App per test module, Russian, light theme, its own settings file.
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    """The main window at 1280×720."""
    with fresh_app(tmp_path_factory.mktemp("app")) as a:
        yield a


@pytest.fixture
def app_small(app):
    """The same window at its minimum size, 1024×616 (only one Tk root may live at a time)."""
    yield from _sized(app, "1024x616")


@pytest.fixture
def settings_app(app):
    """1024×768 with «Параметры» open and screen 3 created (not shown), for the settings and export cards."""
    from ui.pages.export_page import ExportPage
    if app.export_page is None:
        app.export_page = ExportPage(app.root, app)
    gen = _sized(app, "1024x768")
    next(gen)
    if not app.settings_open:
        app.open_settings()
        pump(app, 300)
    yield app
    next(gen, None)


def _sized(app, size):
    from ui.widgets.overlay import Popup
    app.root.geometry(f"{size}+0+0")
    pump(app, 100)
    yield app
    while Popup.current is not None:
        Popup.close_current()
    app.root.geometry("1280x720+0+0")
    pump(app, 50)


@pytest.fixture
def settings_mod(tmp_path, monkeypatch):
    """core.settings reloaded with APPDATA in a temporary folder."""
    import importlib
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import core.settings as mod
    return importlib.reload(mod)


@pytest.fixture(autouse=True, scope="session")
def _default_accent():
    """Remark 200: tests use the app's default accent on every system (the Windows runner has its own);
    tests/test_r200_system_accent.py sets its own colours."""
    from ui import platform_win
    from ui.theme import Theme
    original = platform_win.system_accent
    platform_win.system_accent = lambda: None
    Theme.set_accent(None)
    try:
        yield
    finally:
        platform_win.system_accent = original
