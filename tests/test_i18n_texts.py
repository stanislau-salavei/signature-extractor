"""The RU / EN table: approved rows and texts, removed keys, the copy in docs/prompt_v2."""
from __future__ import annotations

import csv
import filecmp
import os
import re
from pathlib import Path

import pytest

from core import batch as B
from core import processing as P
from core.i18n import I18n
from tests import i18n_prompt_diff as D
from tests.i18n_prompt_diff import assert_matches_prompt
from tests.i18n_prompt_diff import PROMPT_CSV


ROOT = Path(__file__).resolve().parents[1]


def rows():
    with open(ROOT / "i18n" / "strings_ru_en.csv", encoding="utf-8-sig", newline="") as f:
        return {r[0]: r for r in csv.reader(f)}


# ------------------------------------------------------------------ i18n and help
def test_texts_ru_en():
    r = rows()
    assert r["process.tool.rotate_left"][2:4] == ["Повернуть против часовой стрелки (Ctrl+Shift+R)",
                                                 "Rotate counterclockwise (Ctrl+Shift+R)"]
    assert r["process.tool.rotate_right"][2:4] == ["Повернуть по часовой стрелке (Ctrl+R)", "Rotate clockwise (Ctrl+R)"]
    assert r["help.process.rotate_title"][2:4] == ["Поворот фото", "Rotate photo"]
    assert "Ctrl+Shift+R (против часовой стрелки) и Ctrl+R (по часовой стрелке)" in r["help.process.rotate"][2]
    assert "файлы сохраняются уже повёрнутыми" in r["help.process.rotate"][2]
    assert "(EXIF)" in r["help.process.rotate_exif"][2] and "(EXIF)" in r["help.process.rotate_exif"][3]
    assert "Ctrl+Z" in r["help.process.rotate_undo"][2] and "«Сбросить к авто»" in r["help.process.rotate_undo"][2]
    assert r["help.process.frame3"][2].endswith("и исходное положение фото.")
    assert "Рамка обрезки, ластик и поворот не меняются." in r["help.batch.all_text"][2]
    assert "rotate the photo" in r["help.start.how2"][3]
    for f, s in (("README.md", "rotate the photo"), ("README.ru.md", "поверните фото")):
        assert s in (ROOT / f).read_text(encoding="utf-8")


def test_i18n_rows():
    from core.i18n import I18n
    csv = ROOT / "i18n" / "strings_ru_en.csv"
    ru, en = I18n(csv, "ru"), I18n(csv, "en")
    assert ru.t("update.current", current="1.0.1") == "(у вас 1.0.1)"
    assert en.t("update.current", current="1.0.1") == "(you have 1.0.1)"
    assert (ru.t("update.changes_title"), en.t("update.changes_title")) == ("Что изменилось", "What's changed")
    assert (ru.t("update.all_changes"), en.t("update.all_changes")) == ("Все изменения на GitHub", "All changes on GitHub")
    assert (ROOT / "assets" / "icons" / "open_external.png").exists()


CSV = ROOT / "i18n" / "strings_ru_en.csv"


def rows_r10():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def _ai_free(s: str) -> bool:
    s = s.replace("AutoCAD", "")
    return "AI" not in s and "ИИ" not in s and "нейросет" not in s.lower() and "видеокарт" not in s.lower()


# ================================================================== 78: no AI
def test_r78_no_ai_in_any_text():
    for k, r in rows_r10().items():
        if k == "id":                           # remark 88: the issue form no longer names the graphics card
            continue
        assert _ai_free(r[2]) and _ai_free(r[3]), k


def test_r78_not_found_advice_is_frame_and_eraser():
    r = rows_r10()
    assert r["batch.reason_not_found"][2:4] == ["Не удалось найти подпись — выделите её рамкой или уберите лишнее ластиком",
                                                "Couldn't find a signature. Select it with the crop frame or remove extras with the eraser"]
    assert r["import.tip_background"][2] == "Сложный фон — уберите лишнее ластиком или рамкой"
    for k in ("process.ai", "process.ai_desc", "settings.ai_default", "settings.gpu", "settings.gpu.unsupported",
              "help.process.ai", "errors.no_signature.title", "errors.no_signature.body"):
        assert k not in r, k


# ================================================================== 85: no final period
def test_r85_no_final_period():
    r = rows_r10()
    for k in ("dialog.reset.body", "dialog.apply_all.body", "process.meta.frame_large"):
        for s in (r[k][2], *r[k][3].split(" | ")):
            assert not s.rstrip().endswith("."), (k, s)
    assert r["dialog.reset.body"][2] == "Все параметры вернутся к значениям по умолчанию. Свои шаблоны размеров и цвета сохранятся"
    assert r["process.meta.frame_large"][3] == "If the frame covers more than half the page, make it smaller or remove extras with the eraser"


