"""Remark 174: a PNG above 150 MP is not made (it ran out of memory): the preview badge says so at once, and
«Сохранить» offers the highest resolution that fits or, if none does, a smaller size.  The preview PNG is
always made at screen size, whatever the export size; when that is the file itself nothing changes."""
import numpy as np
import pytest

from core import export as ex
from core.export_preview import ExportPreviewModel
from tests.ui_helpers import current_dialog, open_photo, pump, signature_sheet


def _src(w=400, h=120):
    mask = np.zeros((h, w), bool)
    mask[30:90, 40:360] = True
    return ex.ExportSource(mask, 300.0, True, None, "s")


def _geom(src, size, margin=0.5):
    return ex.compute_geometry(*src.size_px, src.dpi, size, margin)


def test_r174_limits_and_lower_dpi():
    src = _src()
    big = ex.SizeChoice("custom", 500, 200)
    g = _geom(src, big)
    assert ex.png_size_px(g, 1200) == (ex.mm_to_px(g.file_w_mm, 1200), ex.mm_to_px(g.file_h_mm, 1200))
    assert not ex.png_fits(g, 1200) and ex.png_fits(g, 600)
    assert ex.lower_png_dpi([(src, g)], big, 1200) == 600
    huge = ex.SizeChoice("custom", 2000, 700)
    gh = _geom(src, huge)
    assert not ex.png_fits(gh, 300) and ex.lower_png_dpi([(src, gh)], huge, 1200) is None
    assert ex.lower_png_dpi([(src, g), (src, gh)], huge, 1200) is None          # a batch: every file must fit
    with pytest.raises(ex.PngTooLarge) as ei:
        ex.render_png(src, g, (0, 0, 0), 1200)
    assert ei.value.args == ex.png_size_px(g, 1200)
    assert ex.MAX_PNG_PIXELS == 150_000_000 and ex.megapixels(*ex.png_size_px(g, 1200)) == 223


def test_r174_preview_is_screen_sized_and_unchanged_when_small():
    src = _src()
    small = ex.SizeChoice("15x5", 15, 5)
    g = _geom(src, small)
    m = ExportPreviewModel()
    key, img, kb, data, geom = m.png_job(src, g, (20, 40, 160), 1200)()
    assert ex.preview_png_dpi(g, 1200) == 1200
    full = ex.render_png(src, g, (20, 40, 160), 1200)
    assert img.tobytes() == full.tobytes() and data == ex.png_bytes(full, 1200) and kb == ex.estimate_kb(len(data))
    big = ex.SizeChoice("custom", 500, 200)
    gb = _geom(src, big)
    key, img, kb, data, geom = m.png_job(src, gb, (20, 40, 160), 1200)()
    assert max(img.size) <= ex.PREVIEW_MAX_SIDE and kb is None and data is None


def test_r174_file_size_made_separately_and_reused_on_save(monkeypatch):
    monkeypatch.setattr(ex, "PREVIEW_MAX_SIDE", 200)
    src = _src()
    g = _geom(src, ex.SizeChoice("15x5", 15, 5))
    m = ExportPreviewModel()
    m.set_png(m.png_job(src, g, (1, 2, 3), 1200)())
    key = m.png_key(src, g, (1, 2, 3), 1200)
    assert m.png_ready(key) and not m.png_size_known and m.png_file_needed(key)
    assert m.png_bytes_for(src, g, (1, 2, 3), 1200) is None
    assert m.set_png_file(m.png_file_job(src, g, (1, 2, 3), 1200)())
    data = ex.png_bytes(ex.render_png(src, g, (1, 2, 3), 1200), 1200)
    assert m.png_size_known and m.png_kb == ex.estimate_kb(len(data)) and m.png_bytes_for(src, g, (1, 2, 3), 1200) == data
    assert not m.set_png_file((("other",), 1, b""))                               # a stale result is dropped


def _export(app, path, w, h):
    open_photo(app, [path])
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=10)
    pg = app.export_page
    keys = [k for k, _ in pg.size_options()]
    pg.select_size_index(keys.index(ex.SIZE_CUSTOM))
    assert pg.set_custom("w", str(w)) and pg.set_custom("h", str(h))
    pg.select_dpi(ex.DPI_CHOICES.index(1200))
    pump(app, 30)
    return pg


def _body(dlg):
    return "".join(t for line in dlg.lines for t, _ in line)


def test_r174_badge_and_save_offer_a_lower_dpi(app, tmp_path, monkeypatch):
    from ui.pages.export import save_flow
    pg = _export(app, signature_sheet(tmp_path / "a.png"), 500, 200)
    geom = pg.geometry_safe()
    assert pump(app, until=lambda: pg.png_ready(geom), timeout=20)
    w, h = ex.png_size_px(geom, 1200)
    assert pg.tag_text(geom) == f"{w} × {h} px · слишком большой PNG, больше 150 Мп"
    assert max(pg.model.png_image.size) <= ex.PREVIEW_MAX_SIDE
    asked = []
    monkeypatch.setattr(save_flow.filedialog, "asksaveasfilename", lambda **k: asked.append(k) or "")
    pg.on_save_click()
    pump(app, 10)
    dlg = current_dialog()
    assert dlg.title == "PNG получится слишком большим" and asked == []
    assert _body(dlg) == (f"При 1200 DPI файл будет {w} × {h} px ({ex.megapixels(w, h)} Мп), а программа создаёт "
                          "PNG не больше 150 Мп. Сохранить PNG с разрешением 600 DPI?")
    assert [(b[0], b[1]) for b in dlg.buttons_spec] == [("Сохранить в 600 DPI", "primary"), ("Отмена", "secondary")]
    dlg._activate(0)
    pump(app, 10)
    assert pg.png_dpi == 600 and len(asked) == 1 and current_dialog() is None     # went on to «Сохранить как»
    pg.select_dpi(ex.DPI_CHOICES.index(1200))
    pg.on_save_click()
    pump(app, 10)
    current_dialog()._activate(1)                                                  # «Отмена»: nothing changes
    pump(app, 10)
    assert pg.png_dpi == 1200 and len(asked) == 1 and current_dialog() is None


def test_r174_no_resolution_fits_asks_for_a_smaller_size(app, tmp_path, monkeypatch):
    from ui.pages.export import save_flow
    pg = _export(app, signature_sheet(tmp_path / "b.png"), 2000, 700)
    asked = []
    monkeypatch.setattr(save_flow.filedialog, "asksaveasfilename", lambda **k: asked.append(k) or "")
    pg.on_save_click()
    pump(app, 10)
    dlg = current_dialog()
    w, h = ex.png_size_px(pg.geometry_safe(), 300)
    assert dlg.title == "PNG получится слишком большим" and asked == []
    assert _body(dlg) == (f"Даже при 300 DPI файл будет {w} × {h} px ({ex.megapixels(w, h)} Мп), а программа "
                          "создаёт PNG не больше 150 Мп. Выберите размер подписи поменьше.")
    assert [b[0] for b in dlg.buttons_spec] == ["ОК"]
    dlg._activate(0)
    pump(app, 5)
    pg.formats["PNG"] = False                                                      # SVG / DXF only: no limit
    pg.formats["DXF"] = True
    pg.on_save_click()
    pump(app, 5)
    assert current_dialog() is None and len(asked) == 1
