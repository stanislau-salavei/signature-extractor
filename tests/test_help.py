"""«Справка» (ui/pages/help_page.py) and the help windows (ui/dialogs/formats_help.py)."""
from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image



ROOT = Path(__file__).resolve().parents[1]


def rows():
    with open(ROOT / "i18n" / "strings_ru_en.csv", encoding="utf-8-sig", newline="") as f:
        return {r[0]: r for r in csv.reader(f)}


def test_help_card_and_icons():
    fh = pytest.importorskip("ui.dialogs.formats_help")
    r = rows()
    fake = SimpleNamespace(t=lambda k, **kw: r[k][2] if k in r else k)
    blocks = fh.generic_blocks(fake, "process")
    card = next(d for k, d in blocks if k == "card" and d[1] == "Поворот фото")
    assert card[0] == "hc_rotate" and len(card[2]) == 3
    for n in ("rotate_left", "rotate_right", "hc_rotate"):
        im = Image.open(ROOT / "assets" / "icons" / f"{n}.png")
        assert im.size == (96, 96) and im.mode == "RGBA" and im.getchannel("A").getbbox()


def _fills(box):
    return {box.itemcget(i, "fill") for i in box.find_all() if box.type(i) == "text"}


def _help_boxes(app, topic, page):
    from ui.dialogs.formats_help import _Content, formats_blocks, topic_blocks
    blocks = formats_blocks(app.t) if topic == "formats" else topic_blocks(app, topic)
    c = _Content(app.root, blocks, page=page) if not page else _Content(app.root, blocks, page=True, text_w=760)
    h = c.measure()
    c.geom(0, 0, (760 if page else c.text_w) + 2 * c.pad_l, h)
    c.redraw()
    return c


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_r125_help_text_has_no_muted_colour(app, theme):
    from ui.theme import F, Theme
    old = app.settings.get("theme")
    app.set_theme_pref(theme)
    pump(app, 30)
    try:
        muted, text = Theme.c("muted"), Theme.c("text")
        assert muted != text
        semibold = str(F(13, "semibold"))
        for topic in ("start", "prep", "process", "batch", "formats"):
            for page in (True, False):
                c = _help_boxes(app, topic, page)
                try:
                    fills = _fills(c)
                    assert muted not in fills, (theme, topic, page)
                    assert text in fills
                    # «quoted» UI names stay semibold inside the now-dark paragraphs
                    if topic == "process":
                        quoted = [i for i in c.find_all() if c.type(i) == "text"
                                  and re.fullmatch(r"«[^»]+»", c.itemcget(i, "text"))]
                        assert len(quoted) >= 10
                        assert all(c.itemcget(i, "font") == semibold for i in quoted)
                        assert all(c.itemcget(i, "fill") == text for i in quoted)
                finally:
                    c.destroy()
    finally:
        app.set_theme_pref(old or "light")
        pump(app, 30)


def test_r125_help_page_and_formats_window_render_dark_text(app):
    from ui.dialogs.formats_help import HelpWindow, _Content
    from ui.theme import Theme
    from ui.widgets.overlay import Popup
    app.open_help("process")
    pump(app, 100)
    contents = [w for w in app.help_page.area.inner.winfo_children() if isinstance(w, _Content)]
    assert contents and Theme.c("muted") not in _fills(contents[0])
    HelpWindow.open(app, "formats")
    pump(app, 100)
    dlg = Popup.current

    def walk(w):
        for ch in w.winfo_children():
            yield ch
            yield from walk(ch)
    boxes = [w for w in walk(app.root) if isinstance(w, _Content)]
    assert boxes and all(Theme.c("muted") not in _fills(b) for b in boxes)
    dlg.close()
    pump(app, 30)


