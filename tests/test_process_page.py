"""Screen 2 (ui/pages/process_page.py, ui/pages/preview.py): bars, tools, batch strip."""
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from PIL import ImageDraw

from core import batch as B
from core import processing as P
from core import rotation as R


PAPER, BLUE = (236, 232, 222), (30, 50, 150)


def _sheet(size=(900, 600)):
    """A wide synthetic signature in the upper left part (asymmetric, so every turn is visible)."""
    im = Image.new("RGB", size, PAPER)
    d = ImageDraw.Draw(im)
    pts = [(120 + 50 * k, 200 + (45 if k % 2 else -45)) for k in range(8)]
    d.line(pts, fill=BLUE, width=8, joint="curve")
    d.line([(110, 290), (520, 280)], fill=BLUE, width=6)
    return im


# ------------------------------------------------------------------ the window (Ctrl+R, undo, reset, toolbar)
@pytest.fixture(scope="module")
def sheet_file(tmp_path_factory):
    p = tmp_path_factory.mktemp("r123") / "sheet.png"
    _sheet().save(p, dpi=(300, 300))
    return p


def _open(app, path):
    close_all()
    app.go_home()
    app.open_paths([path])
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed and not app.job.busy,
         timeout=30)
    pump(app, 100)


def _idle(app):
    pump(app, until=lambda: not app.job.busy, timeout=30)
    pump(app, 50)


def _key(app, shift=False):
    ws = app.root.tk.call("tk", "windowingsystem")
    return app._ctrl_key(SimpleNamespace(keysym="R" if shift else "r", keycode=27, state=1 if shift else 0)) \
        if ws else None


def test_toolbar_rotate_group(app, sheet_file):
    _open(app, sheet_file)
    tb = app.process_page.toolbar
    assert tb.rot_left.lx == tb.redo.lx + 32 + 17 and tb.rot_right.lx == tb.rot_left.lx + 36
    assert tb.sep2_x == tb.redo.lx + 32 + 8
    assert (tb.rot_left.lw, tb.rot_left.lh, tb.rot_left.ly) == (32, 32, 6)
    assert tb.rot_left.tooltip() == "Повернуть против часовой стрелки (Ctrl+Shift+R)"
    assert tb.rot_right.tooltip() == "Повернуть по часовой стрелке (Ctrl+R)"
    assert tb.zoom_out.lx > tb.rot_right.lx + 32


def test_rotate_undo_redo_reset(app, sheet_file):
    _open(app, sheet_file)
    job = app.job
    w, h = job.photo.size
    app.process_page.on_frame((100, 80, 300, 200))
    app.process_page.on_erase(P.EraserStroke(((150.0, 120.0), (200.0, 130.0)), 5.0))
    _idle(app)
    app.rotate(1)
    assert job.state.rotation == 90 and job.photo.size == (h, w)          # turned at once
    assert job.result.mask.shape == (w, h)
    assert job.state.frame == R.turn_frame((100, 80, 300, 200), (w, h), 1)
    assert job.state.eraser[0].points[0] == R.turn_point(150.0, 120.0, (w, h), 1)
    assert app.process_page.preview.zoom == 1.0 and app.process_page.preview.center is None
    _idle(app)
    assert job.result.mask.shape == (w, h)
    app.undo()
    assert job.state.rotation == 0 and job.photo.size == (w, h) and job.state.frame == (100, 80, 300, 200)
    app.redo()
    assert job.state.rotation == 90 and job.photo.size == (h, w)
    _key(app, shift=True)                                                  # Ctrl+Shift+R: back left
    assert job.state.rotation == 0
    _key(app)
    _key(app)                                                              # Ctrl+R twice: 180°
    assert job.state.rotation == 180 and job.photo.size == (w, h)
    _idle(app)
    app.process_page.reset_frame()                                         # «Сбросить к авто»
    assert job.state.rotation == 0 and job.state.frame is None
    assert np.allclose(job.state.eraser[0].points, ((150.0, 120.0), (200.0, 130.0)))
    _idle(app)
    assert job.result.mask.shape == (h, w)


