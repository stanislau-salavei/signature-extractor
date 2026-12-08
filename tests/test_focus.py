"""Remark 134: keyboard focus — Tab order by areas, the focus ring, Enter / Space, ←/→ in groups."""
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from ui import focus as FM
from ui.theme import Theme
from ui.widgets.base import FocusRingHook
from tests.ui_helpers import current_dialog, fresh_app, pump

PAPER, BLUE = (236, 232, 222), (30, 50, 150)


def _sheet(path):
    im = Image.new("RGB", (1200, 800), PAPER)
    ImageDraw.Draw(im).line([(200 + 60 * k, 380 + (60 if k % 2 else -60)) for k in range(12)], fill=BLUE, width=9)
    im.save(path, dpi=(300, 300))
    return path


def _name(st):
    w, p = st
    lab = getattr(w, "label", None) or getattr(w, "icon_name", None) or ""
    return type(w).__name__ + (f":{lab}" if isinstance(lab, str) and lab else "") + (f"[{p}]" if p is not None else "")


SCREEN2 = ["Stepper[0]", "Stepper[2]", "IconButton:more", "ToolButton:Рамка области", "ToolButton:Ластик",
           "ToolButton:Сбросить к авто", "ToolButton:rotate_left", "ToolButton:rotate_right", "ToolButton:zoom_out",
           "ToolButton:zoom_in", "ToolButton:По размеру", "Preview[bg]", "Preview[handle]", "Toggle", "Toggle",
           "Segmented", "FineTuneCard", "Link:Сбросить", "Button:Назад", "Button:Далее: экспорт"]


@pytest.fixture()
def app(tmp_path):
    with fresh_app(tmp_path, size="1280x768") as a:
        a.photo = _sheet(tmp_path / "sheet.png")
        yield a


def _process(app):
    app.open_paths([app.photo])
    assert pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.result is not None,
                timeout=20)
    pump(app, 200)


def _key(app, seq, widget=None):
    w = widget or app.root.focus_get() or app.header
    w.event_generate(seq)
    pump(app, 40)


def _tab(app, n=1, back=False):
    if app.root.focus_get() is None:
        app.header.focus_force()
        pump(app, 60)
    for _ in range(n):
        _key(app, "<Shift-Tab>" if back else "<Tab>")
    return app.kbd_focus.current


def test_screen2_order_20_stops_by_areas(app):
    _process(app)
    assert [_name(s) for s in app.kbd_focus.stops()] == SCREEN2
    tb = app.process_page.toolbar
    assert tb.undo.disabled and tb.redo.disabled                     # disabled → skipped
    assert app.header.stepper.active == 1                            # the active step is not a stop


def test_no_ring_when_a_screen_opens_first_tab_on_the_first_stop(app):
    _process(app)
    assert app.kbd_focus.current is None and not app.kbd_focus.visible and FocusRingHook.widget is None
    st = _tab(app)
    assert _name(st) == "Stepper[0]" and app.kbd_focus.visible
    assert _name(_tab(app, 6)) == "ToolButton:rotate_left"
    w = app.kbd_focus.current[0]
    assert w.find_withtag(FM.RING_TAG) and FocusRingHook.widget is w
    assert len(app.kbd_focus._strips) == 4                         # the ring lies 4 px outside the button
    assert _name(_tab(app, back=True)) == "ToolButton:Сбросить к авто"


def test_tab_wraps_around_both_ways(app):
    _process(app)
    assert _name(_tab(app, back=True)) == "Button:Далее: экспорт"    # Shift+Tab from nothing → the last stop
    assert _name(_tab(app)) == "Stepper[0]"
    assert _name(_tab(app, 20)) == "Stepper[0]"


def test_click_hides_the_ring_and_tab_goes_on_from_the_clicked_control(app):
    _process(app)
    _tab(app, 3)
    assert app.kbd_focus.visible and app.kbd_focus._strips
    eraser = app.process_page.toolbar.eraser
    eraser.event_generate("<ButtonPress-1>", x=5, y=5)
    pump(app, 40)
    assert not app.kbd_focus.visible and FocusRingHook.widget is None and not app.kbd_focus._strips
    eraser.event_generate("<ButtonRelease-1>", x=5, y=5)
    pump(app, 40)
    app.process_page.set_tool(None)
    assert _name(_tab(app)) == "ToolButton:Сбросить к авто"


