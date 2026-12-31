"""Remark 197: with a dialog open the main window can be moved by its title bar — a move (same size) does not
re-snapshot or re-render the dialog; a resize re-renders it once, after the size has settled (one debounced
job, no nested ``root.update()``); menus and lists still close on a resize, not on a move."""
import inspect
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.ui_helpers import fresh_app, pump
from ui.dialogs import content as C
from ui.dialogs.about import AboutDialog
from ui.dialogs.content import ContentDialog
from ui.widgets.overlay import MenuItem, MenuPopup, Popup

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    with fresh_app(tmp_path_factory.mktemp("r197")) as a:
        yield a


def _count_renders(dlg):
    n = []
    real = dlg.render
    dlg.render = lambda: (n.append(1), real())[1]
    return n


def _ev(app, w, h):
    return SimpleNamespace(widget=app.root, width=w, height=h)


def _close_all():
    while Popup.current is not None:
        Popup.close_current()


@pytest.mark.parametrize("make", [
    lambda app: AboutDialog(app),
    lambda app: ContentDialog(app, "Заголовок", "Текст", [("ОК", "primary", None)]),
])
def test_r197_moving_the_window_does_not_touch_the_dialog(app, make):
    _close_all()
    app.root.geometry("1280x720+0+0")
    pump(app, 100)
    dlg = make(app)
    pump(app, 100)
    renders = _count_renders(dlg)
    grabs = []
    real_grab = C.grab_window
    C.grab_window = lambda *a, **k: (grabs.append(1), real_grab(*a, **k))[1]
    try:
        for k in range(1, 12):                         # a title-bar drag: only the position changes
            app.root.geometry(f"1280x720+{7 * k}+{3 * k}")
            pump(app, 20)
        W, H = app.root.winfo_width(), app.root.winfo_height()
        for _ in range(20):                            # and Configure events of the same size
            dlg._on_resize(_ev(app, W, H))
        pump(app, ContentDialog.RESNAP_MS + ContentDialog.RESNAP_PAINT_MS + 200)
        assert renders == [] and grabs == [] and dlg._resnap_job is None
        assert not dlg.closed and Popup.current is dlg and dlg.cv.winfo_ismapped()
    finally:
        C.grab_window = real_grab
        dlg.close()


def test_r197_r203_resize_renders_live_and_ends_on_the_final_size(app):
    _close_all()
    root = app.root
    old_min = (root._min_width, root._min_height)
    dlg = None
    try:
        root.minsize(600, 400)
        root.geometry("980x640+0+0")
        pump(app, 150)
        dlg = AboutDialog(app)
        pump(app, 100)
        renders = _count_renders(dlg)
        live = []
        for k in range(1, 8):                              # dragging a border: many sizes in a row
            root.geometry(f"{980 - 10 * k}x{640 - 6 * k}")
            pump(app, 40)
            live.append(len(renders))
        assert live[-1] >= 2                               # remark 203: renders before the resize ends
        assert pump(app, until=lambda: dlg._resnap_job is None, timeout=5)
        assert dlg.backdrop.size == (root.winfo_width(), root.winfo_height()) == (910, 598)
        assert not dlg.closed and Popup.current is dlg
        assert dlg.cv.winfo_ismapped() and all(w.winfo_exists() and w.winfo_ismapped() for w in dlg.widgets)
        assert abs(dlg.px - round((app.width() - dlg.width) / 2, 1)) < 0.2      # centred in the new size

        # a move while a resize is still pending neither stops that resize nor adds a render
        before = len(renders)
        root.geometry("900x590+0+0")
        pump(app, until=lambda: root.winfo_width() == 900, timeout=2)
        assert pump(app, until=lambda: dlg._resnap_job is None, timeout=5)
        single = len(renders) - before
        assert single >= 1
        root.geometry("880x580+0+0")
        pump(app, until=lambda: root.winfo_width() == 880, timeout=2)
        root.geometry("880x580+30+20")
        pump(app, 30)
        assert pump(app, until=lambda: dlg._resnap_job is None, timeout=5)
        assert dlg.backdrop.size == (880, 580)
        done = len(renders)
        root.geometry("880x580+50+30")
        pump(app, 250)
        assert len(renders) == done and dlg._resnap_job is None
    finally:
        if dlg is not None:
            dlg.close()
            assert dlg._resnap_job is None
        root.minsize(*old_min)
        root.geometry("1280x720+0+0")
        pump(app, 100)


