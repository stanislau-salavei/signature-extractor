"""Remark 127: closing the window (× / Alt+F4, or quitting to install an update) asks «Закрыть без сохранения?»
on screens 2–3 when processed signatures are not saved; closes at once on screen 1 and after a save; while files
are being written it waits for the end of the save."""
import pytest
from PIL import Image, ImageDraw

from tests.ui_helpers import current_dialog, fresh_app, pump

PAPER, BLUE = (236, 232, 222), (30, 50, 150)


def _sheet(path):
    im = Image.new("RGB", (900, 600), PAPER)
    d = ImageDraw.Draw(im)
    d.line([(120 + 50 * k, 200 + (45 if k % 2 else -45)) for k in range(8)], fill=BLUE, width=8, joint="curve")
    im.save(path, dpi=(300, 300))
    return path


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("r127")
    with fresh_app(tmp) as a:
        a.photo_path = _sheet(tmp / "sheet.png")
        yield a


@pytest.fixture()
def closed(app, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "_close_now", lambda: calls.append("closed"))
    yield calls
    while current_dialog() is not None:
        current_dialog().close()
    app.state.saving = False
    if app.export_page is not None:
        app.export_page._saving = False


def _open(app):
    app.go_home()
    pump(app, 30)
    app.open_paths([app.photo_path])
    assert pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.result is not None,
                timeout=20)


def test_screen1_closes_at_once(app, closed):
    app.go_home()
    pump(app, 30)
    app._on_close()
    assert closed == ["closed"] and current_dialog() is None


def test_unsaved_photo_asks_and_cancel_keeps_the_window(app, closed):
    _open(app)
    assert app.has_unsaved()
    app._on_close()
    dlg = current_dialog()
    assert dlg is not None and closed == []
    assert dlg.title == "Закрыть без сохранения?"
    assert "".join(t for line in dlg.lines for t, _ in line) == "Обработанные подписи не сохранены и будут потеряны."
    assert [(b[0], b[1]) for b in dlg.buttons_spec] == [("Закрыть", "primary"), ("Отмена", "secondary")]
    app._on_close()                                   # a second × does not stack another question
    assert current_dialog() is dlg
    dlg._activate(1)                                  # «Отмена»
    pump(app, 30)
    assert closed == [] and current_dialog() is None and app.page == "process"


def test_unsaved_photo_close_button_and_enter(app, closed):
    _open(app)
    app._on_close()
    dlg = current_dialog()
    dlg.cv.focus_force()
    pump(app, 30)
    dlg.cv.event_generate("<Return>")                # Enter = «Закрыть» (blue)
    pump(app, 30)
    assert closed == ["closed"]


def test_on_screen3_too_and_closes_at_once_after_saving(app, closed):
    _open(app)
    app.go_export()
    pump(app, until=lambda: app.page == "export", timeout=10)
    app._on_close()
    assert current_dialog() is not None and current_dialog().title == "Закрыть без сохранения?"
    current_dialog()._activate(1)
    pump(app, 30)
    app.mark_saved()
    assert not app.has_unsaved()
    app._on_close()
    assert closed == ["closed"] and current_dialog() is None


@pytest.mark.parametrize("saved_after", [True, False])
def test_while_saving_waits_for_the_end(app, closed, saved_after):
    _open(app)
    app.go_export()
    pump(app, until=lambda: app.page == "export", timeout=10)
    app.export_page._saving = True
    app._on_close()
    app._on_close()                                   # pressed twice while saving
    pump(app, 400)
    assert closed == [] and current_dialog() is None   # nothing yet
    if saved_after:
        app.mark_saved()
    app.export_page._saving = False
    pump(app, 400)
    if saved_after:
        assert closed == ["closed"]
    else:                                             # the save failed: the question after all
        assert closed == [] and current_dialog() is not None
        assert current_dialog().title == "Закрыть без сохранения?"


def test_update_install_asks_before_the_installer_starts(app, closed, tmp_path):
    _open(app)
    up = app.updates
    started = []
    up.launcher = lambda p: started.append(p) or True
    up.quit = lambda: closed.append("quit")
    exe = tmp_path / "SignatureExtractor-9.9-setup.exe"
    exe.write_bytes(b"MZ")
    up._downloaded((exe, True, "ok"), None)          # (path, sha ok, signature: remark 129)
    pump(app, 30)
    assert started == [] and current_dialog().title == "Закрыть без сохранения?"
    current_dialog()._activate(1)                     # «Отмена»: no installer, the app stays
    pump(app, 30)
    assert started == [] and closed == []
    up._downloaded((exe, True, "ok"), None)          # (path, sha ok, signature: remark 129)
    pump(app, 30)
    current_dialog()._activate(0)                     # «Закрыть»: installer, then quit
    pump(app, 30)
    assert started == [exe] and closed == ["quit"]


def test_update_install_without_unsaved_work_starts_at_once(app, closed, tmp_path):
    app.go_home()
    pump(app, 30)
    up = app.updates
    started = []
    up.launcher = lambda p: started.append(p) or True
    up.quit = lambda: closed.append("quit")
    exe = tmp_path / "SignatureExtractor-9.9-setup.exe"
    up._downloaded((exe, True, "ok"), None)          # (path, sha ok, signature: remark 129)
    assert started == [exe] and closed == ["quit"] and current_dialog() is None


def test_english_texts(app, closed):
    _open(app)
    app.set_language_pref("en")
    try:
        app._on_close()
        dlg = current_dialog()
        assert dlg.title == "Close without saving?"
        assert "".join(t for line in dlg.lines for t, _ in line) == "The processed signatures haven't been saved and will be lost."
        assert [b[0] for b in dlg.buttons_spec] == ["Close", "Cancel"]
    finally:
        app.set_language_pref("ru")


def test_real_close_on_screen1(tmp_path):
    import tkinter as tk
    with fresh_app(tmp_path) as a:
        a._on_close()
        with pytest.raises(tk.TclError):
            a.root.winfo_exists()