def pump(app, ms=50, until=None, timeout=10.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


CSV = ROOT / "i18n" / "strings_ru_en.csv"


def rows_r10():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def _ai_free(s: str) -> bool:
    s = s.replace("AutoCAD", "")
    return "AI" not in s and "ИИ" not in s and "нейросет" not in s.lower() and "видеокарт" not in s.lower()


def test_r78_help_has_no_ai_card():
    fh = pytest.importorskip("ui.dialogs.formats_help")
    r = rows_r10()
    fake = SimpleNamespace(t=lambda k, **kw: r[k][2] if k in r else k)
    assert "AI-поиск подписи" not in fh.card_titles(fh.generic_blocks(fake, "process"))
    for topic in ("start", "prep", "process", "batch"):
        assert _ai_free(json.dumps(fh.generic_blocks(fake, topic), ensure_ascii=False, default=str)), topic


def test_r77_help_says_under_the_image():
    a = rows_r10()["help.batch.attention_text"]
    assert "(при одном фото — под изображением)" in a[2] and "(with one photo, below the image)" in a[3]


def rows_r11():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def test_r89_help_text_says_inside():
    r = rows_r11()["help.batch.attention_text"]
    assert "а в ней — причина для выбранного фото" in r[2] and "под ней" not in r[2]
    assert "showing the reason for the selected photo" in r[3] and "below it" not in r[3]


def rows_r3():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def test_approved_help_texts():
    r = rows_r3()
    assert r["help.formats.png_margin"][2].startswith("Поле рамки: отступ от подписи до края файла (по умолчанию 0,1 мм). "
                                                      "Задаётся в карточке «Размер подписи» и действует на все форматы.")   # + 49, 164
    assert r["help.formats.dxf"][2] == "DXF — для AutoCAD и КОМПАС-3D"
    assert r["help.formats.svg_thickness"][2].startswith(
        "Толщина: «Как в оригинале» сохраняет штрихи такими, как на снимке, а «Заданная толщина» рисует линию "
        "по середине штриха выбранной толщины (по умолчанию 0,18 мм).")
    # remark 49 (item 6) replaced the toggles text
    assert r["help.formats.toggles"][2].startswith("Каждый формат включается переключателем в своей карточке. В карточке PNG "
                                            "выбирается разрешение, в карточке SVG — режим толщины, в карточке DXF — "
                                            "толщина линии. Если выключить все форматы, сохранять нечего: в "
                                            "предпросмотре появится подсказка, а кнопка «Сохранить» станет неактивной.")   # + 164, 199
    assert "PNG card" not in r["export.png.margin"][4].split("moved there from the PNG card")[0]
    for k in ("export.svg.mode", "export.svg.mode.original", "export.svg.mode.stroke", "export.svg.line",
              "export.svg.line.desc"):
        assert r[k][2] and r[k][3]
    assert r["export.svg.mode.original"][2] == "Как в оригинале" and r["export.svg.mode.stroke"][2] == "Заданная толщина"


def test_formats_help_order():
    """Remark 41: «Форматы экспорта» is cards; «Поле рамки» stays in the «Размер подписи» card after «Свой размер»."""
    fh = pytest.importorskip("ui.dialogs.formats_help")
    r = rows_r3()
    t = lambda k, **kw: r[k][2] if k in r else k
    blocks = fh.formats_blocks(t)
    cards = {d[1] or d[0]: ["".join(s for s, _ in x[1]) for x in d[2] if x[0] == "li"] for k, d in blocks if k == "card"}
    size = cards[r["export.size"][2]]
    margin_i = next(i for i, d in enumerate(size) if d.startswith("Поле рамки"))
    custom_i = next(i for i, d in enumerate(size) if d.startswith("«Свой размер"))
    assert margin_i == custom_i + 1
    assert any(s.startswith("Толщина: «Как в оригинале»") for s in cards[r["help.formats.svg"][2]])


def test_help_fits_minimum_window():
    fh = pytest.importorskip("ui.dialogs.formats_help")
    dlg = object.__new__(fh.HelpWindow)
    dlg.app = SimpleNamespace(height=lambda: 648)
    dlg._content_h = 5000
    panel = 1 + dlg._body_h() + 81 + 1
    assert panel <= 648 - 2 * 16
    dlg._content_h = 200                                         # short topics: no empty space
    assert dlg.scroll_h() == 200


def rows_r4():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def fake_app(lang=2):
    r = rows_r4()
    return SimpleNamespace(t=lambda k, **kw: r[k][lang] if k in r else k,
                           i18n=SimpleNamespace(strings={k: {} for k in r}))


# ------------------------------------------------------------------ 30: «Справка» page
def test_menu_help_opens_page_and_context_help_stays_dialog(app):
    from tests.ui_helpers import current_dialog, pump
    from ui.dialogs.formats_help import HelpWindow
    while current_dialog() is not None:
        current_dialog().close()
    app.go_home()
    app.open_help()
    pump(app, 50)
    assert app.help_open and app.help_page is not None and app.help_page.visible and current_dialog() is None
    app._esc()                                                           # Esc closes the page
    pump(app, 30)
    assert not app.help_open
    for fn in (app.open_help_prep, app.open_formats_help):               # «?» next to a setting: a dialog
        fn()
        pump(app, 30)
        assert isinstance(current_dialog(), HelpWindow) and not app.help_open
        current_dialog().close()


def test_help_page_topics_and_blocks():
    hp = pytest.importorskip("ui.pages.help_page")
    assert hp.TOPICS == ("start", "prep", "process", "batch", "formats")
    for tp in hp.TOPICS:
        assert (ROOT / "assets" / "icons" / f"help_{tp}.png").exists()
    page = object.__new__(hp.HelpPage)
    page.app = fake_app(lang=2)
    for tp in hp.TOPICS:
        page.topic = tp
        b = page.blocks()
        assert b[0] == ("title", rows_r4()[f"help.nav.{tp}"][2]) and len(b) > 3


def test_process_and_batch_sections_have_headings():
    """Remark 41: every section is a card with an icon and its heading as the card title."""
    fh = pytest.importorskip("ui.dialogs.formats_help")
    app = fake_app(lang=2)
    assert fh.card_titles(fh.generic_blocks(app, "process")) == [
        "Рамка области", "Ластик", "Поворот фото", "Выравнивание фона", "Фильтр по цвету чернил",
        "Тонкая настройка", "Фон предпросмотра"]                        # remark 78: no «AI-поиск подписи»
    assert fh.card_titles(fh.generic_blocks(app, "batch")) == [
        "Лента фото", "Настройки для всех фото", "Требуют внимания", "Добавить и убрать", "Сохранение"]
    for tp in ("start", "prep", "process", "batch"):
        assert all(len(d) < 40 for d in fh.card_titles(fh.generic_blocks(app, tp))), tp


def rows_r6():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ------------------------------------------------------------------ 41 / 42 / 44: help cards
def fake_app_r6(lang=2):
    from types import SimpleNamespace
    r = rows_r6()
    return SimpleNamespace(t=lambda k, **kw: r[k][lang] if k in r else k,
                           i18n=SimpleNamespace(strings={k: {} for k in r}))


def test_help_topics_are_icon_cards_with_existing_icons():
    fh = pytest.importorskip("ui.dialogs.formats_help")
    app_small = fake_app_r6()
    for tp in ("start", "prep", "process", "batch", "formats"):
        blocks = fh.topic_blocks(app_small, tp)
        cards = [d for k, d in blocks if k == "card"]
        assert cards, tp
        assert {k for k, _ in blocks} <= {"intro", "intro_logo", "card", "examples"}, tp
        for icon, _title, _items in cards:
            if icon in ("PNG", "SVG", "DXF"):          # format tiles carry the format name, not an icon
                continue
            assert (ROOT / "assets" / "icons" / f"{icon}.png").exists(), icon


def test_prep_examples_come_first_and_assets_exist():
    fh = pytest.importorskip("ui.dialogs.formats_help")
    r = rows_r6()
    blocks = fh.topic_blocks(fake_app_r6(), "prep")
    kinds = [k for k, _ in blocks]
    assert kinds.index("examples") < kinds.index("card")
    for n in ("good", "shadow", "glare", "tiny", "skew"):
        assert (ROOT / "assets" / "help" / f"ex_{n}.png").exists()
    assert "help.prep.more" not in r or not any("Ещё несколько советов" in str(d) for _, d in blocks)


def test_formats_help_has_name_template_card():
    fh = pytest.importorskip("ui.dialogs.formats_help")
    r = rows_r6()
    t = lambda k, **kw: r[k][2] if k in r else k
    text = json.dumps(fh.formats_blocks(t), ensure_ascii=False)
    assert r["help.formats.name_template"][2].split(" ")[0] in text


def test_r45_help_names_the_new_button_and_checkbox_is_kept():
    r = rows_r6()
    assert "«Применить настройки ко всем»" in r["help.batch.all_text"][2]
    assert r["help.batch.all_text"][3].startswith("You can set") and "Apply settings to all asks first" in r["help.batch.all_text"][3]
    assert r["batch.apply_all"][2:4] == ["Применить ко всем", "Apply to all"]      # file-exists checkbox (44)
    for k, row in r.items():
        if k.startswith("help."):
            assert "«Применить ко всем»" not in row[2] and "Apply to all " not in row[3], k


"""Remarks 46–58 (2026-11-18, «Вноси правки»): update «Отмена» width (46), Settings colour card (47),
«Требует внимания» for doubts (48), help texts (49), «Толщина DXF» (50), Export card order (51), blue ink
over a stamp (52), a separate flourish (53), DPI 72 (54), print / stamp next to blue ink (55, 56),
crossed strokes in the auto frame (57), swatches wrap + «Удалить цвет» on screen 3 (58)."""


def rows_r7():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def test_r49_help_texts():
    r = rows_r7()
    assert r["help.process.frame2"][2].startswith("Чтобы изменить рамку, нажмите «Рамка области»")
    assert "Ctrl+Z и Ctrl+Y" in r["help.process.eraser"][2] and "Ctrl+Z and Ctrl+Y" in r["help.process.eraser"][3]
    assert "(Ctrl+V)" in r["help.prep.add_text"][2] and "«Пакетная обработка папки»" in r["help.prep.add_text"][2]
    assert "«Удалить шаблон»" in r["help.formats.size_templates"][2]
    assert r["help.formats.toggles"][2].startswith("Каждый формат включается переключателем")
    assert "«Проверить сейчас»" in r["help.start.privacy_text"][2]
    assert "после подтверждения" in r["help.batch.all_text"][2]
    assert "программа сначала спросит «Начать заново?»." in r["help.batch.add_remove_text"][2]
    assert r["help.start.settings"][2:4] == ["Параметры", "Settings"]
    assert "разрешение PNG, толщина линий SVG и DXF, папка" in r["help.start.settings_text"][2]
    assert "PNG resolution, SVG and DXF line thickness, save location" in r["help.start.settings_text"][3]
    assert "(по умолчанию — «Спрашивать»)" in r["help.batch.exists_text"][2]
    for k in ("png_res", "svg_thickness", "png_margin", "dxf_text"):
        assert r[f"help.formats.{k}"][2].endswith("Значение по умолчанию задаётся в параметрах."), k
        assert r[f"help.formats.{k}"][3].endswith("The default is set in Settings."), k
    assert "(по умолчанию подпись_{имя})" in r["help.batch.save_text"][2]
    assert "в Параметрах › Экспорт › «Цвет подписи по умолчанию»." in r["help.formats.color"][2]   # 164: + R, G, B arrows
    # 48: the help text is unchanged
    assert r["help.batch.attention_text"][2].startswith("Если программа не уверена в результате")


def test_r49_help_start_has_settings_card():
    from ui.dialogs import formats_help as FH
    from core.i18n import I18n
    t = I18n(CSV, "ru").t
    titles = FH.card_titles(FH._start(t))
    assert titles[-2:] == ["Параметры", "Журнал ошибок"]          # remark 151: the log card after it


def test_r151_help_log_card_names_the_button_and_the_file():
    r = rows_r8()
    assert r["help.start.log"][2:4] == ["Журнал ошибок", "Error log"]
    ru, en = r["help.start.log_text"][2:4]
    assert "«Показать журнал»" in ru and "signature_extractor_<дата>_<время>_<номер процесса>.log" in ru   # 177, 199
    assert "«Сообщить о проблеме»" in ru
    assert "у каждого окна программы свой файл" in ru and "each app window has its own file" in en     # remark 177
    assert "Show log" in en and "signature_extractor_<date>_<time>_<process number>.log" in en and "Report an issue" in en
    assert r["common.show_log"][2:4] == ["Показать журнал", "Show log"]


def close_all():
    from ui.widgets.overlay import Popup
    while Popup.current is not None:
        Popup.close_current()


def test_r49_help_page_renders_settings_card(app):
    close_all()
    if app.settings_open:
        app.close_settings()
    app.open_help("start") if hasattr(app, "open_help") else None
    pump(app, 60)
    from ui.dialogs import formats_help as FH
    assert "Параметры" in FH.card_titles(FH._start(app.t))


def rows_r8():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def test_r60_61_69_70_71_help_texts():
    r = rows_r8()
    c = r["help.formats.color"][2]
    assert "Кнопка «+» добавляет свой цвет. Чтобы удалить свой цвет, выберите его и нажмите «Удалить цвет» под образцами или щёлкните по образцу правой кнопкой." in c
    assert c.endswith("«Цвет подписи по умолчанию». В окне своего цвета значения R, G и B можно менять стрелками ▲ и ▼ "
                      "или клавишами ↑ и ↓.")   # remark 164
    assert "The + button adds a custom color. To delete a custom color, select it and click Delete color below the swatches, or right-click its swatch." in r["help.formats.color"][3]
    a = r["help.batch.attention_text"]
    assert "жёлтая панель (при одном фото — под изображением), а в ней — причина для выбранного фото" in a[2]   # 77, 89
    assert ("Если подпись не найдена, экспорт будет недоступен, пока вы не поправите или не уберёте это фото. Если есть сомнения, экспорт доступен, но фото стоит проверить.") in a[2]   # + 199
    assert ("If no signature is found, export is unavailable until you fix or remove that photo. If there are doubts, export is available, but check the photo.") in a[3]
    assert r["help.batch.attention_reasons"][2].startswith("Возможные причины: подпись бледная")
    assert "«Цвет чернил похож на печать — проверьте подпись»" in r["help.process.ink_auto"][2]
    assert r["help.process.ink_exclude"][2].startswith("«Исключить цвет» (только в режиме «Вручную»)")
    assert r["help.process.frame1"][2].endswith("проверьте, что выбрана нужная.")
    assert r["help.prep.paper_text"][2].endswith("а лишнее уберите через «Исключить цвет».")
    assert r["help.process.frame4"][2].startswith("Линии таблиц и линовку рамка не учитывает.")
    assert r["process.meta.frame_large"][2] == "Если рамка охватывает больше половины листа, уменьшите её или уберите лишнее ластиком"   # 78, 85
    assert r["help.batch.add_remove_text"][2].endswith("Чтобы вернуться на начальный экран, выберите в меню ⋯ «Начать заново». Программа всегда спросит подтверждение, а без загруженных фото пункт неактивен.")
    assert r["help.batch.add_remove_text"][3].endswith("To go back to the start screen, choose Start over from the ⋯ menu. The app always asks you to confirm; with no photos loaded, the item is unavailable.")


def test_r69_help_builder_uses_the_new_keys():
    from core.i18n import I18n
    from ui.dialogs import formats_help as FH
    i = I18n(CSV, "ru")
    txt = json.dumps(FH._process(i.t), ensure_ascii=False, default=str)
    assert "точки этого цвета уберутся из подписи" in txt
    txt = json.dumps(FH._batch(i.t), ensure_ascii=False, default=str)
    assert "цвет чернил похож на печать." in txt


def rows_s5():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def popups():
    from ui.widgets.overlay import Popup
    return Popup


def close_all_s5():
    P = popups()
    while P.current is not None:
        P.close_current()


# ------------------------------------------------------------------ 9. help texts, i18n
def test_every_help_key_is_shown(app, monkeypatch):
    from core import i18n as I
    used = set()
    orig = I.I18n.t

    def rec(self, key, **kw):
        used.add(key)
        return orig(self, key, **kw)
    monkeypatch.setattr(I.I18n, "t", rec)
    from ui.pages.help_page import TOPICS
    for tp in TOPICS:
        app.open_help(tp)
        pump(app, 40)
    app.close_help()
    from ui.dialogs.formats_help import HelpWindow
    for tp in TOPICS:
        HelpWindow.open(app, tp)
        pump(app, 30)
        close_all_s5()
    keys = {k for k in rows_s5() if k.startswith("help.")}
    assert keys - used == set()


def test_r164_help_after_154_164():
    """Remark 164: the help describes the ▲/▼ and ↑/↓ steps, the defaults, the no-format hint and that the
    screen-3 choices (the margin too) last until the app is closed."""
    r = rows_r8()
    ru = {k: r[f"help.formats.{k}"][2] for k in ("png_margin", "dxf_text", "svg_thickness", "size_custom",
                                                   "size_templates", "color", "toggles", "lead")}
    en = {k: r[f"help.formats.{k}"][3] for k in ru}
    assert "(по умолчанию 0,1 мм)" in ru["png_margin"] and "с шагом 0,1 мм стрелками ▲ и ▼" in ru["png_margin"]
    assert "(0.1 mm by default)" in en["png_margin"] and "in 0.1 mm steps" in en["png_margin"]
    for k in ("dxf_text", "svg_thickness"):
        assert "с шагом 0,01 мм стрелками ▲ и ▼ или клавишами ↑ и ↓" in ru[k]
        assert "in 0.01 mm steps with the ▲ and ▼ arrows or the ↑ and ↓ keys" in en[k]
    assert "меняют значение на 1 мм" in ru["size_custom"] and "change the value by 1 mm" in en["size_custom"]
    assert "В окне размера" in ru["size_templates"] and "In the size window" in en["size_templates"]
    assert "R, G и B" in ru["color"] and "R, G, and B" in en["color"]
    assert "в предпросмотре появится подсказка" in ru["toggles"] and "Save is unavailable" in en["toggles"]
    assert "поле рамки" in ru["lead"] and "до закрытия программы" in ru["lead"]
    assert "frame margin" in en["lead"] and "until you close the app" in en["lead"]


def test_r199_help_after_remarks_174_198():
    """Remark 199: the help names the new buttons and states of 174–198 (RU and EN)."""
    r = rows_r8()
    a_ru, a_en = r["help.batch.attention_text"][2:4]
    assert "«Показать»" not in a_ru and "Select Show " not in a_en                               # 198: renamed
    assert "Нажмите «Следующий файл», чтобы перейти к следующему такому файлу." in a_ru
    assert "Select Next file to go to the next one." in a_en
    assert "нажмите «Всё в порядке»: пометка снимется только с этого фото" in a_ru and "программа проверит фото заново" in a_ru
    assert "select Looks good: the mark is removed from this photo only" in a_en and "checks the photo again" in a_en
    log_ru, log_en = r["help.start.log_text"][2:4]
    assert "«Показать журнал» в ⋯ › «О программе»" in log_ru and "Show log in ⋯ › About" in log_en    # 196
    assert "%APPDATA%\\Signature Extractor" in log_ru and "%APPDATA%\\Signature Extractor" in log_en  # 177
    set_ru, set_en = r["help.start.settings_text"][2:4]
    assert "«Закройте другие окна программы»" in set_ru and "«Повторить»" in set_ru                 # 176
    assert "close the other app windows" in set_en and "Try again" in set_en
    assert "«Лицензии сторонних компонентов»" in set_ru and "Third-party licenses" in set_en         # 178
    add_ru, add_en = r["help.prep.add_text"][2:4]
    assert "фото из вложенных папок тоже добавляются" in add_ru and "photos in subfolders are included too" in add_en
    for k in ("import.no_photos", "import.folder_failed", "import.folder_denied"):                  # 175, 193
        assert f"«{r[k][2]}»" in add_ru and r[k][3] in add_en, k
    png_ru, png_en = r["help.formats.png_limit"][2:4]
    assert png_ru.startswith("Ограничение: при сильном увеличении PNG теряет чёткость.")            # 174
    assert "не больше 150 Мп" in png_ru and "300 DPI" in png_ru and "up to 150 MP" in png_en
    tg_ru, tg_en = r["help.formats.toggles"][2:4]
    assert "какие файлы уже сохранены, а какие нет" in tg_ru and "saved and those that weren't" in tg_en   # 191
    assert "контрастному цвету, выбранному в параметрах Windows" in set_ru and "accent color chosen in Windows Settings" in set_en   # 200
