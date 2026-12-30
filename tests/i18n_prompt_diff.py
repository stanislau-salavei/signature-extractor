"""Approved differences between the project table and the prompt table (docs/prompt_v2/i18n/strings_ru_en.csv,
a copy of /workspace/prompt/v2 — remark 91).

Since remarks 77–85 (2026-11-19) the prompt table is no longer edited: the project CSV keeps every other row
exactly as in the prompt copy, and only these rows differ (listed in NOTES.md, «Remarks 77–85», «86–89», «90–91»); remark 123 adds the rotate rows."""
import csv
import io
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# remark 91: the prompt copy in the repository first, the author's local copy as a fallback
# (SE_PROMPT_FALLBACK / SE_R48_DIR / SE_PRIVATE_DIR point elsewhere, e.g. to check a clone without private data)
PROMPT_DIR = next((d for d in (ROOT / "docs" / "prompt_v2", Path(os.environ.get("SE_PROMPT_FALLBACK", "/workspace/prompt/v2")))
                   if d.exists()), ROOT / "docs" / "prompt_v2")
PROMPT_CSV = PROMPT_DIR / "i18n" / "strings_ru_en.csv"
# remark 91: real photos stay on the author's machine; the tests that need them skip without them
R48 = Path(os.environ.get("SE_R48_DIR", "/workspace/rewrite/r48_try"))
PRIVATE = Path(os.environ.get("SE_PRIVATE_DIR", "/workspace/private_test_data"))

# text changed: 78 (no AI), 77 (one photo — the bar under the image), 85 (no final period),
# 88 (no graphics card / DirectX 12 in the issue form), 89 (the reason inside the yellow card), 123 (rotation)
CHANGED = {
    "import.tip_background": "78", "process.meta.frame_large": "78, 85", "batch.reason_not_found": "78",
    "help.process.frame4": "78", "help.prep.paper_text": "78",
    "help.batch.all_text": "78, 123", "dialog.reset.body": "85",
    "dialog.apply_all.body": "85", "issue.body": "88", "help.start.how2": "123", "help.process.frame3": "123",
    "help.formats.size_15x5": "154",          # the default «Поле рамки» is 0,1 mm
    # (164) help after remarks 154–164: ▲/▼ and ↑/↓ steps, the default margin and thicknesses, no format chosen,
    # screen-3 choices kept until the app is closed
    "help.formats.png_margin": "164", "help.formats.dxf_text": "164", "help.formats.svg_thickness": "164",
    "help.formats.size_custom": "164", "help.formats.size_templates": "164", "help.formats.color": "164",
    "help.formats.lead": "164",
    # (165) «в миллиметрах» → «в мм» in the grey lines under the number fields
    "settings.margin.desc": "165", "settings.dxf_line.desc": "165", "export.dxf.line.desc": "165",
    "export.svg.line.desc": "165",
    "help.batch.lead": "175",                 # photos in subfolders are included
    # (199) help after remarks 174–198: «Следующий файл» / «Всё в порядке», «Показать журнал» in «О программе»,
    # licences, the other-window update, folder errors, the PNG pixel limit, a partly failed save
    "help.batch.attention_text": "77, 89, 199", "help.start.settings_text": "78, 199", "help.prep.add_text": "199",
    "help.formats.png_limit": "199", "help.formats.toggles": "164, 199",
}
# rows added (123): the rotate buttons on screen 2 and their help card; (124): release notes in dialog 32;
# (127–131): see below
ADDED = {
    "process.tool.rotate_left", "process.tool.rotate_right", "help.process.rotate_title", "help.process.rotate",
    "help.process.rotate_exif", "help.process.rotate_undo",
    "update.current", "update.changes_title", "update.all_changes",
    # (127) closing with unsaved signatures; (128) the settings file was damaged
    "dialog.close.title", "dialog.close.body", "settings_reset.title", "settings_reset.body",
    # (131) the reason in the open / save error windows
    "errors.process.body", "errors.save.busy", "errors.save.no_space", "errors.save.no_access",
    # (129) the update is not signed with the key of the app
    "update.not_genuine.title", "update.not_genuine.body",
    # (141) the title of the processing-failed window
    "errors.process.title",
    # (143) a photo above 500 megapixels
    "errors.too_many_pixels.body",
    # (151) «Показать журнал» in the processing-failed window and its help card
    "common.show_log", "help.start.log", "help.start.log_text",
    # (162) the preview with no format chosen
    "export.preview.no_format",
    # (175) a folder without photos
    "import.no_photos",
    # (191) which files of a failed save were written anyway
    "errors.save.partial",
    # (176) the update waits while the app is open in another window
    "update.other_window.title", "update.other_window.body",
    # (174) the PNG pixel limit
    "export.png.too_large_tag", "export.png.too_large.title", "export.png.too_large.body",
    "export.png.too_large.lower", "export.png.too_large.body_size",
    # (178) third-party licences in «О программе»
    "about.third_party",
    # (193) the busy page while a folder is listed; a folder that cannot be opened
    "import.scan_title", "import.scan_sub", "import.folder_denied", "import.folder_failed",
    # (198) «Всё в порядке» and «Следующий файл» in the yellow card
    "batch.doubt_ok", "batch.next_file",
}
# rows whose note only changed (126): «Яркий синий» is the default colour instead of «Синий»
NOTE_CHANGED = {"color.blue", "color.bright_blue"}
# rows removed (78): the AI and GPU switches, the AI help card, dialog 30 (replaced by the card of remark 74)
REMOVED = {
    "process.ai", "process.ai_desc", "settings.ai_default", "settings.ai_default.desc", "settings.gpu",
    "settings.gpu.desc", "settings.gpu.unsupported", "help.process.ai", "errors.no_signature.title",
    "errors.no_signature.body",
    "batch.attention_hint",          # remark 90: no second line «Поправьте их…» in the batch card
}


def _rows(path: Path):
    raw = path.read_bytes()
    return raw, list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def assert_matches_prompt(csv_path: Path, prompt_path: Path = PROMPT_CSV) -> None:
    raw_a, a = _rows(csv_path)
    raw_p, p = _rows(prompt_path)
    assert raw_a.startswith(b"\xef\xbb\xbf") == raw_p.startswith(b"\xef\xbb\xbf")
    assert raw_a.count(b"\r\n") == len(a) and b"\n" not in raw_a.replace(b"\r\n", b"")      # CRLF as in the prompt
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(a)
    assert raw_a.decode("utf-8-sig") == out.getvalue()                                  # same quoting
    assert a[0] == p[0]
    ids_a = [r[0] for r in a]
    ids_p = [r[0] for r in p]
    assert set(ids_p) - set(ids_a) == REMOVED and set(ids_a) - set(ids_p) == ADDED
    assert [i for i in ids_a if i not in ADDED] == [i for i in ids_p if i not in REMOVED]   # same order
    pa = {r[0]: r for r in p}
    for r in a:
        if r[0] in ADDED:
            continue
        if r[0] in CHANGED:
            assert r[:2] == pa[r[0]][:2] and r[2:4] != pa[r[0]][2:4], r[0]
        elif r[0] in NOTE_CHANGED:
            assert r[:4] == pa[r[0]][:4] and r[4] != pa[r[0]][4], r[0]
        else:
            assert r == pa[r[0]], r[0]