def rows_r12():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ================================================================== 90
def test_r90_hint_row_and_code_removed():
    assert "batch.attention_hint" not in rows_r12()
    assert "batch.attention_hint" in D.REMOVED


# ================================================================== 91
def test_r91_prompt_copy_in_the_repository():
    docs = ROOT / "docs" / "prompt_v2"
    for name in ("final_prompt_ru.md", "CHANGES.md", "README.md", "i18n/strings_ru_en.csv", "i18n/strings_ru_en.xlsx",
                 *(f"stage_{i}.md" if i else "stage_0_common.md" for i in range(7))):
        assert (docs / name).exists(), name
    assert D.PROMPT_DIR == docs and D.PROMPT_CSV == docs / "i18n" / "strings_ru_en.csv"
    local = Path(os.environ.get("SE_PROMPT_FALLBACK", "/workspace/prompt/v2"))
    if local.exists():                                                  # the copy is not edited …
        for p in local.rglob("*"):
            if p.is_file() and p.name != "strings_ru_en.csv":
                assert filecmp.cmp(p, docs / p.relative_to(local), shallow=False), p
        # … except remark 110 (1.0.1): three unused example rows removed, the note of color.name_placeholder fixed
        gone = (b"export.path_example,", b"color.example_purple,", b"color.example_burgundy,")
        src = [line for line in (local / "i18n" / "strings_ru_en.csv").read_bytes().split(b"\n") if not line.startswith(gone)]
        src = b"\n".join(src).replace(b"Placeholder; the example name must match color.example_purple.",
                                      b"Placeholder with an example colour name.")
        assert (docs / "i18n" / "strings_ru_en.csv").read_bytes() == src
    D.assert_matches_prompt(CSV)


def rows_r3():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ------------------------------------------------------------------ 20, 21, 23: texts
def test_kompas_is_always_kompas_3d():
    text = CSV.read_text(encoding="utf-8-sig")
    assert not re.search(r"(КОМПАС|KOMPAS)(?!-3D)", text)
    r = rows_r3()
    assert r["export.dxf.desc"][2] == "Для AutoCAD и КОМПАС-3D, линии в мм"
    assert r["export.dxf.desc"][3] == "For AutoCAD and KOMPAS-3D, lines in mm"   # remark 28


def rows_r4():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ------------------------------------------------------------------ 27, 28: EN texts
def test_en_svg_mode_as_in_original():
    r = rows_r4()
    assert r["export.svg.mode.original"][2:4] == ["Как в оригинале", "As in original"]
    assert r["export.svg.mode.stroke"][3] == "Set thickness"
    assert r["help.formats.svg_thickness"][3].startswith("Thickness: As in original keeps the strokes")


def test_en_dxf_desc_short():
    r = rows_r4()
    assert r["export.dxf.desc"][3] == "For AutoCAD and KOMPAS-3D, lines in mm"
    assert len(r["export.dxf.desc"][3]) <= len("Vector for the web and graphics editors")   # SVG line fits


def rows_r5():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ================================================================== i18n
def test_i18n_rows_added():
    r = rows_r5()
    assert r["settings.svg_mode.desc"][2:4] == ["Толщина линий в SVG-файле", "Line thickness in the SVG file"]
    assert r["export.size.delete_template"][2:4] == ["Удалить шаблон", "Delete template"]
    keys = list(r)
    assert keys.index("settings.svg_mode.desc") == keys.index("settings.svg_mode") + 1
    assert keys.index("export.size.delete_template") == keys.index("export.size.save_template") + 1


def test_i18n_png_res_help_lists_new_dpi():
    r = rows_r5()
    ru, en = r["help.formats.png_res"][2:4]
    for txt in (ru, en):
        assert "300" in txt and "600" in txt and "1200" in txt and "150" not in txt
    assert "«Как в исходнике»" in ru and "As in original" in en


@pytest.mark.skipif(not PROMPT_CSV.exists(), reason="prompt table not on this machine")
def test_i18n_csv_identical_to_prompt():
    assert_matches_prompt(CSV, PROMPT_CSV)     # remarks 77–85: approved differences only


def rows_r6():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ------------------------------------------------------------------ i18n
NEW_KEYS = ["settings.reset", "settings.reset.title", "settings.reset.button", "dialog.reset.title",
            "dialog.reset.body", "batch.apply_settings_all", "dialog.apply_all.title", "dialog.apply_all.body",
            "dialog.apply_all.ok", "help.formats.name_template", "help.prep.ex_good", "help.prep.ex_good_text",
            "help.prep.ex_shadow", "help.prep.ex_glare", "help.prep.ex_tiny", "help.prep.ex_skew"]


