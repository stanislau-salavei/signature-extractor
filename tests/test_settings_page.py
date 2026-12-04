"""«Параметры» (ui/pages/settings_page.py): cards, menus, own sizes and colours."""
import csv
import time
from pathlib import Path

import pytest
from PIL import Image

from core import export as ex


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


# ================================================================== 78 / 77 (UI)
def test_r78_settings_page_without_ai_switches(app):
    close_all()
    app.open_settings()
    pump(app, 60)
    sp = app.settings_page
    assert not hasattr(sp, "c_ai") and not hasattr(sp, "c_gpu")
    assert [k for k, _ in sp.groups][:2] == ["settings.appearance", "shell.step.export"]
    texts = all_texts(app.settings_page)
    assert "Внешний вид" in texts and "Экспорт" in texts
    assert all(_ai_free(s) for s in texts), [s for s in texts if not _ai_free(s)]
    assert "Обработка" not in texts                               # the section had only the two switches
    app.close_settings()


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


# ================================================================== 87: template follows the language
def test_r87_template_follows_language_until_edited(app):
    close_all()
    app.go_home()
    app.settings.set("name_template", None)
    app.open_settings()
    pump(app, 60)
    sp = app.settings_page
    assert app.settings.name_template(app.t("settings.name_template.value")) == "подпись_{имя}"
    app.set_language_pref("en")
    pump(app, 60)
    sp = app.settings_page
    assert app.settings.name_template(app.t("settings.name_template.value")) == "signature_{name}"
    assert sp.name_box.get() == "signature_{name}"
    assert sp._apply_name("signature_{name}") and app.settings.get("name_template") is None   # default = not edited
    assert sp._apply_name("скан_{имя}")                                     # edited by hand
    app.set_language_pref("ru")
    pump(app, 60)
    sp = app.settings_page
    assert app.settings.get("name_template") == "скан_{имя}"
    assert app.settings.name_template(app.t("settings.name_template.value")) == "скан_{имя}"
    assert sp.name_box.get() == "скан_{имя}"
    app.set_language_pref("en")
    pump(app, 60)
    assert app.settings.name_template(app.t("settings.name_template.value")) == "скан_{имя}"   # stays as edited
    assert app.settings_page._apply_name("signature_{name}")               # typing the default again
    app.set_language_pref("ru")
    pump(app, 60)
    assert app.settings.name_template(app.t("settings.name_template.value")) == "подпись_{имя}"  # follows again
    app.settings.set("name_template", None)
    app.close_settings() if hasattr(app, "close_settings") else None
    pump(app, 30)


ROOT = Path(__file__).resolve().parents[1]


CSV = ROOT / "i18n" / "strings_ru_en.csv"


def rows():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ------------------------------------------------------------------ 29: SVG mode in Settings
def test_settings_svg_mode_row():
    r = rows()
    assert r["settings.svg_mode"][2:4] == ["Толщина SVG", "SVG thickness"]
    keys = list(r)
    assert keys.index("settings.svg_mode") == keys.index("settings.formats.desc") + 1


def test_settings_svg_mode_moved_to_own_card(settings_app):
    """Remark 29 radios in «Форматы по умолчанию» were replaced by the «Толщина SVG» card (remark 32)."""
    sp = pytest.importorskip("ui.pages.settings_page")
    assert not hasattr(sp, "SVG_MODE_H")
    page = settings_app.settings_page
    assert page.c_formats.body_h_fn() == sp.FMT_ROWS_H                   # three format rows, no radios
    s = settings_app.settings
    s.set("last_export", {"formats": ["SVG"], "svg_mode": "original"})
    page._set_svg_mode("stroke")
    assert s.get("svg_mode") == "stroke" and "svg_mode" not in s.get("last_export")   # the default, not a quick change
    page._set_svg_mode("original")


def test_svg_thickness_icon_is_fluent_glyph():
    im = Image.open(ROOT / "assets" / "icons" / "svg_thickness.png")
    assert im.size == (96, 96) and im.mode == "RGBA" and im.getchannel("A").getbbox()


def pump_r5(settings_app, ms=50):
    import time
    end = time.time() + ms / 1000
    while time.time() < end:
        settings_app.root.update()
        time.sleep(0.01)


