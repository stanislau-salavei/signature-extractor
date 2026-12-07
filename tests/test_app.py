"""ui/app.py: the main window, the ⋯ menu, language switch, the smoke report."""
import importlib
import json
import os
import re
import time

import pytest
from PIL import Image
from PIL import ImageDraw
from tests.ui_helpers import has_display



def pump(app_small, ms=50, until=None, timeout=20.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app_small.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def _close_popups():
    from ui.widgets.overlay import Popup
    while Popup.current is not None:
        Popup.close_current()


@pytest.fixture
def folder(tmp_path):
    from PIL import Image, ImageDraw
    d = tmp_path / "photos"
    d.mkdir()
    for i in range(3):
        im = Image.new("RGB", (900, 560), (239, 236, 227))
        dr = ImageDraw.Draw(im)
        dr.line([(150 + 60 * k + 7 * i, 300 + (60 if k % 2 else -60)) for k in range(10)], fill=(30, 45, 140), width=9)
        im.save(d / f"IMG_{i}.jpg", quality=92, dpi=(300, 300))
    return d


def _open_batch(app_small, folder):
    _close_popups()
    app_small.go_home()
    app_small.open_paths([folder])
    pump(app_small, until=lambda: app_small.batch is not None and app_small.page == "process" and not app_small.batch.busy())
    pump(app_small, 100)


def test_restart_prompt_follows_saved_snapshot(app_small, folder):
    _open_batch(app_small, folder)
    pump(app_small, until=lambda: app_small.batch.ready_for_export())
    assert app_small.has_unsaved()                                # never saved
    app_small.go_export()
    pump(app_small, 100)
    app_small.mark_saved()                                        # a save happens on screen 3
    assert not app_small.has_unsaved()
    app_small.show_page("process")                                # «Назад»
    pump(app_small, 100)
    assert not app_small.has_unsaved()                            # «Назад» / «Далее» is not a change
    app_small.go_export()
    pump(app_small, 100)
    assert not app_small.has_unsaved()
    pg = app_small.export_page
    app_small.mark_saved()
    pg.export_key = lambda: ("changed",)                    # S6/B4: an export setting changed
    assert app_small.has_unsaved()
    del pg.export_key
    app_small.show_page("process")
    pump(app_small, 100)
    app_small.edit(flatten=False)
    assert app_small.has_unsaved()                                # edit after the save
    app_small.undo()
    assert app_small.has_unsaved()                                # B7: Ctrl+Z is a change too
    app_small.mark_saved()
    app_small.remove_photo(app_small.batch.items[-1])
    pump(app_small, 50)
    assert app_small.has_unsaved()                                # B8: «Убрать»
    app_small.mark_saved()
    app_small.mark_save_failed()
    assert app_small.has_unsaved()                                # failed / cancelled save
    _close_popups()


PAPER = (239, 236, 227)


BLUE = (30, 45, 140)


def _photo(size=(1000, 640)):
    return Image.new("RGB", size, PAPER)


def _signature(d, ox=0, oy=0, color=BLUE, width=8):
    pts = [(150 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


def pump_r8(app, ms=50, until=None, timeout=15.0):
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


def _menu_items(app):
    from ui.widgets.overlay import Popup
    app.open_more_menu()
    pump_r8(app, 30)
    items = Popup.current.items
    close_all()
    return items


@pytest.fixture(scope="module")
def doubt_photo(tmp_path_factory):
    p = tmp_path_factory.mktemp("r8") / "two.png"
    im = _photo((1800, 640))
    d = ImageDraw.Draw(im)
    _signature(d)
    _signature(d, ox=900)
    im.save(p, dpi=(300, 300))
    return p


def test_r71_menu_order_and_disabled_on_screen1(app):
    close_all()
    app.go_home()
    pump_r8(app, 30)
    items = _menu_items(app)
    texts = [it.text if it else None for it in items]
    assert texts[:4] == ["Открыть файл", "Добавить папку", "Начать заново", None]
    assert items[2].icon == "reset" and items[2].disabled
    assert app.start_over() is None                         # nothing to start over


def test_r71_start_over_from_the_menu_always_asks(app, doubt_photo):
    close_all()
    if app.page != "process":
        app.open_paths([doubt_photo])
        pump_r8(app, until=lambda: app.page == "process")
    items = _menu_items(app)
    assert not items[2].disabled
    app._work_token = app.work_token() if hasattr(app, "work_token") else None   # «saved» — still asks
    dlg = app.start_over()
    assert dlg is not None and dlg.title == "Начать заново?"
    dlg._activate(1)                                                # «Отмена»
    pump_r8(app, 30)
    assert app.page == "process"
    dlg = app.start_over()
    dlg._activate(0)
    pump_r8(app, 60)
    assert app.page == "import" and app.job is None and app.batch is None


def pump_s5(app, ms=50, until=None, timeout=10.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def popups():
    from ui.widgets.overlay import Popup
    return Popup


def close_all_s5():
    P = popups()
    while P.current is not None:
        P.close_current()


def settings(app):
    close_all_s5()
    if not app.settings_open:
        app.open_settings()
    pump_s5(app, 60)
    sp = app.settings_page
    sp.c_sizes.is_open = True
    sp.sync()
    pump_s5(app, 30)
    return sp


def all_texts(widget):
    out = []
    stack = [widget]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        if w.winfo_class() == "Canvas" and w.winfo_ismapped():
            for item in w.find_all():
                if w.type(item) == "text":
                    out.append(w.itemcget(item, "text"))
    return out


# ------------------------------------------------------------------ 7. language
CYR = re.compile("[А-Яа-яЁё]")


def test_language_switch_retranslates_everything(app):
    app.settings.set("custom_sizes", [])
    app.settings.set("custom_colors", [])
    sp = settings(app)
    for c in (sp.c_theme, sp.c_formats, sp.c_sizes, sp.c_about):
        c.is_open = True
    sp.layout_content()
    sp.area.scroll_to(0)
    app.set_language_pref("en")
    pump_s5(app, 60)
    texts = all_texts(app.root)
    print("EN texts:", len(texts))
    assert len(texts) > 40 and "Settings" in texts and "Add size" in " ".join(texts)
    folder = str(app.settings.save_folder(""))       # remark 83: the folder of the first launch stays
    left = [s for s in texts if CYR.search(s) and s != folder]
    assert left == [], left
    assert app.root.title() == "Signature Extractor"
    app.close_settings()
    app.open_help("formats")
    pump_s5(app, 60)
    left = [s for s in all_texts(app.root) if CYR.search(s)]
    assert left == [], left
    app.close_help()
    app.set_language_pref("ru")
    pump_s5(app, 30)


# ================================================================== remark 92: real window (X display)
def _make_app(tmp, window):
    if not has_display():
        pytest.skip("no X display")
    os.environ["APPDATA"] = os.environ["USERPROFILE"] = str(tmp)
    os.environ["LANG"] = "ru_RU.UTF-8"
    d = tmp / "Signature Extractor"
    d.mkdir(exist_ok=True)
    data = {"theme": "light", "language": "ru"}
    if window is not None:
        data["window"] = window
    (d / "settings.json").write_text(json.dumps(data))
    import core.settings
    importlib.reload(core.settings)
    from ui import app as A
    a = A.App([])
    pump_s6(a, 300)
    return a


def pump_s6(a, ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        a.root.update()
        time.sleep(0.01)


def _saved(tmp):
    return json.loads((tmp / "Signature Extractor" / "settings.json").read_text(encoding="utf-8")).get("window")


@pytest.fixture
def env_restore():
    old = {k: os.environ.get(k) for k in ("APPDATA", "USERPROFILE", "LANG")}
    yield
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_ui_smoke_report(tmp_path, env_restore, monkeypatch):
    a = _make_app(tmp_path, None)
    rep = tmp_path / "smoke.json"
    monkeypatch.setenv("SE_SMOKE_REPORT", str(rep))
    from ui.smoke import maybe_schedule
    assert maybe_schedule(a, 10)
    end = time.time() + 15
    while not rep.exists() and time.time() < end:
        try:
            a.root.update()
        except Exception:
            break
        time.sleep(0.01)
    data = json.loads(rep.read_text(encoding="utf-8"))
    assert data["ok"] and data["version"] == "1.0.2" and data["heic"] == [64, 48] and data["frozen"] is False
    assert _saved(tmp_path) is None                    # the smoke run does not remember a window size


def test_r105_smoke_checks_png_and_jpeg(app):
    from ui import smoke
    out = smoke.report(app)
    assert out["png_jpeg"] == [[40, 30], [40, 30]]


def test_b14_c7_worker_poll_stops_when_idle_and_theme_applied_on_change(app, monkeypatch):
    from tests.ui_helpers import pump
    from ui import app as A
    pump(app, until=lambda: not app.worker.busy(), timeout=10)
    pump(app, 100)
    assert not app._worker_polling                                    # B14: no polling while idle
    got = []
    app.worker.submit("t", lambda: 7, got.append, None)
    assert app._worker_polling
    assert pump(app, until=lambda: got == [7] and not app._worker_polling, timeout=5)
    calls = []                                                        # C7: the theme is applied only on a change
    monkeypatch.setattr(A.Registry, "refresh_all", lambda: calls.append(1))
    app._apply_theme()
    assert calls == []