def test_i18n_new_rows_and_texts():
    r = rows_r6()
    for k in NEW_KEYS:
        assert k in r and r[k][2] and r[k][3], k
    assert r["settings.reset"][2:4] == ["Сброс", "Reset"]
    assert r["settings.reset.title"][2] == "Восстановить параметры по умолчанию"
    assert r["settings.reset.button"][2] == "Сбросить"
    assert r["dialog.reset.title"][2] == "Сбросить настройки?"
    assert r["batch.apply_settings_all"][2:4] == ["Применить настройки ко всем", "Apply settings to all"]
    assert r["dialog.apply_all.title"][2] == "Применить настройки ко всем?"
    assert r["dialog.apply_all.ok"][2] == "Применить"
    assert r["settings.name_template.desc"][2] == ("Метки: {имя}, {дата}. Например, подпись_{имя}_{дата} → "
                                                   "подпись_IMG_3051_2026-11-18.png")
    assert r["settings.name_template.desc"][3] == ("Tokens: {name}, {date}. For example, signature_{name}_{date} → "
                                                   "signature_IMG_3051_2026-11-18.png")
    assert len(r) >= 327          # stage 5 adds rows (the exact count is checked in this file)


def test_apply_all_body_plurals():
    from core.i18n import I18n
    ru, en = I18n(CSV, "ru"), I18n(CSV, "en")
    assert ru.tn("dialog.apply_all.body", 5) == ("Настройки панели этого фото будут применены к остальным 5 фото "
                                                 "пакета. Рамка обрезки и ластик не изменятся")   # remark 85: no period
    assert "the other photo " in en.tn("dialog.apply_all.body", 1) and "other 5 photos " in en.tn("dialog.apply_all.body", 5)


@pytest.mark.skipif(not PROMPT_CSV.exists(), reason="prompt CSV not on this machine")
def test_csv_matches_prompt_copy():
    assert_matches_prompt(CSV, PROMPT_CSV)     # remarks 77–85: approved differences only


"""Remarks 46–58 (2026-11-18, «Вноси правки»): update «Отмена» width (46), Settings colour card (47),
«Требует внимания» for doubts (48), help texts (49), «Толщина DXF» (50), Export card order (51), blue ink
over a stamp (52), a separate flourish (53), DPI 72 (54), print / stamp next to blue ink (55, 56),
crossed strokes in the auto frame (57), swatches wrap + «Удалить цвет» on screen 3 (58)."""


def rows_r7():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ================================================================== i18n / help (47, 49, 50, 58)
def test_r46_58_i18n_rows_and_csv_identity():
    r = rows_r7()
    assert len(r) >= 340          # remark 59–71 added rows (the exact count is checked in this file)
    assert_matches_prompt(CSV, PROMPT_CSV)     # remarks 77–85: approved differences only
    assert r["settings.add_color"][2:4] == ["Добавить цвет", "Add color"]
    assert r["settings.delete_color.title"][2:4] == ["Удалить цвет «{name}»?", "Delete color “{name}”?"]
    assert r["settings.delete_color.default_note"][2] == "По умолчанию станет {name}"
    # remark 110: the mockup examples color.example_purple / color.example_burgundy / export.path_example are gone
    assert not {"color.example_burgundy", "color.example_purple", "export.path_example"} & set(r)
    assert r["settings.dxf_line"][2:4] == ["Толщина DXF", "DXF thickness"]
    assert r["settings.dxf_line.desc"][2:4] == ["Толщина линий в DXF-файле, в мм",
                                                "Line thickness in the DXF file, in mm"]
    assert r["export.color.delete"][2:4] == ["Удалить цвет", "Delete color"]


