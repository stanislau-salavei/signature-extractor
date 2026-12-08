"""ui/widgets/* and ui/gfx.py: buttons, text fields, scroll bars, popups, the image cache."""
import time

import pytest
from PIL import Image
from PIL import ImageDraw



# ================================================================== 79: scrollbar
def _wait(app, cond, timeout=3.0):
    pump(app, until=cond, timeout=timeout)
    return cond()


def test_r79_scrollbar_widens_smoothly_and_narrows_after_a_second(app):
    from ui.widgets import scroll as SC
    close_all()
    app.open_settings()
    pump(app, 60)
    sp = app.settings_page
    sp.area.scroll_to(0)
    bar = sp.area.bar
    assert sp.area.content_h > sp.area.view_h
    assert bar.t == 0 and not bar.arrows_shown()
    x, y, w, h = bar.thumb_rect()
    assert w == SC.REST_W and abs(bar.lw - (x + w) - SC.REST_GAP) < 1e-6        # 2 px line, 4 px from the edge
    bar._on_enter(None)
    pump(app, 40)
    assert 0 < bar.t < 1                                                        # smooth, not a jump
    assert _wait(app, lambda: bar.t == 1)
    x, y, w, h = bar.thumb_rect()
    assert w == SC.WIDE_W and bar.arrows_shown()
    t0 = time.time()
    bar._on_leave(None)
    pump(app, 600)
    assert bar.t == 1                                                           # still wide after 0.6 s
    assert _wait(app, lambda: bar.t == 0, 3)
    assert 0.9 < time.time() - t0 < 2.5


def test_r79_scrollbar_arrows_track_and_thumb(app):
    from ui.widgets import scroll as SC
    sp = app.settings_page
    if not app.settings_open:
        app.open_settings()
        pump(app, 60)
    a, bar = sp.area, sp.area.bar
    a.scroll_to(200)
    bar._on_enter(None)
    _wait(app, lambda: bar.t == 1)

    class E:
        def __init__(self, y, x=6):
            from ui.theme import Scale
            self.x, self.y = x * Scale.factor, y * Scale.factor
    s0 = a.scroll
    bar._on_press(E(SC.ARROW_TOP + 2))                  # up arrow: one step
    assert abs(a.scroll - (s0 - SC.STEP_PX)) < 1e-6
    bar._on_release(E(SC.ARROW_TOP + 2))
    s0 = a.scroll
    bar._on_press(E(bar.lh - SC.ARROW_TOP - 2))         # down arrow
    assert abs(a.scroll - (s0 + SC.STEP_PX)) < 1e-6
    pump(app, SC.REPEAT_FIRST_MS + 3 * SC.REPEAT_MS + 60)
    assert a.scroll > s0 + SC.STEP_PX                   # held: repeats
    bar._on_release(E(bar.lh - SC.ARROW_TOP - 2))
    s1 = a.scroll
    pump(app, 200)
    assert a.scroll == s1                               # released: stops
    a.scroll_to(0)
    x, ty, w, th = bar.thumb_rect()
    bar._on_press(E(ty + th + 30))                      # track below the thumb: a page
    assert a.scroll > 100
    bar._on_release(E(ty + th + 30))
    a.scroll_to(0)
    x, ty, w, th = bar.thumb_rect()
    bar._on_press(E(ty + 5))
    bar._drag(E(ty + 5 + 40))
    assert a.scroll > 40                                # the page moves more than the thumb
    bar._on_release(E(ty + 45))
    app.close_settings()


def test_r79_long_list_bar_widens_and_does_not_pick_an_item(app):
    from ui.widgets.overlay import ListPopup
    from ui.widgets import scroll as SC
    close_all()
    app.go_home()
    pump(app, 30)
    picked = []
    lp = ListPopup(app, [f"Пункт {i}" for i in range(30)], 0, (300, 200, 200, 32), picked.append)
    pump(app, 30)
    assert lp.content_h > lp.ph and lp.sb.t == 0
    zx = lp.pw - 1 - SC.ZONE_W / 2
    lp.motion(zx, 100)
    assert _wait(app, lambda: lp.sb.t == 1) and lp.hover_i == -1
    s0 = lp.scroll
    lp.press(zx, lp.ph - SC.ARROW_TOP - 2)               # down arrow
    lp.release(zx, lp.ph - SC.ARROW_TOP - 2)
    assert lp.scroll > s0 and not lp.closed and picked == []
    lp.motion(40, 100)                                   # back over the items
    assert lp.hover_i >= 0
    pump(app, 400)
    assert lp.sb.t == 1
    assert _wait(app, lambda: lp.sb.t == 0, 3)
    lp.close()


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


