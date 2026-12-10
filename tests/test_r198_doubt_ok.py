"""Remark 198: the yellow «Требует внимания» card — «Всё в порядке» (only for a photo with doubts) dismisses the
warning for that photo; «Показать» is now «Следующий файл» (8 px right of «Всё в порядке»); a changed photo is
evaluated again; one photo gets «Всё в порядке» too.  Synthetic images only."""
import pytest
from PIL import Image

from core.batch import Job
from tests.test_process_page import PAPER_r11, _one, _open_r11, _select, _two, close_all
from tests.ui_helpers import fresh_app, pump
from ui.widgets.batch import InfoBar


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    with fresh_app(tmp_path_factory.mktemp("r198"), size="1280x800") as a:
        yield a


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    """photo 1–2 fine, photo 3 and 4 two signatures (doubt), photo 5 blank (not found)."""
    d = tmp_path_factory.mktemp("r198mixed")
    for i in (1, 2):
        _one(d / f"photo_{i}.png")
    _two(d / "photo_3.png")
    _two(d / "photo_4.png")
    Image.new("RGB", (1200, 800), PAPER_r11).save(d / "photo_5.png", dpi=(300, 300))
    return d


class _R:
    stroke_count, doubts, size_mm, empty = 5, ("few",), (15.0, 5.0), True


def test_r198_job_dismiss_until_the_photo_changes():
    j = Job(None, name="a.png")
    assert j.status == "pending" and not j.dismiss_doubts()
    j.done_version, j.stroke_count, j.doubts = 0, 5, ("few",)
    assert j.status == "doubt" and j.needs_attention
    assert j.dismiss_doubts() and j.status == "ready" and not j.needs_attention and j.doubts_dismissed
    assert not j.dismiss_doubts()                                  # nothing left to dismiss
    j.version += 1                                                 # an edit: evaluated again
    assert j.status == "doubt"
    assert not j.dismiss_doubts()                                  # busy (not processed yet): no
    j.done_version = j.version
    assert j.status == "doubt" and j.dismiss_doubts() and j.status == "ready"
    nf = Job(None, name="b.png")
    nf.done_version, nf.stroke_count = 0, 0
    assert nf.status == "attention" and not nf.dismiss_doubts() and nf.status == "attention"


def test_r198_batch_card_buttons_order_and_texts(app, mixed):
    _open_r11(app, [mixed])
    pp, b = app.process_page, app.batch
    wb = pp.warn_bar
    _select(app, "photo_3.png")
    assert app.job.status == "doubt"
    assert wb.visible and wb.title == app.tn("batch.attention_bar", 3)
    assert wb.dismiss.visible and wb.dismiss.label == "Всё в порядке"
    assert wb.action.visible and wb.action.label == "Следующий файл"
    assert abs(wb.dismiss.lx + wb.dismiss.lw + InfoBar.BUTTON_GAP - wb.action.lx) < 0.01      # 8 px apart
    assert abs(wb.action.lx + wb.action.lw - (wb.lw - 1 - 8)) < 0.01                           # right edge as before
    assert (wb.dismiss.font_px, wb.dismiss.weight, wb.dismiss.kind) == (wb.action.font_px, wb.action.weight,
                                                                          wb.action.kind)
    _select(app, "photo_5.png")                                    # not found: no «Всё в порядке»
    assert app.job.status == "attention" and not wb.dismiss.visible and wb.action.visible
    _select(app, "photo_1.png")                                    # a fine photo: title only, no dismiss
    assert not wb.dismiss.visible and wb.action.visible
    assert b.next_attention() is not None