@pytest.mark.parametrize("kind", ["field", "help", "colour"])
def test_r203_resize_keeps_entered_text_and_hides_the_whole_dialog_for_capture(app, monkeypatch, kind):
    from ui.dialogs.color_dialog import CustomColorDialog
    from ui.dialogs.formats_help import HelpWindow
    _close_all()
    root = app.root
    old_min = (root._min_width, root._min_height)
    dlg = None
    try:
        root.minsize(600, 400)
        root.geometry("980x640+0+0")
        pump(app, 150)
        if kind == "field":
            dlg = ContentDialog(app, "Т", "Текст", [("ОК", "primary", lambda v: True)], field={"label": "Имя", "value": "a"})
            box = dlg.textbox
        elif kind == "colour":
            dlg = CustomColorDialog(app, None, lambda n, h: None)
            box = dlg.f_name
        else:
            dlg = HelpWindow(app, "formats")
            box = None
        pump(app, 100)
        if box is not None:
            box.set("новое имя")
        hidden = []
        real = C.grab_window

        def grab(r):
            widgets = list(dlg.widgets)
            if getattr(dlg, "area", None) is not None:
                widgets += [dlg.area, dlg.area.bar]
            hidden.append(not any(w.winfo_ismapped() for w in widgets))
            return real(r)
        monkeypatch.setattr(C, "grab_window", grab)
        root.geometry("900x560+0+0")
        pump(app, 60)
        root.geometry("880x550+0+0")
        pump(app, 60)
        assert pump(app, until=lambda: dlg._resnap_job is None, timeout=5)
        assert hidden and all(hidden)
        assert dlg.backdrop.size == (880, 550)
        if kind == "field":
            assert dlg.textbox.get() == "новое имя" and dlg.field["value"] == "a"
        elif kind == "colour":
            assert dlg.f_name.get() == "новое имя"
        else:
            assert dlg.area.winfo_ismapped()
    finally:
        if dlg is not None:
            dlg.close()
        root.minsize(*old_min)
        root.geometry("1280x720+0+0")
        pump(app, 100)


def test_r197_close_during_the_debounce_cancels_the_job(app):
    _close_all()
    dlg = ContentDialog(app, "Т", "Т", [("ОК", "primary", None)])
    pump(app, 50)
    renders = _count_renders(dlg)
    dlg._on_resize(_ev(app, app.root.winfo_width() + 40, app.root.winfo_height()))
    assert dlg._resnap_job is not None
    dlg.close()
    assert dlg._resnap_job is None
    pump(app, ContentDialog.RESNAP_MS + ContentDialog.RESNAP_PAINT_MS + 100)
    assert renders == []


def test_r197_menu_closes_on_resize_not_on_move(app):
    _close_all()
    # the CI runner's screen is small and Windows clamps larger windows to it (1008 × 681 there),
    # so use sizes well below that and restore the minimum afterwards
    root = app.root
    old_min = (root._min_width, root._min_height)
    try:
        root.minsize(600, 400)
        root.geometry("900x600+0+0")
        pump(app, 150)
        before = (root.winfo_width(), root.winfo_height())
        menu = MenuPopup(app, [MenuItem("Пункт", lambda: None)], 400, 100)
        pump(app, 50)
        root.geometry("900x600+40+30")
        pump(app, 150)
        assert (root.winfo_width(), root.winfo_height()) == before
        assert not menu.closed and Popup.current is menu
        root.geometry("850x550+40+30")
        assert pump(app, until=lambda: menu.closed, timeout=3)
        assert (root.winfo_width(), root.winfo_height()) != before
    finally:
        _close_all()
        root.minsize(*old_min)
        root.geometry("1280x720+0+0")
        pump(app, 100)


def test_r197_no_nested_update_and_only_the_known_configure_bindings():
    src = inspect.getsource(C.ContentDialog)
    assert "root.update()" not in src
    binds = []
    for p in (ROOT / "ui").rglob("*.py"):
        for _m in re.finditer(r'bind(?:_all)?\("<Configure>"', p.read_text(encoding="utf-8")):
            binds.append(p.relative_to(ROOT).as_posix())
    assert sorted(binds) == ["ui/app.py", "ui/dialogs/content.py"]