# ---------------------------------------------------------------- 32: settings card
def test_settings_svg_card(settings_app):
    from ui.pages import settings_page as SP
    sp = settings_app.settings_page
    groups = dict(sp.groups)
    exp = groups["shell.step.export"]
    assert exp.index(sp.c_svg) == exp.index(sp.c_dpi) + 1        # remark 51: by format, after «Разрешение PNG»
    assert sp.c_formats.body_h_fn() == SP.FMT_ROWS_H and not hasattr(sp, "svg_radios")
    sp._set_svg_mode("original")
    pump_r5(settings_app, 50)
    assert sp.c_svg.height() == SP.CARD_H and not sp.svg_line_box.winfo_ismapped()
    assert sp.svg_combo.items == ["Как в оригинале", "Заданная толщина"] and sp.svg_combo.index == 0
    settings_app.settings.set("last_export", {"svg_line_mm": 0.5})
    sp._set_svg_mode("stroke")
    sp.area.scroll_to(sp.c_svg.ly - 100)
    pump_r5(settings_app, 80)
    assert settings_app.settings.get("svg_mode") == "stroke"
    assert sp.c_svg.height() == SP.CARD_H + SP.SVG_LINE_ROW_H and sp.svg_line_box.winfo_ismapped()
    assert sp.svg_line_box.apply_btn is not None
    assert sp._apply_svg_line("0,35") is True
    assert settings_app.settings.get("svg_line_mm") == 0.35 and "svg_line_mm" not in settings_app.settings.get("last_export")
    assert sp._apply_svg_line("9,5") is False
    assert ex.resolve_svg_line(settings_app.settings.get("last_export"), settings_app.settings.get("svg_line_mm")) == 0.35
    sp._set_svg_mode("original")


def test_settings_dpi_combo_items(settings_app):
    sp = settings_app.settings_page
    sp.sync()
    assert sp.dpi_combo.items == ["300 DPI", "600 DPI", "1200 DPI"]
    assert sp.dpi_combo.items[sp.dpi_combo.index] == f"{settings_app.settings.get('png_resolution')} DPI"


# ---------------------------------------------------------------- 34: «Удалить шаблон»
def test_delete_template_link_and_flow(settings_app):
    from ui.pages import export_page as EP
    from ui.widgets.overlay import Popup
    ep = settings_app.export_page
    settings_app.settings.set("custom_sizes", [{"id": "1", "name": "Штамп КБ", "w_mm": 20, "h_mm": 8},
                                      {"id": "2", "name": "Визитка", "w_mm": 30, "h_mm": 10}])
    settings_app.settings.set("default_size", "tpl:2")
    settings_app.settings.set("last_export", {"size": "tpl:2"})
    ep.size_key = "tpl:2"
    ep.c_size.layout(0, 0, EP.LEFT_W)
    assert ep.c_size.mode == "template" and ep.selected_template()["name"] == "Визитка"
    assert ep.c_size.delete_link.label == "Удалить шаблон"
    assert ep.c_size.delete_link.color == ep.c_size.save_link.color      # same blue link
    ep.delete_template()
    pump_r5(settings_app, 50)
    dlg = Popup.current
    # stage 5 (mockup 51): the title names the size with its dimensions, the name kept on one line (NBSP)
    assert dlg is not None and dlg.title.replace("\xa0", " ") == "Удалить размер «Визитка · 30 × 10 мм»?"
    assert [b[0] for b in dlg.buttons_spec] == ["Удалить", "Отмена"]
    assert "".join(t for line in dlg.lines for t, _ in line).strip() == "По умолчанию станет 15 × 5 мм"
    dlg._activate(0)
    pump_r5(settings_app, 120)
    assert [s["id"] for s in settings_app.settings.get("custom_sizes")] == ["1"]
    assert settings_app.settings.get("default_size") == ex.SIZE_15X5 and ep.size_key == ex.SIZE_15X5
    assert "size" not in settings_app.settings.get("last_export")
    ep.c_size.layout(0, 0, EP.LEFT_W)
    assert ep.c_size.mode == "none"
    # a non-default template: no extra line; «Отмена» keeps it
    ep.size_key = "tpl:1"
    ep.delete_template()
    pump_r5(settings_app, 50)
    dlg = Popup.current
    assert dlg.lines == [] and dlg.title.replace("\xa0", " ") == "Удалить размер «Штамп КБ · 20 × 8 мм»?"
    dlg._activate(1)
    pump_r5(settings_app, 80)
    assert len(settings_app.settings.get("custom_sizes")) == 1 and ep.size_key == "tpl:1"
    ep.size_key = ex.SIZE_15X5
    for k in ("15x5", ex.SIZE_ORIGINAL, ex.SIZE_CUSTOM):
        ep.size_key = k
        assert ep.selected_template() is None
    ep.size_key = ex.SIZE_15X5


