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


# Shared UI fixtures (remark 137): one new App per test module, Russian, light theme, its own settings file.
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    """The main window at 1280×720."""
    with fresh_app(tmp_path_factory.mktemp("app")) as a:
        yield a


@pytest.fixture(scope="module")
def app_small(tmp_path_factory):
    """The main window at its minimum size, 1024×616."""
    with fresh_app(tmp_path_factory.mktemp("app_small"), size="1024x616") as a:
        yield a


@pytest.fixture(scope="module")
def settings_app(tmp_path_factory):
    """1024×768 with «Параметры» open and screen 3 created (not shown), for the settings and export cards."""
    with fresh_app(tmp_path_factory.mktemp("settings_app"), size="1024x768") as a:
        from ui.pages.export_page import ExportPage
        a.export_page = ExportPage(a.root, a)
        a.open_settings()
        pump(a, 300)
        yield a


@pytest.fixture
def settings_mod(tmp_path, monkeypatch):
    """core.settings reloaded with APPDATA in a temporary folder."""
    import importlib
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import core.settings as mod
    return importlib.reload(mod)