def test_rotate_only_on_screen_2(app, sheet_file):
    _open(app, sheet_file)
    job = app.job
    app.go_export()
    pump(app, 100)
    assert app.page == "export"
    _key(app)
    assert job.state.rotation == 0
    app.back_to_process()
    pump(app, 100)
    app.rotate(-1)
    assert job.state.rotation == 270
    _idle(app)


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


def all_texts(widget):
    out, stack = [], [widget]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        if w.winfo_class() == "Canvas" and w.winfo_ismapped():
            out += [w.itemcget(i, "text") for i in w.find_all() if w.type(i) == "text"]
    return out


def _ai_free(s: str) -> bool:
    s = s.replace("AutoCAD", "")
    return "AI" not in s and "ИИ" not in s and "нейросет" not in s.lower() and "видеокарт" not in s.lower()


@pytest.fixture(scope="module")
def doubt_photo10(tmp_path_factory):
    p = tmp_path_factory.mktemp("r10") / "two.png"
    im = _photo((1800, 640))
    d = ImageDraw.Draw(im)
    _signature(d)
    _signature(d, ox=900)
    im.save(p, dpi=(300, 300))
    return p


def test_r77_single_photo_doubt_bar_under_the_image(app, doubt_photo10):
    close_all()
    app.go_home()
    app.open_paths([doubt_photo10])
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed)
    pump(app, 150)
    pp = app.process_page
    assert app.batch is None and app.job.status == "doubt"
    assert not hasattr(pp, "c_ai")
    assert pp.warn_bar.visible and not pp.strip.visible
    assert pp.preview.ly + pp.preview.lh < pp.warn_bar.ly                     # under the image
    assert abs((pp.warn_bar.ly + pp.warn_bar.lh) - (pp.lh - 64 - 16)) < 1     # at the bottom, like the batch bar
    assert "На фото несколько подписей" in pp.warn_bar.msg                     # remark 89: the reason inside
    assert pp.meta_y < pp.warn_bar.ly
    texts = all_texts(pp)
    assert all(_ai_free(s) for s in texts)


PAPER_r8 = (239, 236, 227)


BLUE_r8 = (30, 45, 140)


def _photo(size=(1000, 640)):
    return Image.new("RGB", size, PAPER_r8)