def _wait_r11(app, cond, timeout=3.0):
    pump(app, until=cond, timeout=timeout)
    return cond()


def _one(path):
    im = _photo()
    _signature(ImageDraw.Draw(im))
    im.save(path, dpi=(300, 300))


@pytest.fixture(scope="module")
def many(tmp_path_factory):
    d = tmp_path_factory.mktemp("r11many")
    for i in range(18):
        _one(d / f"photo_{i + 1:02d}.png")
    return d


def _open(app, paths):
    close_all()
    app.go_home()
    app.open_paths(paths)
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed
         and (app.batch is None or not app.batch.busy()), timeout=30)
    pump(app, 150)


# ================================================================== 86: the strip scrollbar
def test_r86_strip_bar_widens_and_narrows(app, many):
    from ui.widgets import scroll as SC
    _open(app, [many])
    s = app.process_page.strip
    bar = s.bar
    assert s.content_w() > s.view_w()
    assert bar.lh == SC.ZONE_W and bar.t == 0 and not bar.arrows_shown()
    x, y, w, h = bar.thumb_rect()
    assert h == SC.REST_W                                                   # 2 px line at rest
    rest_y = s.bar.ly + y
    from ui.widgets.batch import FILM_TOP, TILE
    assert 3.5 <= rest_y - (FILM_TOP + TILE) <= 6                           # ≈ 4 px under the tiles
    bar._on_enter(None)
    seen = []
    _wait_r11(app, lambda: (seen.append(bar.t), bar.t == 1)[1])
    assert bar.t == 1 and any(0 < v < 1 for v in seen)                      # smooth
    assert bar.thumb_rect()[3] == SC.WIDE_W and bar.arrows_shown()
    tx, ty, tw, th = bar.thumb_rect()
    assert abs((ty + th / 2) - SC.ZONE_W / 2) < 1e-6                         # 6 px thumb centred in the track
    bar._on_leave(None)
    pump(app, 600)
    assert bar.t == 1                                                       # still wide after 0.6 s
    assert _wait_r11(app, lambda: bar.t == 0, timeout=2.5)


def test_r86_strip_bar_arrows_track_and_drag(app, many):
    from ui.widgets.batch import PITCH
    if app.batch is None or len(app.batch.items) != 18:
        _open(app, [many])
    s = app.process_page.strip
    bar = s.bar
    s.scroll_to(0)
    bar._on_enter(None)
    _wait_r11(app, lambda: bar.t == 1)

    class E:
        def __init__(self, x, y=6):
            self.x, self.y = x, y

    bar._on_press(E(bar.lw - 6))                                            # right arrow: one tile
    assert s.scroll == pytest.approx(PITCH)
    pump(app, 700)
    assert s.scroll > PITCH                                                 # repeats while held
    bar._on_release(E(bar.lw - 6))
    v = s.scroll
    pump(app, 200)
    assert s.scroll == v
    bar._on_press(E(8))                                                     # left arrow
    bar._on_release(E(8))
    assert s.scroll == pytest.approx(v - PITCH)
    s.scroll_to(0)
    tx, ty, tw, th = bar.thumb_rect()
    bar._on_press(E(tx + tw + 40))                                          # track: one page
    bar._on_release(E(tx + tw + 40))
    assert s.scroll > PITCH
    s.scroll_to(0)
    tx, ty, tw, th = bar.thumb_rect()
    bar._on_press(E(tx + 5))
    bar._move(E(tx + 5 + 60))
    assert s.scroll > 0
    bar._on_release(E(tx + 65))
    assert hasattr(s, "film") and s.film.visible                            # the round «‹» / «›» buttons stay
    s.scroll_to(0)
    assert set(s.film._arrow_rects()) == {"next"}                            # «›» only at the start
    s.scroll_to(s.max_scroll())
    assert set(s.film._arrow_rects()) == {"prev"}                            # «‹» only at the end
    s.scroll_to(s.max_scroll() / 2)
    assert set(s.film._arrow_rects()) == {"prev", "next"}
    bar._on_leave(None)


PAPER = (239, 236, 227)


BLUE = (30, 45, 140)


def _photo(size=(1000, 640)):
    return Image.new("RGB", size, PAPER)


