"""Remarks 155 / 156: ▲/▼ step arrows inside «Поле рамки» (step 0,1 mm) and the DXF / SVG line-thickness
fields (step 0,01 mm) on the export page and in «Параметры» — clicks, hold-to-repeat, ↑/↓, limits, rounding."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core import export as ex
from tests.ui_helpers import current_dialog, descendants, open_photo, pump, signature_sheet
from ui.theme import Scale
from ui.widgets.controls import Spin, TextBox
from ui.widgets.spins import line_spin, margin_spin


def _close():
    while current_dialog() is not None:
        current_dialog().close()


def _box(root, handler) -> TextBox:
    found = [w for w in descendants(root) if isinstance(w, TextBox) and w.on_apply == handler]
    assert len(found) == 1
    return found[0]


def _arrow_event(box, part):
    """A Tk event in the middle of ▲ / ▼ (device px)."""
    x = box.box_w - box.SPIN_R - box.SPIN_W / 2
    y = 9.5 if part == "up" else 22.5
    return SimpleNamespace(x=x * Scale.factor, y=y * Scale.factor, widget=box)


@pytest.fixture
def screen3(app, tmp_path):
    _close()
    if app.settings_open:
        app.close_settings()
    open_photo(app, [signature_sheet(tmp_path / "e.png")])
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=10)
    pg = app.export_page
    keys = [k for k, _ in pg.size_options()]
    pg.select_size_index(keys.index(ex.SIZE_15X5))
    if not pg.size_open:
        pg.toggle_size()
    assert pg.apply_margin("0,1")
    pump(app, 50)
    return app, pg


# ------------------------------------------------------------------ the Spin rule
def test_spin_rounding_has_no_float_drift():
    sp = Spin(0.1, lambda v: 0 <= v <= 20, ex.parse_number, str)
    assert sp.round(0.1 + 0.2) == 0.3 and sp.round(0.30000000000000004) == 0.3
    assert sp.round(-0.0) == 0.0 and str(sp.round(0.1 - 0.1)) == "0.0"
    lp = Spin(0.01, lambda v: True, ex.parse_number, str, digits=2)
    assert lp.round(0.18 + 0.01) == 0.19 and lp.round(0.29 + 0.01) == 0.3


def test_spin_helpers_use_the_field_limits(app):
    m = margin_spin(app, lambda v: 0 <= v <= ex.MAX_MARGIN_MM)
    assert m.step == ex.MARGIN_STEP_MM == 0.1 and m.digits == 1 and m.ok(0) and not m.ok(-0.1)
    ln = line_spin(app)
    assert ln.step == ex.LINE_STEP_MM == 0.01 and ln.digits == 2
    assert ln.ok(0.01) and ln.ok(5) and not ln.ok(0) and not ln.ok(5.01)
    assert ln.fmt(0.19) == "0,19" and m.fmt(0.3) == "0,3"


# ------------------------------------------------------------------ 155: export page «Поле рамки»
def test_r155_export_margin_field_is_20px_wider_with_arrows(screen3):
    app, pg = screen3
    box = _box(pg, pg.apply_margin)
    assert box.spin is not None and box.spin_extra() == 20
    assert box.box_w == box.fit_width() + 20 and box.natural_width() == box.box_w + 8 + 36    # «✓» moves with it
    assert box.get() == "0,1"


def test_r155_export_margin_click_up_down_applies_at_once(screen3):
    app, pg = screen3
    box = _box(pg, pg.apply_margin)
    g0 = pg.geometry_safe()
    box._click_field(_arrow_event(box, "up"))
    box._spin_stop()
    assert pg.margin_mm == 0.2 and box.get() == "0,2"
    assert app.settings.get("last_export")["margin_mm"] == 0.2      # remark 164: this run only
    assert app.settings.get("crop_margin_mm") == ex.DEFAULT_MARGIN_MM   # the Settings default is not changed
    g1 = pg.geometry_safe()
    assert g1.content_w_mm < g0.content_w_mm                    # the preview geometry follows
    assert box.step(-1) and box.step(-1) and pg.margin_mm == 0.0 and box.get() == "0"
    assert not box.spin_enabled("down") and not box.step(-1) and pg.margin_mm == 0.0     # ▼ inactive at 0
    box._click_field(_arrow_event(box, "down"))                   # a click on the inactive ▼ does nothing
    assert pg.margin_mm == 0.0 and box._spin_job is None
    box._spin_motion(_arrow_event(box, "down"))
    assert box.spin_hover is None                                 # no hover on an inactive arrow
    box._spin_motion(_arrow_event(box, "up"))
    assert box.spin_hover == "up"
    box._leave()
    assert box.spin_hover is None


def test_r155_export_margin_up_stops_at_the_size_limit(screen3):
    app, pg = screen3
    box = _box(pg, pg.apply_margin)
    assert pg.apply_margin("2,4")                                 # 15 × 5: the margin must stay under 2,5
    pump(app, 30)
    assert not box.spin_enabled("up") and not box.step(1) and pg.margin_mm == 2.4
    assert box.spin_enabled("down")
    keys = [k for k, _ in pg.size_options()]
    pg.select_size_index(keys.index(ex.SIZE_ORIGINAL))           # «Как в исходнике»: up to the field's 20
    assert pg.apply_margin("19,9")
    pump(app, 30)
    assert box.step(1) and pg.margin_mm == 20.0 and not box.spin_enabled("up")
    pg.select_size_index(keys.index(ex.SIZE_15X5))
    pg.apply_margin("0,1")


def test_r155_export_margin_keyboard_and_typed_text(screen3):
    app, pg = screen3
    box = _box(pg, pg.apply_margin)
    assert box.entry.bind("<Up>") and box.entry.bind("<Down>")
    assert box._spin_key(1) == "break" and pg.margin_mm == 0.2  # ↑ is not passed on to the screen
    assert box._spin_key(-1) == "break" and pg.margin_mm == 0.1
    box.entry.delete(0, "end")
    box.entry.insert(0, "1,3")                                    # typed, not applied yet
    assert box.step(1) and pg.margin_mm == 1.4 and box.get() == "1,4"
    box.entry.delete(0, "end")
    box.entry.insert(0, "9")                                      # typed but too big for 15 × 5
    assert box.step(-1) and pg.margin_mm == 1.3                    # → steps from the applied 1,4
    pg.apply_margin("0,1")


def test_r155_export_margin_hold_repeats(screen3):
    app, pg = screen3
    box = _box(pg, pg.apply_margin)
    assert box.SPIN_DELAY_MS == 400 and box.SPIN_REPEAT_MS == 80
    box._click_field(_arrow_event(box, "up"))
    assert pg.margin_mm == 0.2 and box._spin_job is not None
    pump(app, 250)
    assert pg.margin_mm == 0.2                                    # nothing more before 400 ms
    pump(app, 500)
    box._spin_stop()                                              # <ButtonRelease-1>
    n = round(pg.margin_mm * 10)
    assert n >= 4 and box._spin_job is None
    pump(app, 300)
    assert round(pg.margin_mm * 10) == n                          # stopped after the release
    pg.apply_margin("0,1")


def test_r155_typing_puts_the_clear_button_left_of_the_arrows(screen3):
    app, pg = screen3
    box = _box(pg, pg.apply_margin)
    box.entry.focus_force()
    box._focus_in()
    pump(app, 30)
    box._update_clear()
    assert box.clear_btn.visible and box.clear_btn.lx + box.clear_btn.lw <= box.box_w - box.SPIN_R - box.SPIN_W
    app.root.focus_set()
    box._focus_out()


# ------------------------------------------------------------------ 156: export page line thickness
def test_r156_export_dxf_and_svg_line_arrows(screen3):
    app, pg = screen3
    for code in ("SVG", "DXF"):
        pg.toggle_format(code, True)
    pg.set_svg_mode("stroke")                                     # «Заданная толщина»: the line field shows
    if not pg.svg_open:
        pg.toggle_svg()
    if not pg.dxf_open:
        pg.toggle_dxf()
    pump(app, 30)
    for apply, attr in ((pg.apply_dxf_line, "dxf_line_mm"), (pg.apply_svg_line, "svg_line_mm")):
        box = _box(pg, apply)
        assert box.spin is not None and box.spin.digits == 2 and box.box_w == box.fit_width() + 20
        card = box.master
        assert 17 + card.desc_room() + 12 <= box.lx + 0.5          # the grey line wraps before the wider field
        assert apply("0,18")
        assert box.step(1) and getattr(pg, attr) == 0.19 and app.settings.get("last_export")[attr] == 0.19
        assert apply("0,29") and box.step(1) and getattr(pg, attr) == 0.3        # no 0.30000000000000004
        assert box._spin_key(-1) == "break" and getattr(pg, attr) == 0.29
        assert apply("0,02") and box.step(-1) and getattr(pg, attr) == 0.01
        assert not box.spin_enabled("down") and not box.step(-1)              # ▼ inactive at 0,01
        assert apply("4,99") and box.step(1) and getattr(pg, attr) == 5.0
        assert not box.spin_enabled("up") and not box.step(1)                 # ▲ inactive at 5
        assert apply("0,18")
    pg.set_svg_mode("original")


# ------------------------------------------------------------------ Settings
@pytest.fixture
def sp(settings_app):
    return settings_app, settings_app.settings_page


def test_r155_settings_margin_arrows_save(sp):
    app, page = sp
    box = page.margin_box
    assert box.spin is not None and box.box_w == box.fit_width() + 20
    page._apply_margin("0,1")
    box._click_field(_arrow_event(box, "up"))
    box._spin_stop()
    assert app.settings.get("crop_margin_mm") == 0.2 and box.get() == "0,2"
    assert box.step(-1) and box.step(-1) and app.settings.get("crop_margin_mm") == 0.0
    assert not box.spin_enabled("down")
    page._apply_margin("19,9")
    assert box.step(1) and app.settings.get("crop_margin_mm") == 20.0 and not box.spin_enabled("up")
    page._apply_margin("0,1")


def test_r156_settings_line_arrows_save_and_reset_the_remembered_value(sp):
    app, page = sp
    for box, apply, key in ((page.dxf_line_box, page._apply_dxf_line, "dxf_line_mm"),
                            (page.svg_line_box, page._apply_svg_line, "svg_line_mm")):
        assert box.spin is not None and box.box_w == box.fit_width() + 20
        assert apply("0,18")
        app.settings.set("last_export", {key: 0.5})
        assert box.step(1) and app.settings.get(key) == 0.19 and box.get() == "0,19"
        assert key not in (app.settings.get("last_export") or {})     # as Enter: the default wins again
        assert apply("0,01") and not box.spin_enabled("down")
        assert apply("5") and not box.spin_enabled("up")
        assert apply("0,18")


# ------------------------------------------------------------------ 157: export page «Свой размер»
def test_r157_custom_size_arrows(screen3):
    app, pg = screen3
    keys = [k for k, _ in pg.size_options()]
    pg.select_size_index(keys.index(ex.SIZE_CUSTOM))
    pump(app, 30)
    cs = pg.c_size
    for box in (cs.w_box, cs.h_box):
        assert box.spin is not None and box.spin.step == 1 and not box.clearable
    assert pg.set_custom("w", "20") and pg.set_custom("h", "8")
    assert cs.w_box.step(1) and pg.custom_w == 21 and cs.w_box.get() == "21"
    assert cs.h_box._spin_key(-1) == "break" and pg.custom_h == 7
    assert pg.set_custom("w", "20,5") and cs.w_box.step(1) and pg.custom_w == 21.5      # keeps the decimal
    assert pg.set_custom("h", "1") and not cs.h_box.spin_enabled("down")              # 0 leaves no room
    assert pg.set_custom("w", "2000") and not cs.w_box.spin_enabled("up")             # at most 2000 mm
    assert cs.w_box.step(-1) and pg.custom_w == 1999
    # both fields with their «✓» stay inside the 424 px card
    right = cs.h_box.lx + cs.h_box.natural_width()
    assert right <= cs.lw - 17 + 0.5
    pg.set_custom("w", "20"), pg.set_custom("h", "8")
    pg.select_size_index(keys.index(ex.SIZE_15X5))


# ------------------------------------------------------------------ 158: the size dialog
def test_r158_size_dialog_arrows_change_only_the_field(settings_app):
    from ui.dialogs.sizes import SizeDialog
    app = settings_app
    _close()
    before = list(app.settings.get("custom_sizes") or [])
    dlg = SizeDialog(app, None)
    pump(app, 50)
    w, h = dlg.boxes["w"], dlg.boxes["h"]
    assert dlg.boxes["name"].spin is None and w.spin is not None and h.spin is not None
    assert w.box_w == w.min_w                       # the dialog keeps its column width; the arrows go inside
    assert w.get() == "" and w.spin_enabled("up") and not w.spin_enabled("down")      # empty: ▲ gives 1
    assert w.step(1) and w.get() == "1" and w.step(1) and w.get() == "2"
    h.entry.insert(0, "7")
    assert h._spin_key(1) == "break" and h.get() == "8"
    assert not dlg.closed and (app.settings.get("custom_sizes") or []) == before        # nothing saved yet
    w.set("2000")
    assert not w.spin_enabled("up") and w.step(-1) and w.get() == "1999"
    w.set("")
    dlg._activate(0)                                   # «Сохранить» with an empty width: refused as before
    assert not dlg.closed
    dlg.close()
    pump(app, 30)


# ------------------------------------------------------------------ 159: the custom colour dialog
def test_r159_rgb_arrows_update_the_colour_live(settings_app):
    from ui.dialogs.color_dialog import CustomColorDialog
    app = settings_app
    _close()
    dlg = CustomColorDialog(app, None, lambda n, hx: None)
    pump(app, 50)
    r, g, b = dlg.f_rgb
    rgb_w, xs, hex_w = dlg.rgb_layout()
    assert all(f.spin is not None and not f.clearable and f.box_w == rgb_w for f in dlg.f_rgb)   # same width
    assert xs[2] + rgb_w == 398 and dlg.f_hex.box_w == hex_w                             # layout unchanged
    r.set("10"), g.set("20"), b.set("30")
    dlg._live("rgb")
    assert r.step(1) and r.get() == "11" and dlg.rgb() == (11, 20, 30)
    assert dlg.f_hex.get().upper() == "#0B141E"                                         # HEX follows live
    assert g._spin_key(-1) == "break" and dlg.rgb() == (11, 19, 30)
    b.set("255")
    dlg._live("rgb")
    assert not b.spin_enabled("up") and b.spin_enabled("down")
    r.set("0")
    dlg._live("rgb")
    assert not r.spin_enabled("down") and not r.step(-1) and r.get() == "0"
    assert not dlg.closed
    dlg.close()
    pump(app, 30)