def _signature(d, ox=0, oy=0, color=BLUE_r8, width=8):
    pts = [(150 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


ROOT = Path(__file__).resolve().parents[1]


CSV = ROOT / "i18n" / "strings_ru_en.csv"


PAPER_r11 = (246, 245, 241)


def _one(path):
    im = _photo()
    _signature(ImageDraw.Draw(im))
    im.save(path, dpi=(300, 300))


def _two(path):
    im = _photo((1800, 640))
    d = ImageDraw.Draw(im)
    _signature(d)
    _signature(d, ox=900)
    im.save(path, dpi=(300, 300))


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    """photo 1–3 fine, photo 4 two signatures (doubt), photo 5 blank (not found)."""
    d = tmp_path_factory.mktemp("r11mixed")
    for i in (1, 2, 3):
        _one(d / f"photo_{i}.png")
    _two(d / "photo_4.png")
    Image.new("RGB", (1200, 800), PAPER_r11).save(d / "photo_5.png", dpi=(300, 300))
    return d


def _open_r11(app, paths):
    close_all()
    app.go_home()
    app.open_paths(paths)
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed
         and (app.batch is None or not app.batch.busy()), timeout=30)
    pump(app, 150)


def _select(app, name):
    b = app.batch
    i = next(k for k, j in enumerate(b.items) if j.path.name == name)
    app.select_photo(i)
    pump(app, until=lambda: app.job is b.items[i] and app.job.processed, timeout=15)
    pump(app, 100)


# ================================================================== 89: the reason inside the yellow card
def test_r89_no_separate_reason_widgets(app, mixed):
    from tests.ui_helpers import descendants
    from ui.widgets.batch import InfoBar
    assert set(InfoBar.FILL) == {"warn", "ok", "info"}
    _open_r11(app, [mixed])
    bars = [w for w in descendants(app.process_page) if isinstance(w, InfoBar)]
    assert bars and {b.kind for b in bars} <= {"warn", "ok", "info"}          # the reason is inside the yellow card


def test_r89_infobar_lines_and_height(app):
    from ui.widgets.batch import InfoBar
    ib = InfoBar(app.process_page, app, "warn")
    ib.set("Требует внимания", "")
    assert ib.height() == 48.0 and ib.lines() == []
    ib.set("Требует внимания", "одна причина")
    assert ib.height() == pytest.approx(54.8) and ib.lines() == ["одна причина"]
    ib.set("Требует внимания", "первая\nвторая\nтретья")
    assert ib.lines() == ["первая", "вторая", "третья"]
    assert ib.height() == pytest.approx(54.8 + 2 * InfoBar.LINE)
    ib.destroy()


def test_r89_several_reasons_one_per_line():
    from core.i18n import I18n
    from ui.pages.process_page import doubt_text
    i = I18n(CSV, "ru")
    assert doubt_text(i.t, ("pale", "busy")).split("\n") == [i.t("batch.doubt.pale"), i.t("batch.doubt.busy")]


def test_r89_single_photo_doubt_reason_inside(app, tmp_path):
    p = tmp_path / "two.png"
    _two(p)
    _open_r11(app, [p])
    pp = app.process_page
    assert app.batch is None and app.job.status == "doubt"
    wb = pp.warn_bar
    assert wb.visible and wb.title == "Требует внимания"
    assert wb.lines() == [app.t("batch.doubt.several")]
    assert not hasattr(pp, "note") and not hasattr(pp, "reason")
    assert pp.preview.ly + pp.preview.lh < wb.ly
    assert abs(wb.ly + wb.lh - (pp.lh - 64 - 16)) < 1                     # at the bottom of the column
    assert pp.meta_y < wb.ly


def test_r89_single_photo_not_found_reason_inside(app, tmp_path):
    p = tmp_path / "blank.png"
    Image.new("RGB", (1200, 800), PAPER_r11).save(p, dpi=(300, 300))
    _open_r11(app, [p])
    pp = app.process_page
    assert app.job.status == "attention"
    assert pp.warn_bar.title == "Требует внимания" and pp.warn_bar.msg == app.t("batch.reason_not_found")
    assert pp.bar.next.disabled


def test_r89_batch_doubt_and_not_found_reason_inside(app, mixed):
    _open_r11(app, [mixed])
    pp = app.process_page
    b = app.batch
    assert b is not None and len(b.items) == 5
    _select(app, "photo_4.png")
    assert app.job.status == "doubt"
    wb = pp.warn_bar
    assert wb.visible and wb.action.visible and wb.title == app.tn("batch.attention_bar", 2)
    assert wb.lines() == [app.t("batch.doubt.several")]
    assert pp.preview.ly + pp.preview.lh < wb.ly < pp.strip.ly             # card between the image and the strip
    _select(app, "photo_5.png")
    assert app.job.status == "attention"
    assert wb.lines() == [app.t("batch.reason_not_found")]                  # no reason bar above the preview (40)
    assert pp.preview.ly == 52.0
    _select(app, "photo_1.png")                                             # a fine photo: remark 90 — title only
    assert wb.lines() == [] and wb.height() == 48.0


@pytest.fixture(scope="module")
def mixed12(tmp_path_factory):
    d = tmp_path_factory.mktemp("r12mixed")
    for i in (1, 2):
        _one(d / f"photo_{i}.png")
    _two(d / "photo_3.png")
    Image.new("RGB", (1200, 800), PAPER_r11).save(d / "photo_4.png", dpi=(300, 300))
    return d


def test_r90_selected_photo_without_reason_has_title_only(app, mixed12):
    _open_r11(app, [mixed12])
    pp, b = app.process_page, app.batch
    assert b is not None and len(b.blocking()) == 1                     # photo 4: no signature
    _select(app, "photo_1.png")
    wb = pp.warn_bar
    assert app.job.status == "ready"
    assert wb.visible and wb.title == app.tn("batch.attention_bar", 2) and wb.action.visible
    assert wb.msg == "" and wb.lines() == [] and wb.height() == 48.0
    assert pp.bar.next.disabled                                         # export still locked by photo 4
    _select(app, "photo_4.png")
    assert wb.lines() == [app.t("batch.reason_not_found")]             # 89 unchanged
    _select(app, "photo_3.png")
    assert wb.lines() == [app.t("batch.doubt.several")]


# ------------------------------------------------------------------ 26: live crop frame
def _preview():
    pv_mod = pytest.importorskip("ui.pages.preview")
    pv = object.__new__(pv_mod.Preview)
    res = SimpleNamespace(frame=(10, 10, 100, 50))
    pv.app = SimpleNamespace(job=SimpleNamespace(result=res))
    pv.drag, pv.pending_frame, pv._await = None, None, None
    pv._redraw_after, pv._last_redraw = None, 0.0
    return pv, res


def test_live_frame_during_drag_and_until_reprocessed():
    pv, res = _preview()
    assert pv._live_frame() is None
    pv.drag, pv.pending_frame = ("frame", "r", (0, 0), res.frame), (10, 10, 60, 50)
    assert pv._live_frame() == (10, 10, 60, 50)
    pv.drag, pv.pending_frame = None, None
    pv._await = ((10, 10, 60, 50), res)                          # released, full processing running
    assert pv._live_frame() == (10, 10, 60, 50)
    pv.app.job.result = SimpleNamespace(frame=(10, 10, 60, 50))  # full result arrived
    assert pv._live_frame() is None and pv._await is None


def test_live_redraw_is_throttled(monkeypatch):
    pv, _ = _preview()
    calls, scheduled = [], []
    pv.redraw = lambda: calls.append(1)
    pv.after = lambda ms, fn: scheduled.append((ms, fn)) or "id"
    pv.after_cancel = lambda i: None
    now = [100.0]
    monkeypatch.setattr("ui.pages.preview.time.monotonic", lambda: now[0])
    pv._redraw_live()
    assert len(calls) == 1 and not scheduled
    now[0] += 0.010
    pv._redraw_live()
    pv._redraw_live()                                            # coalesced into one trailing redraw
    assert len(calls) == 1 and len(scheduled) == 1 and scheduled[0][0] <= pv.LIVE_MS
    scheduled[0][1]()
    assert len(calls) == 2


def pump_r6(app_small, ms=50, until=None, timeout=20.0):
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
    pump_r6(app_small, until=lambda: app_small.batch is not None and app_small.page == "process" and not app_small.batch.busy())
    pump_r6(app_small, 100)


def test_apply_all_asks_and_esc_cancels(app_small, folder):
    from ui.widgets.overlay import Popup
    _open_batch(app_small, folder)
    b = app_small.batch
    app_small.edit(flatten=False)
    app_small.apply_to_all()
    dlg = Popup.current
    assert dlg.title == "Применить настройки ко всем?" and "остальным 2 фото" in "".join(s for ln in dlg.lines for s, _ in ln)
    dlg.escape()
    pump_r6(app_small, 50)
    assert sum(not j.state.params.flatten for j in b.items) == 1
    _close_popups()


@pytest.fixture(scope="module")
def doubt_photo(tmp_path_factory):
    p = tmp_path_factory.mktemp("r8") / "two.png"
    im = _photo((1800, 640))
    d = ImageDraw.Draw(im)
    _signature(d)
    _signature(d, ox=900)
    im.save(p, dpi=(300, 300))
    return p


def test_r70_single_photo_doubt_bar_and_reason(app, doubt_photo):
    close_all()
    app.go_home()
    app.open_paths([doubt_photo])
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed)
    pump(app, 150)
    pp = app.process_page
    assert app.batch is None and app.job.status == "doubt" and "several" in app.job.doubts
    assert pp.warn_bar.visible and not pp.strip.visible
    assert pp.warn_bar.title == "Требует внимания" and not pp.warn_bar.action.visible
    assert "На фото несколько подписей" in pp.warn_bar.msg            # remark 89: the reason inside the card
    assert pp.preview.ly < pp.warn_bar.ly                             # remark 77: under the image
    assert not pp.bar.next.disabled                                 # export stays open