def test_ring_follows_the_widget_redraw_and_theme(app):
    _process(app)
    _tab(app, 20)
    nxt = app.process_page.bar.next
    assert app.kbd_focus.current[0] is nxt
    nxt.redraw()
    assert nxt.find_withtag(FM.RING_TAG)
    app.process_page.layout(app.process_page.lw, app.process_page.lh)
    pump(app, 40)
    assert nxt.find_withtag(FM.RING_TAG) and app.kbd_focus._strips


def test_enter_presses_the_focused_button_and_the_new_screen_has_no_ring(app):
    _process(app)
    _tab(app, 20)
    _key(app, "<Return>")
    assert pump(app, until=lambda: app.page == "export", timeout=10)
    assert app.kbd_focus.current is None and not app.kbd_focus.visible and not app.kbd_focus._strips


def test_space_flips_a_toggle(app):
    _process(app)
    _tab(app, 14)
    tog = app.kbd_focus.current[0]
    assert _name(app.kbd_focus.current) == "Toggle" and tog.value is True
    _key(app, "<space>")
    assert tog.value is False
    assert pump(app, until=lambda: app.job.state.params.flatten is False if hasattr(app.job, "state") else True,
                timeout=10)


def test_arrows_inside_groups(app):
    _process(app)
    page = app.process_page
    _tab(app, 12)
    assert _name(app.kbd_focus.current) == "Preview[bg]" and page.preview.bg_mode == 0
    _key(app, "<Right>")
    _key(app, "<Right>")
    _key(app, "<Right>")
    assert page.preview.bg_mode == 2                                    # stops at the last segment
    _key(app, "<Left>")
    assert page.preview.bg_mode == 1
    _tab(app)
    split = page.preview.split
    _key(app, "<Right>")
    assert page.preview.split == pytest.approx(split + 0.05)
    _tab(app, 3)
    assert _name(app.kbd_focus.current) == "Segmented" and page.c_ink.seg.index == 0
    _key(app, "<Right>")
    assert page.c_ink.seg.index == 1
    assert pump(app, until=lambda: page.c_ink.manual, timeout=10)


def test_arrows_without_the_ring_do_nothing_to_groups(app):
    _process(app)
    _tab(app, 12)
    app.kbd_focus.hide_ring()
    _key(app, "<Right>")
    assert app.process_page.preview.bg_mode == 0


def test_fine_tuning_header_opens_and_closes(app):
    _process(app)
    card = app.process_page.c_fine
    _tab(app, 17)
    assert app.kbd_focus.current[0] is card and not card.open
    _key(app, "<Return>")
    assert card.open
    x, y, w, h, r = card.focus_rect(None)
    assert (h, r) == (64.0, 8.0)
    assert _name(_tab(app)) == "Link:Сбросить"
    sliders = [_name(_tab(app)) for _ in range(3)]
    assert sliders == ["Slider"] * 3
    sl = app.kbd_focus.current[0]
    v = sl.value
    _key(app, "<Right>")
    assert sl.value == v + 1


def test_export_cards_and_combo(app):
    _process(app)
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=10)
    names = [_name(s) for s in app.kbd_focus.stops()]
    assert names[:5] == ["Stepper[0]", "Stepper[1]", "IconButton:more", "SizeCard", "ComboBox"]
    assert "IconButton:chev_down16" not in names and names[-2:] == ["Button:Назад", names[-1]]
    _tab(app, 4)
    card = app.kbd_focus.current[0]
    was = app.export_page.size_open
    _key(app, "<space>")
    assert app.export_page.size_open != was
    _tab(app)
    combo = app.kbd_focus.current[0]
    i = combo.index
    nxt = next(k for k in range(i + 1, len(combo.items)) if combo.items[k] is not None)   # None = separator
    _key(app, "<Down>")
    assert combo.index == nxt
    _key(app, "<Up>")
    assert combo.index == i
    assert card is app.export_page.c_size