def rows_r8():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ------------------------------------------------------------------ i18n, help
def test_r59_71_i18n_rows_and_csv_identity():
    r = rows_r8()
    assert len(r) == 383          # remark 78 removed 10 rows, remark 90 one (tests/i18n_prompt_diff.py), remark 110 three,
    #                               remark 123 added 6 (rotate buttons and their help card), remark 124 three (dialog 32),
    #                               remarks 127–128 four (close and settings-reset dialogs), 131 four (error reasons), 129 two (update signature),
    #                               141 one (processing-failed title), 143 one (too many pixels),
    #                               151 three (Show log button and its help card), 162 one (no format chosen),
    #                               175 one (folder without photos), 191 one (files saved before an error),
    #                               176 two (another window open during an update), 174 five (PNG pixel limit),
    #                               178 one (third-party licences link), 193 four (folder scan busy page, folder errors),
    #                               198 two («Всё в порядке», «Следующий файл»)
    assert_matches_prompt(CSV, PROMPT_CSV)     # remarks 77–85: approved differences only
    exp = {
        "batch.doubt.pale": ("Подпись бледная — проверьте, все ли штрихи на месте", "The signature is faint — check that all strokes are there"),
        "batch.doubt.busy": ("Сложный фон — в результат могли попасть лишние элементы", "Busy background — extra elements may be included"),
        "batch.doubt.cut": ("Рамка обрезает часть подписи", "The frame cuts off part of the signature"),
        "batch.doubt.few": ("Найдено слишком мало штрихов", "Too few strokes found"),
        "batch.doubt.dense": ("Штрихи занимают почти всю рамку — возможно, захвачен фон", "Strokes fill most of the frame — background may be included"),
        "batch.doubt.stamp_ink": ("Похоже на печать или красные чернила", "Looks like a stamp or red ink"),
        "batch.doubt.several": ("На фото несколько подписей — проверьте, выбрана ли нужная", "Several signatures in the photo — check the right one is selected"),
        "batch.doubt.ink_stamp": ("Цвет чернил похож на печать — проверьте подпись", "Ink color looks like a stamp — check the signature"),
        "process.filter.exclude": ("Исключить цвет", "Exclude color"),
        "process.filter.exclude_hint": ("Щёлкните по печати или фону, чтобы их убрать", "Click the stamp or background you want to remove"),
        "process.filter.exclude_note": ("Точки этого цвета убираются из подписи", "Dots of this color are removed from the signature"),
        "process.filter.exclude_clear": ("Не исключать цвет", "Stop excluding the color"),
        "menu.start_over": ("Начать заново", "Start over"),
    }
    for k, (ru, en) in exp.items():
        assert tuple(r[k][2:4]) == (ru, en), k
    assert set(P.DOUBT_CODES) == {k.split(".")[-1] for k in r if k.startswith("batch.doubt.")}


# ================================================================== texts
@pytest.fixture(scope="module")
def ru():
    return I18n(ROOT / "i18n" / "strings_ru_en.csv", "ru")


@pytest.fixture(scope="module")
def en():
    return I18n(ROOT / "i18n" / "strings_ru_en.csv", "en")


def test_summary_plural_forms(ru, en):
    assert B.summary_text(ru, 50, 2, 100) == "50 фото × 2 формата = 100 файлов"
    assert B.summary_text(ru, 1, 1, 1) == "1 фото × 1 формат = 1 файл"
    assert B.summary_text(ru, 7, 3, 21) == "7 фото × 3 формата = 21 файл"
    assert B.summary_text(ru, 2, 5, 10) == "2 фото × 5 форматов = 10 файлов"
    assert B.summary_text(en, 50, 2, 100) == "50 photos × 2 formats = 100 files"
    assert B.summary_text(en, 1, 1, 1) == "1 photo × 1 format = 1 file"


def test_batch_plural_rows(ru, en):
    assert ru.tn("batch.attention_bar", 2) == "2 файла требуют внимания"
    assert ru.tn("batch.attention_bar", 1) == "1 файл требует внимания"
    # remark 90: batch.attention_hint («Поправьте их…») removed
    assert ru.tn("batch.saving", 100, done=46, total=100) == "Сохранено 46 из 100 файлов"
    assert ru.tn("batch.saving", 2, done=1, total=2) == "Сохранено 1 из 2 файлов"
    assert ru.tn("batch.skipped_large_title", 3) == "Пропущено 3 файла"
    assert ru.tn("batch.attention_tooltip", 2) == "Сначала решите 2 файла, требующих внимания"
    assert ru.tn("process.meta_batch", 24, forms_from="process.meta", file="IMG_1042.jpg", w="64,1", h="24,6") == \
        "IMG_1042.jpg · 24 штриха · 64,1 × 24,6 мм"
    assert ru.tn("process.meta_batch", 5, forms_from="process.meta", file="a.jpg", w="1", h="2") == \
        "a.jpg · 5 штрихов · 1 × 2 мм"
    assert en.tn("batch.saving", 100, done=46, total=100) == "Saved 46 of 100 files"
    assert en.tn("batch.attention_bar", 1) == "1 file needs attention"
    assert ru.tn("export.saved_status", 100, folder="Подписи") == "Сохранено 100 файлов в папку «Подписи»"


def rows_s5():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


def test_stage5_i18n_rows_and_csv_identity():
    r = rows_s5()
    assert len(r) >= 330            # remarks 46–58 add rows (the exact count is checked in this file)
    assert r["update.downloading"][2:4] == ["Скачивание… {percent} %", "Downloading… {percent}%"]
    assert r["update.download_failed"][2:4] == ["Не удалось скачать обновление", "Couldn't download the update"]
    assert r["issue.body"][2] == r["issue.body"][3] and "\\n" in r["issue.body"][2]
    assert_matches_prompt(CSV, PROMPT_CSV)     # remarks 77–85: approved differences only
