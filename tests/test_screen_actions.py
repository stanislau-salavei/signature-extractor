"""Remark 147: what the mouse does on screen 2 (crop frame, eraser, zoom, pan, the before/after split), the
actions of screen 3 and adding / removing photos and «Применить ко всем» in a batch — through the same
handlers the real events call."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core import export as ex
from tests.ui_helpers import current_dialog, open_photo, pump, signature_sheet
from ui.theme import Scale


def _ev(x, y):
    """A Tk event at logical (x, y) inside the preview."""
    return SimpleNamespace(x=x * Scale.factor, y=y * Scale.factor, widget=None)


def _close():
    while current_dialog() is not None:
        current_dialog().close()


@pytest.fixture
def screen2(app, tmp_path):
    _close()
    open_photo(app, [signature_sheet(tmp_path / "s.png")])
    pv = app.process_page.preview
    pv.fit()
    pump(app, 60)
    return app, pv


def _reprocessed(app, version):
    return pump(app, until=lambda: app.job.done_version >= version and app.job.result is not None, timeout=20)


# ------------------------------------------------------------------ screen 2: crop frame
def test_frame_edge_drag_moves_only_that_edge(screen2):
    app, pv = screen2
    app.process_page.set_tool("frame")
    x0, y0, x1, y1 = pv.frame_view()
    before = tuple(app.job.result.frame)
    ym = (y0 + y1) / 2
    pv._press(_ev(x0, ym))
    assert pv.drag[0] == "frame" and pv.drag[1] == "l"
    pv._drag(_ev(x0 + 30, ym))
    assert pv.pending_frame is not None and pv.pending_frame[0] > before[0]      # the live frame follows
    pv._release(_ev(x0 + 30, ym))
    assert pv.drag is None
    fr = app.job.state.frame
    s = pv.scale()
    assert abs(fr[0] - (before[0] + 30 / s)) <= 1.5                              # left edge moved by 30 view px
    assert abs((fr[0] + fr[2]) - (before[0] + before[2])) <= 1                   # right edge stayed
    assert (fr[1], fr[3]) == (before[1], before[3])
    assert _reprocessed(app, app.job.version) and tuple(app.job.result.frame) == tuple(fr)
    app.undo()
    assert app.job.state.frame != fr


def test_frame_move_stays_inside_the_photo(screen2):
    app, pv = screen2
    app.process_page.set_tool("frame")
    x0, y0, x1, y1 = pv.frame_view()
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    pv._press(_ev(cx, cy))
    assert pv.drag[1] == "move"
    pv._drag(_ev(cx - 5000, cy - 5000))                                        # far beyond the photo
    pv._release(_ev(cx - 5000, cy - 5000))
    fx, fy, fw, fh = app.job.state.frame
    assert (fx, fy) == (0, 0)                                                     # stopped at the top-left corner
    iw, ih = app.job.photo.size
    assert fx + fw <= iw and fy + fh <= ih


def test_frame_is_read_only_without_the_tool(screen2):
    app, pv = screen2
    app.process_page.set_tool(None)
    x0, y0, x1, y1 = pv.frame_view()
    pv._press(_ev(x0, (y0 + y1) / 2))
    assert pv.drag is None
    pv._release(_ev(x0 + 30, (y0 + y1) / 2))
    assert app.job.state.frame is None


def test_frame_tiny_drag_without_change_is_not_an_edit(screen2):
    app, pv = screen2
    app.process_page.set_tool("frame")
    x0, y0, x1, y1 = pv.frame_view()
    v = app.job.version
    pv._press(_ev(x0, (y0 + y1) / 2))
    pv._release(_ev(x0, (y0 + y1) / 2))
    assert app.job.version == v and app.job.state.frame is None


# ------------------------------------------------------------------ screen 2: eraser
def test_eraser_stroke_is_one_undoable_edit(screen2):
    app, pv = screen2
    app.process_page.set_tool("eraser")
    x0, y0, x1, y1 = pv.frame_view()
    ink = int(app.job.result.mask.sum())
    pts = [(x0 + (x1 - x0) * k / 10, (y0 + y1) / 2) for k in range(11)]
    pv._press(_ev(*pts[0]))
    assert pv.drag == ("erase",)
    for p in pts[1:]:
        pv._drag(_ev(*p))
    pv._release(_ev(*pts[-1]))
    assert len(app.job.state.eraser) == 1 and len(app.job.state.eraser[0].points) == len(pts)
    assert app.job.state.eraser[0].radius == pytest.approx(14 / pv.scale())
    assert _reprocessed(app, app.job.version)
    assert int(app.job.result.mask.sum()) < ink                                  # ink under the stroke is gone
    app.undo()
    assert app.job.state.eraser == ()


# ------------------------------------------------------------------ screen 2: zoom and pan
def test_wheel_zoom_keeps_the_point_under_the_mouse(screen2):
    app, pv = screen2
    pv._wheel(_ev(pv.lw / 2, pv.lh / 2), 1)
    assert pv.zoom == pytest.approx(1.25)
    pv.set_zoom(3.0)                                  # zoomed in, so the view is not held centred on the photo
    anchor = (pv.lw * 0.4, pv.lh * 0.45)
    before = pv.to_work(*anchor)
    pv._wheel(_ev(*anchor), 1)
    assert pv.zoom == pytest.approx(3.75)
    assert pv.to_work(*anchor) == pytest.approx(before, abs=0.6)
    for _ in range(30):
        pv._wheel(_ev(*anchor), 1)
    assert pv.zoom == pytest.approx(8.0)                                          # 800 %, the last step
    for _ in range(40):
        pv._wheel(_ev(*anchor), -1)
    assert pv.zoom == pytest.approx(0.25)                                         # 25 %, the first step
    pv.fit()
    assert pv.zoom == 1.0 and pv.center is None


def test_pan_by_drag_when_zoomed_and_clamped_to_the_photo(screen2):
    app, pv = screen2
    app.process_page.set_tool(None)
    pv.set_zoom(3.0)
    mx, my = pv.lw * 0.25, pv.lh * 0.75                                           # away from the split line
    assert pv._hit(mx, my) == ("pan",)
    c0 = pv.view_center()
    pv._press(_ev(mx, my))
    pv._drag(_ev(mx + 60, my + 30))
    c1 = pv.view_center()
    s = pv.scale()
    assert c1[0] == pytest.approx(c0[0] - 60 / s, abs=0.6) and c1[1] == pytest.approx(c0[1] - 30 / s, abs=0.6)
    pv._drag(_ev(mx + 100000, my + 100000))                                       # far: stops at the photo edge
    iw, ih = app.job.photo.size
    w, h = pv.inner()
    assert pv.view_center()[0] == pytest.approx(w / 2 / s, abs=0.6)
    assert pv.view_center()[1] == pytest.approx(h / 2 / s, abs=0.6) or ih <= h / s
    pv._release(_ev(0, 0))
    assert pv.drag is None and app.job.state.frame is None                         # panning is not an edit
    pv.fit()
    assert pv._hit(mx, my) is None                                                # at «По размеру» there is no pan


def test_middle_button_pans_with_any_tool(screen2):
    app, pv = screen2
    app.process_page.set_tool("eraser")
    pv.set_zoom(2.0)
    c0 = pv.view_center()
    pv._pan_start(_ev(100, 100))
    pv._pan_move(_ev(140, 100))
    assert pv.view_center()[0] < c0[0]
    pv._release(_ev(140, 100))
    assert app.job.state.eraser == ()
    pv.fit()


def test_split_line_drag(screen2):
    app, pv = screen2
    sx = 1 + (pv.lw - 2) * pv.split
    pv._press(_ev(sx, pv.lh / 2))
    assert pv.drag == ("split",)
    pv._drag(_ev(pv.lw * 0.2, pv.lh / 2))
    assert pv.split == pytest.approx((pv.lw * 0.2 - 1) / (pv.lw - 2))
    pv._drag(_ev(-500, pv.lh / 2))
    assert pv.split == 0.0
    pv._release(_ev(0, 0))
    pv.split = 0.5


# ------------------------------------------------------------------ screen 3
@pytest.fixture
def screen3(app, tmp_path):
    _close()
    open_photo(app, [signature_sheet(tmp_path / "e.png")])
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=10)
    return app, app.export_page


def test_size_choices_and_custom_size(screen3):
    app, pg = screen3
    keys = [k for k, _ in pg.size_options()]
    pg.select_size_index(keys.index(ex.SIZE_ORIGINAL))
    assert pg.size_key == ex.SIZE_ORIGINAL and pg.strip.show_dots
    pg.select_size_index(keys.index(None))                                       # the separator: nothing
    assert pg.size_key == ex.SIZE_ORIGINAL
    pg.select_size_index(keys.index(ex.SIZE_CUSTOM))
    assert pg.size_key == ex.SIZE_CUSTOM and not pg.strip.show_dots
    assert pg.set_custom("w", "40") and pg.custom_w == 40
    assert pg.set_custom("h", "12,5") and pg.custom_h == 12.5                    # Russian decimal comma
    assert not pg.set_custom("w", "abc") and pg.custom_w == 40
    assert not pg.set_custom("h", "0") and pg.custom_h == 12.5
    assert pg.size_choice() is not None


def test_save_and_delete_a_size_template(screen3):
    app, pg = screen3
    pg.select_size_index([k for k, _ in pg.size_options()].index(ex.SIZE_CUSTOM))
    pg.set_custom("w", "33")
    pg.set_custom("h", "11")
    pg.save_template()
    dlg = current_dialog()
    assert dlg is not None and dlg.textbox.get() == pg.wxh(33, 11)
    dlg.textbox.set("Штамп")
    dlg._activate(0)
    pump(app, 30)
    tpl = pg.selected_template()
    assert tpl is not None and tpl["name"] == "Штамп" and (tpl["w_mm"], tpl["h_mm"]) == (33, 11)
    assert any(s["name"] == "Штамп" for s in app.settings.get("custom_sizes"))
    pg.delete_template()
    dlg = current_dialog()
    assert dlg is not None
    dlg._activate(0)                                                              # red «Удалить»
    pump(app, 30)
    assert pg.size_key == ex.SIZE_15X5 and not any(s["name"] == "Штамп" for s in app.settings.get("custom_sizes"))


def test_own_colour_is_added_and_selected(screen3, monkeypatch):
    app, pg = screen3
    import ui.pages.export_page as EP
    got = {}
    monkeypatch.setattr(EP, "CustomColorDialog", lambda app_, mask, done: got.setdefault("done", done))
    pg.add_color()
    got["done"]("Фирменный", "#123456")
    assert pg.color_key.startswith(ex.CUSTOM_COLOR_PREFIX)
    assert tuple(pg.current_rgb()) == (0x12, 0x34, 0x56)
    assert any(c["hex"] == "#123456" for c in app.settings.get("custom_colors"))
    pg.select_color(ex.DEFAULT_COLOR_KEY)
    assert pg.color_key == ex.DEFAULT_COLOR_KEY


def test_cards_open_and_close(screen3):
    app, pg = screen3
    for toggle, attr in ((pg.toggle_color, "color_open"), (pg.toggle_png, "png_open"), (pg.toggle_size, "size_open"),
                         (pg.toggle_svg, "svg_open"), (pg.toggle_dxf, "dxf_open")):
        v = getattr(pg, attr)
        toggle()
        assert getattr(pg, attr) is (not v)
        toggle()
        assert getattr(pg, attr) is v


def test_formats_tabs_dpi_margin_and_lines(screen3):
    app, pg = screen3
    for code in ("PNG", "SVG", "DXF"):
        pg.toggle_format(code, True)
    pg.select_tab_index(1)
    assert pg.tab == pg.selected_formats()[1]
    pg.toggle_format(pg.tab, False)                                               # the shown tab goes away
    assert pg.tab in pg.selected_formats()
    pg.toggle_format("PNG", True)
    pg.select_dpi(ex.DPI_CHOICES.index(600))
    assert pg.png_dpi == 600
    assert pg.apply_margin("1,5") and pg.margin_mm == 1.5 and app.settings.get("last_export")["margin_mm"] == 1.5
    assert not pg.apply_margin("25") and pg.margin_mm == 1.5
    assert pg.apply_svg_line("0,3") and pg.svg_line_mm == 0.3
    assert app.settings.get("last_export")["svg_line_mm"] == 0.3
    assert not pg.apply_svg_line("99")
    assert pg.apply_dxf_line("0.25") and pg.dxf_line_mm == 0.25
    assert not pg.apply_dxf_line("-1")
    pg.set_svg_mode("stroke")
    assert pg.svg_mode == "stroke" and app.settings.get("last_export")["svg_mode"] == "stroke"
    pg.set_svg_mode("original")


# ------------------------------------------------------------------ batch: add, remove, apply to all
@pytest.fixture
def batch3(app, tmp_path):
    _close()
    paths = [signature_sheet(tmp_path / f"b{i}.png", 20 * i) for i in range(3)]
    open_photo(app, paths)
    assert app.batch is not None and len(app.batch) == 3
    yield app, tmp_path
    pump(app, until=lambda: not app.worker.busy(), timeout=30)     # no photo is still processed at the end
    _close()


def test_remove_asks_and_cancel_keeps_the_photo(batch3):
    app, _ = batch3
    job = app.job
    app.ask_remove_photo()
    dlg = current_dialog()
    assert [b[0] for b in dlg.buttons_spec] == ["Убрать", "Отмена"]
    dlg._activate(1)
    pump(app, 20)
    assert len(app.batch) == 3 and app.job is job
    app.ask_remove_photo()
    current_dialog()._activate(0)
    assert pump(app, until=lambda: len(app.batch) == 2 and app.job is not job, timeout=10)
    assert job not in app.batch.items and job.photo is None                       # unloaded; the file stays


def test_add_photos_joins_the_batch_and_reports_other_files(batch3):
    app, tmp = batch3
    more = signature_sheet(tmp / "b9.png", 50)
    note = tmp / "notes.txt"
    note.write_text("not a photo", encoding="utf-8")
    app.add_photos([more, note])
    assert len(app.batch) == 4 and app.batch.items[-1].name == "b9.png"
    dlg = current_dialog()
    assert dlg is not None and dlg.title                                         # «Некоторые файлы пропущены»
    _close()
    new = app.batch.items[-1]
    assert pump(app, until=lambda: new.done_version >= new.version >= 0, timeout=20)   # processed in the background


def test_apply_to_all_cancel_changes_nothing_and_ok_copies_the_settings(batch3):
    app, _ = batch3
    app.edit(denoise=app.job.state.params.denoise + 13)
    pump(app, 30)
    src = app.job.state.params
    others = [j for j in app.batch.items if j is not app.job]
    assert all(j.state.params != src for j in others)
    app.apply_to_all()
    current_dialog()._activate(1)                                                 # «Отмена»
    pump(app, 20)
    assert all(j.state.params != src for j in others)
    app.apply_to_all()
    current_dialog()._activate(0)                                                 # «Применить»
    pump(app, 20)
    assert all(j.state.params == src for j in others)
    assert pump(app, until=lambda: all(j.done_version >= j.version for j in others), timeout=30)


def test_batch_actions_are_ignored_while_saving(batch3):
    app, tmp = batch3
    app.saving = True
    try:
        app.ask_remove_photo()
        app.apply_to_all()
        assert current_dialog() is None and len(app.batch) == 3
    finally:
        app.saving = False