def test_r198_dismiss_counter_skip_mark_green_bar_and_recheck(app, mixed):
    _open_r11(app, [mixed])
    pp, b = app.process_page, app.batch
    wb = pp.warn_bar
    names = [j.path.name for j in b.items]
    _select(app, "photo_3.png")
    wb.dismiss.command()
    pump(app, 100)
    j3 = b.items[names.index("photo_3.png")]
    assert j3.status == "ready" and app.job is j3                 # stays on the photo
    assert wb.title == app.tn("batch.attention_bar", 2) and not wb.dismiss.visible and wb.lines() == []
    _select(app, "photo_1.png")
    order = []
    for _ in range(4):                                            # «Следующий файл» skips photo 3
        wb.action.command()
        pump(app, until=lambda: app.job.processed, timeout=15)
        pump(app, 50)
        order.append(app.job.path.name)
    assert "photo_3.png" not in order and set(order) == {"photo_4.png", "photo_5.png"}
    assert pp.strip.badge_kind(j3) == "ok"                        # the thumbnail is marked ready
    # the not-found photo blocks the green bar; remove it, then dismiss photo 4
    _select(app, "photo_5.png")
    app.remove_photo(app.job)
    pump(app, until=lambda: not b.busy(), timeout=15)
    pump(app, 100)
    _select(app, "photo_4.png")
    assert wb.visible and wb.dismiss.visible
    wb.dismiss.command()
    pump(app, 150)
    assert b.bar_state() == "ok" and pp.ok_bar.visible and not pp.warn_bar.visible
    assert pp.ok_bar.title == app.t("batch.all_ready")
    # a change of photo 4's settings: its doubts count again once it is processed
    j4 = app.job
    pp.set_param(flatten=not j4.state.params.flatten)
    pump(app, until=lambda: not j4.busy, timeout=20)
    pump(app, 150)
    assert j4.doubts and j4.status == "doubt" and b.bar_state() == "warn" and wb.dismiss.visible


def test_r198_single_photo_card_has_only_looks_good(app, tmp_path):
    p = tmp_path / "two.png"
    _two(p)
    _open_r11(app, [p])
    pp = app.process_page
    wb = pp.warn_bar
    assert app.batch is None and app.job.status == "doubt"
    assert wb.visible and wb.dismiss.visible and not wb.action.visible
    assert abs(wb.dismiss.lx + wb.dismiss.lw - (wb.lw - 1 - 8)) < 0.01
    wb.dismiss.command()
    pump(app, 100)
    assert app.job.status == "ready" and not wb.visible
    assert not pp.bar.next.disabled


def test_r198_keyboard_order_and_focus_after_dismiss(app, mixed):
    _open_r11(app, [mixed])
    pp = app.process_page
    wb = pp.warn_bar
    _select(app, "photo_3.png")
    km = app.kbd_focus
    stops = [s[0] for s in km.stops()]
    assert stops.index(wb.dismiss) + 1 == stops.index(wb.action)  # Tab: «Всё в порядке», then «Следующий файл»
    km.focus((wb.dismiss, wb.dismiss.focus_parts()[0]))
    km.activate()                                                 # Enter / Space on the focused button
    pump(app, 100)
    assert app.job.status == "ready"
    assert km.current is not None and km.current[0] is wb.action  # focus moves on to «Следующий файл»


@pytest.mark.parametrize("lang,size", [("ru", "1024x680"), ("en", "1024x680"), ("ru", "1280x800")])
def test_r198_fits_at_min_width_with_the_longest_reason(tmp_path_factory, mixed, lang, size):
    with fresh_app(tmp_path_factory.mktemp("r198fit"), lang=lang, size=size) as a:
        _open_r11(a, [mixed])
        _select(a, "photo_3.png")                                  # «several»: the longest reason
        wb = a.process_page.warn_bar
        reason = a.t("batch.doubt.several")
        assert wb.lines() == [reason]
        assert not wb.elided()                                    # never cut: wrapped if it must
        shown = wb.display_lines()
        assert " ".join(shown) == reason and len(shown) <= 2
        room = wb._room()
        from ui.theme import text_width
        assert all(text_width(ln, 12.5) <= room for ln in shown)
        assert wb.dismiss.lx > 49 + max(text_width(ln, 12.5) for ln in shown)       # buttons right of the text
        assert abs(wb.height() - (54.8 + InfoBar.LINE * (len(shown) - 1))) < 0.01
        close_all()