def pump_r6(app_small, ms=50, until=None, timeout=20.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app_small.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def test_settings_reset_card_after_about(app_small):
    app_small.open_settings()
    pump_r6(app_small, 100)
    sp = app_small.settings_page
    keys = [k for k, _ in sp.groups]
    assert keys[-2:] == ["settings.about", "settings.reset"]
    assert sp.btn_reset.kind == "danger"
    from ui.widgets.overlay import Popup
    sp._confirm_reset()
    dlg = Popup.current
    assert dlg is not None and dlg.title == "Сбросить настройки?" and dlg.esc_index == 1
    assert [k for _, k, _ in dlg.buttons_spec] == ["danger", "secondary"]
    app_small.settings.set("if_exists", "replace")
    dlg.escape()                                    # Esc = «Отмена»
    pump_r6(app_small, 50)
    assert app_small.settings.get("if_exists") == "replace"
    sp._confirm_reset()
    Popup.current._activate(0)
    pump_r6(app_small, 50)
    assert app_small.settings.get("if_exists") == "ask"
    app_small.close_settings()
    pump_r6(app_small, 50)


"""Remarks 46–58 (2026-11-18, «Вноси правки»): update «Отмена» width (46), Settings colour card (47),
«Требует внимания» for doubts (48), help texts (49), «Толщина DXF» (50), Export card order (51), blue ink
over a stamp (52), a separate flourish (53), DPI 72 (54), print / stamp next to blue ink (55, 56),
crossed strokes in the auto frame (57), swatches wrap + «Удалить цвет» on screen 3 (58)."""


def pump_r7(app, ms=50, until=None, timeout=10.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def settings(app):
    close_all()
    if not app.settings_open:
        app.open_settings()
    pump_r7(app, 60)
    return app.settings_page


def test_r47_colour_card_rows_menu_and_delete(app):
    from ui.widgets.overlay import Popup
    app.settings.set("custom_colors", [{"id": "1", "name": "Бордо", "hex": "#7A1F2B"}])
    app.settings.set("default_color", "custom:1")
    sp = settings(app)
    sp.c_color.is_open = True
    sp.sync()
    pump_r7(app, 40)
    items = sp._color_items()
    assert [k for k, *_ in items][:5] == [k for k, _ in ex.BUILTIN_COLORS] and items[-1][0] == "custom:1"
    assert sp._color_summary() == "Бордо"
    assert sp.c_color.height() == sp.c_color.head_h() + sp._colors_body_h()
    assert sp.btn_add_color.winfo_ismapped() and all(b.winfo_ismapped() for b in sp.color_more[:len(items)])
    sp._color_menu(2)                                             # built-in: only «Сделать по умолчанию»
    pump_r7(app, until=lambda: Popup.current is not None, timeout=2)
    assert [(it.text, bool(it.disabled)) if it else None for it in Popup.current.items] == [("Сделать по умолчанию", False)]
    close_all()
    sp._color_menu(len(items) - 1)                                # own default colour
    pump_r7(app, until=lambda: Popup.current is not None, timeout=2)
    assert [(it.text, bool(it.disabled)) if it else None for it in Popup.current.items] == [
        ("Сделать по умолчанию", True), ("Изменить", False), None, ("Удалить", False)]
    close_all()
    dlg = sp._delete_color("custom:1")
    assert "Бордо" in "".join(dlg.title_lines)
    assert "По умолчанию станет Яркий синий" in "".join(t for ln in dlg.lines for t, _ in ln)   # remark 126
    dlg._activate(1)                                              # «Отмена»
    assert app.settings.get("custom_colors")
    dlg = sp._delete_color("custom:1")
    dlg._activate(0)
    pump_r7(app, 30)
    assert app.settings.get("custom_colors") == [] and app.settings.get("default_color") == ex.DEFAULT_COLOR_KEY


def test_r47_edit_colour_dialog_prefilled(app):
    from ui.dialogs.color_dialog import CustomColorDialog
    from ui.dialogs import colors as C
    app.settings.set("custom_colors", [{"id": "4", "name": "Фиолетовый", "hex": "#3A2F8F"}])
    sp = settings(app)
    sp._edit_color("custom:4")
    pump_r7(app, 40)
    from ui.widgets.overlay import Popup
    dlg = Popup.current
    assert isinstance(dlg, CustomColorDialog)
    assert dlg.f_name.get() == "Фиолетовый" and dlg.f_hex.get().upper() == "#3A2F8F"
    assert [b[0] for b in dlg.buttons_spec] == ["Отмена", "Сохранить"]
    dlg.f_name.set("Мой фиолетовый")
    dlg.submit()
    pump_r7(app, 30)
    assert C.custom_colors(app)[0]["name"] == "Мой фиолетовый" and C.custom_colors(app)[0]["id"] == "4"
    app.settings.set("custom_colors", [])


def test_r58_swatches_wrap_and_delete_link(app):
    from ui.pages import export_page as EP
    app.settings.set("custom_colors", [{"id": str(i), "name": f"Цвет {i}", "hex": "#%02X3050" % (i * 20)}
                                       for i in range(1, 11)])
    if app.export_page is None:
        from ui.pages.export_page import ExportPage
        app.export_page = ExportPage(app.root, app)
    ep = app.export_page
    ep.changed = lambda: None                                      # no photo here: layout only
    ep.color_key = ex.DEFAULT_COLOR_KEY
    ep.color_open = True
    ep.c_color.rebuild()
    ep.c_color.layout(0, 0, 424)
    per = ep.c_color.per_row(424)
    assert len(ep.c_color.swatches) == 16 and per < 16 and ep.c_color.rows == 2
    xs = [s.lx + s.lw for s in ep.c_color.swatches]
    assert max(xs) <= 424 - 15 + 2                                 # nothing past the card edge
    assert not ep.c_color.delete_link.winfo_ismapped() or ep.c_color.delete_link.lw == 0
    h_builtin = ep.c_color.body_h
    ep.color_key = "custom:3"
    ep.c_color.layout(0, 0, 424)
    assert ep.c_color.body_h == h_builtin + EP.COLOR_DELETE_ROW_H
    assert ep.c_color.delete_link.label == "Удалить цвет"
    dlg = ep.ask_delete_color("custom:3")
    assert dlg is not None
    dlg._activate(0)
    pump_r7(app, 30)
    assert ep.color_key == ex.DEFAULT_COLOR_KEY and len(app.settings.get("custom_colors")) == 9
    assert ep.ask_delete_color("blue") is None                    # built-in colours are not deleted
    close_all()
    app.settings.set("custom_colors", [])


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


def settings_s5(app):
    close_all_s5()
    if not app.settings_open:
        app.open_settings()
    pump_s5(app, 60)
    sp = app.settings_page
    sp.c_sizes.is_open = True
    sp.sync()
    pump_s5(app, 30)
    return sp


def labels(menu):
    return [(it.text, bool(it.disabled)) if it is not None else None for it in menu.items]


# ------------------------------------------------------------------ 1. sizes
def test_size_rows_menus_built_in_and_own(app):
    app.settings.set("custom_sizes", [{"id": "1", "name": "Штамп КБ", "w_mm": 20, "h_mm": 8}])
    app.settings.set("default_size", ex.SIZE_15X5)
    sp = settings_s5(app)
    opts = sp._size_options()
    keys = [k for k, _, _ in opts]
    assert keys[-1] == "tpl:1" and ex.SIZE_15X5 in keys
    assert len(sp.size_more) >= len(opts) and sp.btn_add_size.winfo_ismapped()
    # 52: built-in default → only «Сделать по умолчанию», inactive
    sp._size_menu(keys.index(ex.SIZE_15X5))
    assert labels(popups().current) == [("Сделать по умолчанию", True)]
    close_all_s5()
    # 36: own size → «Сделать по умолчанию» / «Изменить» / — / «Удалить»
    sp._size_menu(len(opts) - 1)
    assert labels(popups().current) == [("Сделать по умолчанию", False), ("Изменить", False), None, ("Удалить", False)]
    popups().current.items[0].command()
    close_all_s5()
    pump_s5(app, 30)
    assert app.settings.get("default_size") == "tpl:1"
    assert sp._size_summary() == "Штамп КБ · 20 × 8 мм"
    # height grows by one 40 px row per size
    n = len(sp._size_options())
    assert sp._sizes_body_h() == 4 + 40 * n + 11 + 32 + 19
    app.settings.set("default_size", ex.SIZE_15X5)


def test_add_edit_delete_size_dialogs(app):
    app.settings.set("custom_sizes", [])
    app.settings.set("default_size", ex.SIZE_15X5)
    sp = settings_s5(app)
    sp._add_size()
    pump_s5(app, 40)
    dlg = popups().current
    assert dlg.title == "Добавить размер" and [b[0] for b in dlg.buttons_spec] == ["Сохранить", "Отмена"]
    dlg.boxes["name"].entry.insert(0, "Визитка")
    dlg.boxes["w"].entry.insert(0, "0")        # invalid width keeps the dialog open
    dlg.boxes["h"].entry.insert(0, "10")
    dlg._activate(0)
    assert popups().current is dlg and not dlg.closed
    dlg.boxes["w"].entry.delete(0, "end")
    dlg.boxes["w"].entry.insert(0, "30,5")
    dlg._activate(0)
    pump_s5(app, 40)
    assert app.settings.get("custom_sizes") == [{"id": "1", "name": "Визитка", "w_mm": 30.5, "h_mm": 10.0}]
    # empty name → «W × H мм»
    sp._add_size()
    pump_s5(app, 40)
    d2 = popups().current
    d2.boxes["w"].entry.insert(0, "12")
    d2.boxes["h"].entry.insert(0, "4")
    d2._activate(0)
    pump_s5(app, 40)
    assert app.settings.get("custom_sizes")[1]["name"] == "12 × 4 мм"
    # 49: edit
    sz = app.settings.get("custom_sizes")[0]
    sp._edit_size(sz)
    pump_s5(app, 40)
    d3 = popups().current
    assert d3.title == "Изменить размер" and d3.boxes["w"].entry.get() == "30,5"
    d3.boxes["name"].entry.delete(0, "end")
    d3.boxes["name"].entry.insert(0, "Визитка 2")
    d3._activate(0)
    pump_s5(app, 40)
    assert app.settings.get("custom_sizes")[0]["name"] == "Визитка 2"
    # 51: delete the default → note; 56: delete another → no note
    app.settings.set("default_size", "tpl:1")
    sp._delete_size(app.settings.get("custom_sizes")[0])
    pump_s5(app, 40)
    d4 = popups().current
    assert d4.title.replace("\xa0", " ") == "Удалить размер «Визитка 2 · 30,5 × 10 мм»?"
    assert [k for _, k, _ in d4.buttons_spec] == ["danger", "secondary"] and d4.esc_index == 1
    assert "".join(s for ln in d4.lines for s, _ in ln).strip() == "По умолчанию станет 15 × 5 мм"
    d4._activate(0)
    pump_s5(app, 40)
    assert [s["id"] for s in app.settings.get("custom_sizes")] == ["2"]
    assert app.settings.get("default_size") == ex.SIZE_15X5
    sp._delete_size(app.settings.get("custom_sizes")[0])
    pump_s5(app, 40)
    d5 = popups().current
    assert d5.lines == []
    d5.escape()
    pump_s5(app, 40)
    assert len(app.settings.get("custom_sizes")) == 1
    app.settings.set("custom_sizes", [])
    close_all_s5()


def test_long_delete_title_wraps(app):
    from ui.dialogs import sizes as SZ
    sz = {"id": "9", "name": "Очень длинное название шаблона для печати на бланках", "w_mm": 40, "h_mm": 12}
    app.settings.set("custom_sizes", [sz])
    d = SZ.confirm_delete_size(app, sz)
    pump_s5(app, 30)
    assert len(d.title_lines) >= 2 and d.title_extra == 26 * (len(d.title_lines) - 1)
    d.escape()
    app.settings.set("custom_sizes", [])


# ------------------------------------------------------------------ 2. own colours
def test_delete_own_colour_from_settings(app):
    app.settings.set("custom_colors", [{"id": "1", "name": "Бордо", "hex": "#7A1F2B"}])
    app.settings.set("default_color", "custom:1")
    sp = settings_s5(app)
    items = sp._color_items()
    assert sp._delete_color(items[0][0]) is None      # built-in colour: nothing to delete
    dlg = sp._delete_color(items[-1][0])              # remark 47: asks first
    assert dlg is not None
    dlg._activate(0)
    pump_s5(app, 30)
    close_all_s5()
    assert app.settings.get("custom_colors") == [] and app.settings.get("default_color") == ex.DEFAULT_COLOR_KEY


# ------------------------------------------------------------------ 8. 1000 px column
def test_column_width_on_wide_and_min_window(app):
    sp = settings_s5(app)
    assert sp.column(2560) == (780.0, 1000) and sp.column(1024) == (56.0, 912)
    assert sp.column(1280) == (140.0, 1000)
    app.close_settings()
    app.open_help("start")
    pump_s5(app, 30)
    hp = app.help_page
    assert hp.column(2560) == (780.0, 1000) and hp.column(1024) == (56.0, 912)
    app.close_help()