def test_text_field_is_a_stop_without_a_ring(app):
    app.open_settings()
    pump(app, 200)
    app.settings_page.focus_force()
    pump(app, 40)
    for _ in range(12):          # remark 167: the expandable cards before it are stops too
        _key(app, "<Tab>")
        if type(app.kbd_focus.current[0]).__name__ == "TextBox":
            break
    w, _ = app.kbd_focus.current
    assert type(w).__name__ == "TextBox"
    assert app.root.focus_get() is w.entry and w.entry.selection_present()
    assert FocusRingHook.widget is None and not app.kbd_focus._strips
    assert app.kbd_focus.activate(SimpleNamespace(widget=w.entry)) is None   # Space / Enter stay with the field
    _key(app, "<Tab>", w.entry)
    # remark 161: the inactive «✓» (nothing typed) is no Tab stop; «×» is skipped anyway
    assert app.kbd_focus.current[0] is not w.apply_btn
    app.kbd_focus.focus((w, None))
    pump(app, 40)
    old = w.get()
    new = "2" if old != "2" else "3"
    w.entry.delete(0, "end")
    w.entry.insert(0, new)
    pump(app, 40)
    assert w.dirty() and not w.apply_btn.disabled
    _key(app, "<Tab>", w.entry)
    assert app.kbd_focus.current[0] is w.apply_btn                   # a typed value: «✓» is the next stop
    w.apply_btn.focus_activate(None)                                 # Enter / Space on «✓»
    pump(app, 40)
    assert w.apply_btn.disabled and app.kbd_focus.current[0] is w    # applied: the focus goes back to the field
    w.entry.delete(0, "end")
    w.entry.insert(0, old)
    w.apply()                                                        # the setting as before


def test_tab_in_a_dialog_moves_over_its_buttons_and_the_page_focus_comes_back(app):
    """Remark 168 (was: Tab in a dialog left the page focus alone): the dialog's buttons are the stops;
    the page focus and ring are put aside and come back when the dialog closes."""
    _process(app)
    _tab(app, 3)
    st = app.kbd_focus.current
    app.on_step_click(0)                                             # «Начать заново?»
    pump(app, 100)
    dlg = current_dialog()
    assert dlg is not None
    assert app.kbd_focus.current is None and not app.kbd_focus._strips       # no page ring under the dialog
    dlg.cv.focus_force()
    pump(app, 40)
    _key(app, "<Tab>", dlg.cv)
    w = app.kbd_focus.current[0]
    assert w in dlg.widgets and type(w).__name__ == "Button"
    _key(app, "<Escape>", w)
    assert pump(app, until=lambda: current_dialog() is None, timeout=5)
    assert app.kbd_focus.current is st and app.kbd_focus.visible and FocusRingHook.widget is st[0]


def test_dialog_enter_without_a_focused_button_is_the_default_button(app):
    _process(app)
    app.on_step_click(0)
    pump(app, 100)
    dlg = current_dialog()
    dlg.cv.focus_force()
    pump(app, 40)
    _key(app, "<Return>", dlg.cv)                                    # the dialog's own Enter …
    assert pump(app, until=lambda: current_dialog() is None, timeout=5)


def test_ring_image_colours():
    for mode, outer, inner in (("light", (0x1A, 0x1A, 0x1A), (255, 255, 255)), ("dark", (255, 255, 255), (0, 0, 0))):
        old = Theme.mode
        Theme.mode = mode
        try:
            im = FM.ring_image(40, 32, 4)
        finally:
            Theme.mode = old
        assert im.size == (48, 40)
        row = [im.getpixel((x, 20)) for x in range(5)]
        assert row[0][:3] == outer and row[1][:3] == outer and row[0][3] == 255
        assert row[2][:3] == inner and row[2][3] == 255
        assert row[3][3] == 0 and row[4][3] == 0                     # the 1 px gap and the control area
        assert im.getpixel((24, 20))[3] == 0


def test_reading_order_rows():
    a, b, c, d = object(), object(), object(), object()
    items = [((a, None), 300, 100), ((b, None), 10, 104), ((c, None), 50, 200), ((d, None), 5, 130)]
    assert [s[0] for s in FM.reading_order(items)] == [b, a, d, c]