def test_r66_exclude_block_only_in_manual_mode(app, doubt_photo):
    close_all()
    app.go_home()
    app.open_paths([doubt_photo])
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed)
    pump(app, 100)
    pp = app.process_page
    card = pp.c_ink
    assert not card.ex_pick.visible and not card.ex_lines             # «Авто»: card unchanged
    h_auto = card.height()
    pp.set_param(ink_mode="manual", ink_rgb=BLUE_r8)
    pump(app, until=lambda: app.job.processed and not app.job.busy)
    pump(app, 60)
    assert card.ex_pick.visible and not card.ex_swatch.visible and card.height() > h_auto
    assert card.ex_lines == ["Щёлкните по печати или фону, чтобы их убрать"]
    pp.toggle_exclude_pipette()
    assert pp.preview.pipette and pp.pipette_target == "exclude"
    assert card.ex_pick.text_color == "accent" and card.pick.text_color is None
    pp.toggle_pipette()                                              # only one eyedropper at a time
    assert pp.preview.pipette and pp.pipette_target == "ink" and card.ex_pick.text_color is None
    pp.toggle_exclude_pipette()
    pp.on_pipette((110, 150, 205))
    pump(app, until=lambda: app.job.processed and not app.job.busy)
    pump(app, 60)
    p = app.job.state.params
    assert p.exclude_rgb == (110, 150, 205) and p.ink_rgb == BLUE_r8 and p.ink_mode == "manual"
    assert card.ex_swatch.visible and card.ex_clear.visible and card.ex_swatch.color == "#6E96CD"
    assert card.ex_lines == ["Точки этого цвета убираются из подписи"]
    pp.clear_exclude()
    pump(app, until=lambda: app.job.processed and not app.job.busy)
    pump(app, 60)
    assert app.job.state.params.exclude_rgb is None and not card.ex_swatch.visible
    pp.set_param(ink_mode="auto")
    pump(app, 60)
    assert not card.ex_pick.visible


