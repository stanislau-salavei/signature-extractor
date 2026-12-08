"""Remark 161: «✓» of a text field stays in place but is inactive (grey, no hover / click, no Tab stop)
while the text equals the applied value; active as soon as a new value is typed."""
from __future__ import annotations

import pytest

from core import export as ex
from tests.ui_helpers import current_dialog, descendants, open_photo, pump, signature_sheet
from ui.widgets.controls import TextBox


def _close():
    while current_dialog() is not None:
        current_dialog().close()


def _apply_boxes(root):
    return [w for w in descendants(root) if isinstance(w, TextBox) and w.apply_btn is not None]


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
    pg.select_size_index(keys.index(ex.SIZE_CUSTOM))
    if not pg.size_open:
        pg.toggle_size()
    for code in ("SVG", "DXF"):
        pg.toggle_format(code, True)
    pg.set_svg_mode("stroke")
    if not pg.svg_open:
        pg.toggle_svg()
    if not pg.dxf_open:
        pg.toggle_dxf()
    pump(app, 80)
    yield app, pg
    pg.select_size_index(keys.index(ex.SIZE_15X5))
    pg.apply_margin("0,1")
    pump(app, 30)


def _type(box, text):
    box.entry.delete(0, "end")
    box.entry.insert(0, text)
    box._key_release()


def _other(box, a="2", b="3"):
    return a if box.get() != a else b


def test_r161_every_export_field_starts_with_an_inactive_check(screen3):
    app, pg = screen3
    boxes = _apply_boxes(pg)
    names = {getattr(b.on_apply, "__name__", "?") for b in boxes}
    assert {"apply_margin", "apply_dxf_line", "apply_svg_line"} <= names
    assert pg.c_size.w_box in boxes and pg.c_size.h_box in boxes
    for b in boxes:
        assert b.apply_btn.disabled and not b.dirty(), getattr(b.on_apply, "__name__", b)
        assert b.apply_btn._colors() == ("ctl_disabled", "ctl_stroke", None, "disabled")   # the disabled secondary button
        assert b.apply_btn.focus_parts() == []                                             # no Tab stop


def test_r161_typing_activates_apply_and_esc_deactivate(screen3):
    app, pg = screen3
    box = pg.c_size.margin
    w0, geom0 = box.natural_width(), (box.apply_btn.lx, box.apply_btn.ly, box.apply_btn.lw, box.apply_btn.lh)
    _type(box, "0,5")
    pump(app, 20)
    assert box.dirty() and not box.apply_btn.disabled
    assert box.apply_btn._colors()[0] == "ctl"
    assert box.natural_width() == w0                                 # no layout shift
    assert (box.apply_btn.lx, box.apply_btn.ly, box.apply_btn.lw, box.apply_btn.lh) == geom0
    _type(box, "0,1")                                                # typed back the applied value
    pump(app, 20)
    assert box.apply_btn.disabled
    _type(box, "0,7")
    pump(app, 20)
    box._esc()
    pump(app, 20)
    assert box.get() == "0,1" and box.apply_btn.disabled and pg.margin_mm == 0.1


def test_r161_apply_by_check_and_enter_then_inactive(screen3):
    app, pg = screen3
    box = pg.c_size.margin
    _type(box, "0,5")
    pump(app, 20)
    box.apply_btn.command()                                          # «✓»
    pump(app, 20)
    assert pg.margin_mm == 0.5 and box.apply_btn.disabled
    _type(box, "0,6")
    pump(app, 20)
    box.entry.focus_force()
    pump(app, 30)
    box.entry.event_generate("<Return>")
    pump(app, 30)
    assert pg.margin_mm == 0.6 and box.apply_btn.disabled
    _type(box, "99")                                                 # not accepted: back to the applied value
    pump(app, 20)
    box.apply()
    assert box.get() == "0,6" and box.apply_btn.disabled


def test_r161_inactive_check_does_nothing(screen3):
    app, pg = screen3
    box = pg.c_size.margin
    got = []
    real = box.on_apply
    box.on_apply = lambda t: got.append(t) or real(t)
    try:
        b = box.apply_btn
        b._on_enter()
        assert not b.hover or b._colors()[0] == "ctl_disabled"     # no hover look
        b._on_press()
        b.pressed = True
        b._on_release(None)
        b.focus_activate(None)
        assert got == [] and not b.pressed
    finally:
        box.on_apply = real
        b._on_leave()


def test_r161_arrow_step_applies_and_leaves_check_inactive(screen3):
    app, pg = screen3
    for box in (pg.c_size.margin, pg.c_dxf.line, pg.c_svg.line, pg.c_size.w_box):
        before = box.get()
        assert box.step(1)
        pump(app, 20)
        assert box.get() != before and not box.dirty() and box.apply_btn.disabled
        _type(box, _other(box, "5", "6"))                            # typed, then an arrow: applied, inactive again
        pump(app, 20)
        assert not box.apply_btn.disabled
        assert box.step(-1)
        pump(app, 20)
        assert box.apply_btn.disabled


def test_r161_settings_fields(app):
    _close()
    if not app.settings_open:
        app.open_settings()
    pump(app, 120)
    sp = app.settings_page
    boxes = _apply_boxes(sp)
    assert {sp.margin_box, sp.svg_line_box, sp.dxf_line_box, sp.name_box} <= set(boxes)
    for b in boxes:
        assert b.apply_btn.disabled
    box = sp.margin_box
    old = box.get()
    _type(box, _other(box, "0,4", "0,5"))
    pump(app, 20)
    assert not box.apply_btn.disabled
    box.apply()
    pump(app, 20)
    assert box.apply_btn.disabled
    _type(box, old)
    box.apply()
    nb = sp.name_box
    _type(nb, nb.get() + "x")
    pump(app, 20)
    assert not nb.apply_btn.disabled
    nb._esc()
    pump(app, 20)
    assert nb.apply_btn.disabled
    app.close_settings()
    pump(app, 60)


def test_r161_dialog_fields_have_no_check(app):
    from ui.dialogs.color_dialog import CustomColorDialog
    from ui.dialogs.sizes import SizeDialog
    _close()
    if not app.settings_open:
        app.open_settings()
    pump(app, 80)
    for make in (lambda: SizeDialog(app, {"id": "1", "name": "A", "w_mm": 20, "h_mm": 8}),
                 lambda: CustomColorDialog(app, None, lambda n, h: None)):
        make()
        pump(app, 60)
        boxes = [w for w in descendants(app.root) if isinstance(w, TextBox) and w.bg_token == "dialog"
                 and w.winfo_ismapped()]
        assert boxes and all(b.apply_btn is None for b in boxes)
        _close()
        pump(app, 30)
    app.close_settings()
    pump(app, 60)