def _signature(d, ox=0, oy=0, color=BLUE, width=8):
    pts = [(150 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


def pump_r5(settings_app, ms=50):
    import time
    end = time.time() + ms / 1000
    while time.time() < end:
        settings_app.root.update()
        time.sleep(0.01)


def _textbox(settings_app, text="", placeholder=""):
    from ui.widgets.controls import TextBox
    tb = TextBox(settings_app.root, settings_app, text, width=0, fit="12,34", bg="bg", placeholder=placeholder)
    tb.geom(300, 300, tb.natural_width(), 32)
    tb.lift()
    pump_r5(settings_app, 80)
    return tb


def _focus(settings_app, tb):
    tb.entry.focus_force()
    pump_r5(settings_app, 80)
    assert tb.focus_get() is tb.entry


# ---------------------------------------------------------------- 33: TextBox
def test_clear_press_keeps_focus_and_x_visible(settings_app):
    tb = _textbox(settings_app, "0,18")
    try:
        _focus(settings_app, tb)
        assert tb.clear_btn.winfo_ismapped()
        tb.clear_btn.event_generate("<ButtonPress-1>", x=12, y=12)
        pump_r5(settings_app, 50)
        assert tb.focus_get() is tb.entry                  # CTk «focus the clicked widget» stopped
        assert tb.clear_btn.winfo_ismapped() and tb.clear_btn.pressed
        tb.clear_btn.event_generate("<ButtonRelease-1>", x=12, y=12)
        pump_r5(settings_app, 50)
        assert tb.get() == "" and tb.focus_get() is tb.entry
    finally:
        tb.destroy()


def test_clear_press_leave_release_does_nothing(settings_app):
    tb = _textbox(settings_app, "0,18")
    try:
        _focus(settings_app, tb)
        tb.clear_btn.event_generate("<ButtonPress-1>", x=12, y=12)
        pump_r5(settings_app, 30)
        tb.clear_btn.event_generate("<Leave>")
        pump_r5(settings_app, 30)
        tb.clear_btn.event_generate("<ButtonRelease-1>", x=60, y=12)   # released outside
        pump_r5(settings_app, 50)
        assert tb.get() == "0,18"                          # not cleared
        assert tb.focus_get() is tb.entry and tb.clear_btn.winfo_ismapped()   # «×» still there
        # and a normal click afterwards works
        tb.clear_btn.event_generate("<Enter>")
        tb.clear_btn.event_generate("<ButtonPress-1>", x=12, y=12)
        tb.clear_btn.event_generate("<ButtonRelease-1>", x=12, y=12)
        pump_r5(settings_app, 50)
        assert tb.get() == ""
    finally:
        tb.destroy()


def test_x_not_hidden_while_pressed_even_if_focus_leaves(settings_app):
    tb = _textbox(settings_app, "0,18")
    try:
        _focus(settings_app, tb)
        tb.clear_btn.pressed = True
        tb._focus_out()
        assert tb.focused
        tb._update_clear()
        pump_r5(settings_app, 30)
        assert tb.clear_btn.winfo_ismapped()
        tb.clear_btn.pressed = False
    finally:
        tb.destroy()


def test_apply_press_keeps_focus(settings_app):
    tb = _textbox(settings_app, "0,18")
    got = []
    tb.on_apply = lambda t: got.append(t) or True
    try:
        _focus(settings_app, tb)
        tb.entry.delete(0, "end")
        tb.entry.insert(0, "0,25")                     # remark 161: «✓» is active only with a new value
        pump_r5(settings_app, 30)
        assert not tb.apply_btn.disabled
        tb.apply_btn.event_generate("<ButtonPress-1>", x=10, y=10)
        pump_r5(settings_app, 30)
        assert tb.focus_get() is tb.entry
        tb.apply_btn.event_generate("<ButtonRelease-1>", x=10, y=10)
        pump_r5(settings_app, 30)
        assert got == ["0,25"] and tb.focus_get() is tb.entry and tb.apply_btn.disabled
    finally:
        tb.destroy()


def test_click_on_padding_focuses_entry(settings_app):
    tb = _textbox(settings_app, "5")
    try:
        settings_app.root.focus_force()
        pump_r5(settings_app, 50)
        tb.event_generate("<Button-1>", x=4, y=4)
        pump_r5(settings_app, 80)
        assert tb.focus_get() is tb.entry
    finally:
        tb.destroy()


def test_click_on_empty_placeholder_field_focuses_entry(settings_app):
    tb = _textbox(settings_app, "", placeholder="Например, Фиолетовый")
    try:
        settings_app.root.focus_force()
        pump_r5(settings_app, 50)
        assert not tb.entry.winfo_ismapped()               # placeholder shown, entry parked
        tb.event_generate("<Button-1>", x=60, y=16)
        pump_r5(settings_app, 120)
        assert tb.focus_get() is tb.entry and tb.focused and tb.entry.winfo_ismapped()
    finally:
        tb.destroy()


def test_set_redraws_placeholder(settings_app):
    tb = _textbox(settings_app, "", placeholder="Например")
    try:
        settings_app.root.focus_force()
        pump_r5(settings_app, 50)
        assert not tb.entry.winfo_ismapped()
        tb.set("abc")
        pump_r5(settings_app, 50)
        assert tb.entry.winfo_ismapped()
        tb.set("")
        pump_r5(settings_app, 50)
        assert not tb.entry.winfo_ismapped()
    finally:
        tb.destroy()


def test_number_fields_fit_value_with_x(settings_app):
    from ui.theme import F, text_width
    from ui.widgets.controls import TextBox
    sp, ep = settings_app.settings_page, settings_app.export_page
    boxes = {"settings.margin": sp.margin_box, "settings.svg_line": sp.svg_line_box, "export.w": ep.c_size.w_box,
             "export.h": ep.c_size.h_box, "export.margin": ep.c_size.margin, "dxf.line": ep.c_dxf.line,
             "svg.line": ep.c_svg.line}
    for name, b in boxes.items():
        assert b.fit == "12,34", name
        spin = b.spin_extra()
        assert spin == 20, name                          # remarks 155–157: ▲/▼ inside, the field is 20 px wider
        if b.clearable:
            assert b.box_w >= 11 + text_width("12,34", 14) + TextBox.CLEAR_AREA + spin, name
            assert 96 <= b.box_w <= 106, (name, b.box_w)      # ~80 px + 20
        else:                                            # remark 157: «Свой размер» has no «×» (fits the card)
            assert name in ("export.w", "export.h")
            assert b.box_w >= 11 + text_width("12,34", 14) + 4 + spin, name
            assert 70 <= b.box_w <= 80, (name, b.box_w)
    # real entry room with «×» visible
    tb = _textbox(settings_app, "12,34")
    try:
        _focus(settings_app, tb)
        assert tb.clear_btn.winfo_ismapped()
        assert tb.entry.winfo_width() >= F(14).measure("12,34") + 1
        assert tb.entry.xview() == (0.0, 1.0)
    finally:
        tb.destroy()
    assert TextBox.CLEAR_AREA == 30


# ---------------------------------------------------------------- 35: dropdown widths
def _check_popup(settings_app, combo, name):
    from ui.theme import text_width
    from ui.widgets.overlay import ListPopup, Popup
    combo.show_list()
    pump_r5(settings_app, 60)
    p = Popup.current
    try:
        assert isinstance(p, ListPopup), name
        W = settings_app.width()
        sw = {i: c for i in range(len(combo.items)) if combo.swatch_fn and (c := combo.swatch_fn(i))}
        need = ListPopup.needed_width(combo.items, sw, p.content_h > p.ph)
        assert p.pw >= combo.lw + 8 - 0.01, name
        assert p.pw <= W - 8 + 0.01, name
        assert p.pw >= min(need, W - 8) - 0.01, (name, p.pw, need)
        assert p.px >= 4 - 0.01 and p.px + p.pw <= W - 4 + 0.01, name
        for i, lab in enumerate(combo.items):
            if lab and p.pw >= need:
                assert text_width(lab, 14) <= p.text_room(i) + 0.01, (name, lab)
    finally:
        Popup.close_current()
        pump_r5(settings_app, 30)


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_all_dropdowns_fit(settings_app, lang):
    settings_app.set_language_pref(lang)
    settings_app.settings.set("custom_colors", [{"id": "1", "name": "Очень длинное название своего цвета для проверки ширины",
                                        "hex": "#123456"}])
    settings_app.settings.set("custom_sizes", [{"id": "7", "name": "Очень длинное название шаблона для штампа", "w_mm": 30,
                                       "h_mm": 10}])
    sp = settings_app.settings_page
    sp.sync()
    pump_r5(settings_app, 50)
    for name in ("lang_combo", "svg_combo", "exists_combo", "dpi_combo"):   # remark 47: colour card is an expander
        combo = getattr(sp, name)
        nat = combo.natural_width()
        longest = max(combo.item_width(t, bool(combo.swatch_fn and combo.swatch_fn(i)))
                      for i, t in enumerate(combo.items) if t)
        if combo.max_width:
            assert nat == min(max(longest, combo.fixed_width or 0), combo.max_width), name
        else:
            assert nat >= longest, name        # width doesn't jump with the selection
        for idx in range(len(combo.items)):    # same width whatever is selected
            combo.index = idx
            assert combo.natural_width() == nat, name
        sp.area.scroll_to(max(0, combo.master.ly - 200))
        sp.layout_content()
        pump_r5(settings_app, 50)
        _check_popup(settings_app, combo, f"{lang}:{name}")
    # screen 3 size combo
    ep = settings_app.export_page
    ep.sync_combo()
    ep.c_size.layout(0, 0, 424)
    from ui.pages import export_page as EP
    assert ep.c_size.combo.natural_width() == EP.SIZE_COMBO_W
    settings_app.settings.set("custom_colors", [])
    settings_app.set_language_pref("ru")


def test_list_popup_capped_and_elided(settings_app):
    from ui.widgets.overlay import ListPopup, Popup
    labels = ["Короткий", "Очень " * 60 + "длинный"]
    p = ListPopup(settings_app, labels, 0, (100, 100, 120, 32), lambda i: None)
    try:
        W = settings_app.width()
        assert p.pw <= W - 8 + 0.01
        assert p.text_room(1) < ListPopup.needed_width(labels) - 34
    finally:
        Popup.close_current()


def test_menu_popup_capped_and_elided(settings_app):
    from ui.theme import elide, text_width
    from ui.widgets.overlay import MenuItem, MenuPopup, Popup
    long = "Удалить " * 50
    p = MenuPopup(settings_app, [MenuItem(long, None, "trash"), MenuItem("Удалить", None, "trash")], 900, 100)
    try:
        assert p.pw <= settings_app.width() - 16 + 0.01 and p.px >= 8 - 0.01
        room = p.pw - (5 + 9 + 16 + 12) - 19 - 4 - 1
        assert text_width(elide(long, room, 14), 14) <= room
    finally:
        Popup.close_current()


def test_elide_helper(settings_app):
    from ui.theme import elide, text_width
    assert elide("abc", 1000, 14) == "abc"
    e = elide("Очень длинное название", 80, 14)
    assert e.endswith("…") and text_width(e, 14) <= 80


def test_danger_button_tokens(app_small):
    from ui.theme import TOKENS
    from ui.widgets.controls import Button
    assert TOKENS["danger"] == ("#B22222", "#B22222")
    assert TOKENS["on_danger"][0].upper() in ("#FFFFFF", "WHITE")
    b = Button(app_small.root, "Сбросить", kind="danger")
    try:
        assert b._colors() == ("danger", "danger_stroke_top", "danger_stroke_bottom", "on_danger")
        b.hover = True
        assert b._colors()[0] == "danger_hover"
    finally:
        b.destroy()


def test_r97_photo_cache_limited_by_bytes(monkeypatch):
    from tests.ui_helpers import has_display
    if not has_display():
        pytest.skip("no X display")
    import tkinter as tk
    from PIL import Image
    from ui import gfx
    root = tk.Tk()
    try:
        gfx.clear_cache()
        monkeypatch.setattr(gfx, "PHOTO_CACHE_BYTES", 100 * 100 * 4 * 3)
        for i in range(10):
            gfx.photo(("t", i), lambda: Image.new("RGBA", (100, 100)))
        assert gfx.cache_bytes() <= gfx.PHOTO_CACHE_BYTES and len(gfx._photo_cache) == 3
        assert ("t", 9, gfx.Scale.factor) in gfx._photo_cache and ("t", 0, gfx.Scale.factor) not in gfx._photo_cache
        gfx.photo(("t", 7), lambda: 1 / 0)                    # hit: no factory call, becomes most recent
        gfx.photo(("t", 10), lambda: Image.new("RGBA", (100, 100)))
        assert ("t", 7, gfx.Scale.factor) in gfx._photo_cache and ("t", 8, gfx.Scale.factor) not in gfx._photo_cache
    finally:
        gfx.clear_cache()
        root.destroy()


def test_b11_static_popup_images_cached(app):
    from PIL import Image
    from tests.ui_helpers import current_dialog
    from ui import gfx
    from ui.dialogs.content import ContentDialog
    from ui.widgets.overlay import Popup
    made = []

    def factory():
        made.append(1)
        return Image.new("RGBA", (6, 6), (1, 2, 3, 255))
    dlg = ContentDialog(app, "t", "b", [("OK", "primary", None)])
    try:
        assert isinstance(dlg, Popup)
        dlg.put_cached(0, 0, ("b11_test",), factory)
        dlg.put_cached(5, 5, ("b11_test",), factory)
        assert made == [1]                                            # one PhotoImage for every redraw
        assert gfx.photo(("b11_test",), factory) is gfx.photo(("b11_test",), factory)
    finally:
        while current_dialog() is not None:
            current_dialog().close()