PAPER_r9 = (246, 245, 241)


# ================================================================== 74 (UI)
@pytest.fixture(scope="module")
def blank_photo(tmp_path_factory):
    p = tmp_path_factory.mktemp("r9") / "blank.png"
    Image.new("RGB", (1200, 800), PAPER_r9).save(p, dpi=(300, 300))
    return p


def test_r74_single_photo_not_found_card_under_the_image(app, blank_photo):
    from ui.widgets.overlay import Popup
    close_all()
    app.go_home()
    app.open_paths([blank_photo])
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed)
    pump(app, 150)
    pp = app.process_page
    assert app.batch is None and app.job.status == "attention"
    assert Popup.current is None                                      # no dialog 30
    assert pp.warn_bar.visible and not pp.strip.visible and not hasattr(pp, "note")
    assert pp.warn_bar.title == "Требует внимания"
    assert pp.warn_bar.msg == app.t("batch.reason_not_found")
    assert not pp.warn_bar.action.visible
    assert pp.warn_bar.ly > pp.preview.ly                             # under the image, as in the batch
    assert pp.bar.next.disabled


# ------------------------------------------------------------------ test photos
def _photo_s4(path: Path, ink=True, dpi=True, seed=0):
    im = Image.new("RGB", (900, 560), (239, 236, 227))
    if ink:
        d = ImageDraw.Draw(im)
        pts = [(150 + 60 * k + 7 * seed, 300 + (60 if k % 2 else -60)) for k in range(10)]
        d.line(pts, fill=(30, 45, 140), width=9, joint="curve")
        d.line([(140, 360), (780, 330)], fill=(30, 45, 140), width=7)
    im.save(path, quality=92, **({"dpi": (300, 300)} if dpi else {}))
    return path


@pytest.fixture
def folder_s4(tmp_path):
    d = tmp_path / "photos"
    d.mkdir()
    for i in range(6):
        _photo_s4(d / f"IMG_{100 + i}.jpg", ink=i != 3, dpi=i != 4, seed=i)
    return d


def pump_s4(app_small, ms=50, until=None, timeout=20.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app_small.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def _open_batch_s4(app_small, folder_s4):
    _close_popups()
    app_small.go_home()
    app_small.open_paths([folder_s4])
    pump_s4(app_small, until=lambda: app_small.batch is not None and app_small.page == "process" and not app_small.batch.busy())
    pump_s4(app_small, 100)


def test_ui_folder_opens_batch_and_flags_attention(app_small, folder_s4):
    _open_batch_s4(app_small, folder_s4)
    b = app_small.batch
    assert len(b.items) == 6 and app_small.page == "process"
    assert [j.status for j in b.items].count("attention") == 1
    pp = app_small.process_page
    assert pp.strip.visible and pp.warn_bar.visible and pp.apply_btn.visible
    assert pp.bar.next.disabled                                         # «Далее» locked (39)
    assert "1 файл" in pp._next_tip()
    loaded = [j for j in b.items if j.photo is not None]
    assert len(loaded) <= B.LOADED_MAX                                  # memory: only recent photos kept
    app_small.show_next_attention()
    pump_s4(app_small, until=lambda: app_small.job.loaded)
    assert app_small.job.status == "attention" and pp.warn_bar.msg == app_small.t("batch.reason_not_found")   # remark 89


def test_ui_arrows_switch_photos_and_remove(app_small, folder_s4):
    _open_batch_s4(app_small, folder_s4)
    b = app_small.batch
    app_small.step_photo(1)
    pump_s4(app_small, until=lambda: app_small.job.loaded)
    assert b.index == 1 and app_small.job is b.items[1]
    victim = b.items[3]                                                 # the photo without a signature
    app_small.remove_photo(victim)
    pump_s4(app_small, 100)
    assert victim not in b.items and not b.attention()
    pump_s4(app_small, until=lambda: b.ready_for_export())
    pump_s4(app_small, 50)
    assert app_small.process_page.ok_bar.visible and not app_small.process_page.bar.next.disabled


def test_ui_apply_to_all_reprocesses_others(app_small, folder_s4):
    _open_batch_s4(app_small, folder_s4)
    b = app_small.batch
    app_small.edit(flatten=False)
    from ui.dialogs import content
    seen = []
    orig = content.ContentDialog.__init__

    def spy(self, *a, **kw):
        seen.append(self)
        orig(self, *a, **kw)

    content.ContentDialog.__init__ = spy
    try:
        app_small.apply_to_all()                     # 38: asks first
    finally:
        content.ContentDialog.__init__ = orig
    assert len(seen) == 1 and seen[0].esc_index == 1
    seen[0]._activate(0)                       # «Применить»
    pump_s4(app_small, 50)
    assert all(not j.state.params.flatten for j in b.items)
    pump_s4(app_small, until=lambda: not b.busy())
    assert all(j.done_version == j.version for j in b.items)


def test_ui_add_photos_and_skipped_large(app_small, folder_s4, tmp_path):
    _open_batch_s4(app_small, folder_s4)
    b = app_small.batch
    extra = _photo_s4(tmp_path / "IMG_900.jpg", seed=9)
    big = tmp_path / "big.jpg"
    with open(big, "wb") as f:
        f.truncate(51 * 1024 * 1024)
    cur = app_small.job
    app_small.add_photos([extra, big, folder_s4 / "IMG_100.jpg"])
    assert len(b.items) == 7 and app_small.job is cur                         # duplicate path skipped
    assert b.skipped_large == [big] and app_small.process_page.skip_bar.visible
    app_small.close_skipped_bar()
    assert not app_small.process_page.skip_bar.visible


def test_ui_remove_last_photo_returns_home(app_small, tmp_path):
    d = tmp_path / "two"
    d.mkdir()
    _photo_s4(d / "a.jpg")
    _photo_s4(d / "b.jpg", seed=3)
    _open_batch_s4(app_small, d)
    for j in list(app_small.batch.items):
        app_small.remove_photo(j)
        pump_s4(app_small, 50)
    assert app_small.page == "import" and app_small.batch is None


def test_ui_single_file_still_single(app_small, folder_s4):
    _close_popups()
    app_small.go_home()
    app_small.open_paths([folder_s4 / "IMG_100.jpg"])
    pump_s4(app_small, until=lambda: app_small.page == "process")
    pump_s4(app_small, 100)
    assert app_small.batch is None and not app_small.process_page.strip.visible and not app_small.process_page.apply_btn.visible
