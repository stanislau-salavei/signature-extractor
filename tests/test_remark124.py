"""Remark 124: dialog 32 shows what changed in the new release (core/release_notes.py, ui/dialogs/update.py).

Mockups /workspace/mockups/update_notes/32n_update_notes*.png; metrics /workspace/feedback/r124/SPEC.md.
The published bodies of v1.0 and v1.0.1 (``gh release view … --json body``) are in tests/fixtures/release_notes."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core import release_notes as RN
from core import updater as U
from core.version import REPO_URL

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "release_notes"

MARKED = """<!-- lang:ru -->
## Извлечение подписи 1.0.2

Вступление.

**Что изменилось**
- Кнопки поворота фото на 90° (`Ctrl+R`, `Ctrl+Shift+R`).
- В справке — новый раздел **«Поворот фото»**, см. [справку](https://example.com/help).
* Длинный пункт,
  который продолжается на следующей строке.

**Установка**
- Скачайте `SignatureExtractor-1.0.2-setup.exe` ниже.

---

<!-- lang:en -->
## Signature Extractor 1.0.2

**What's changed**
- Rotate buttons (_Ctrl+R_ keeps underscores: setup_file_name).
- *Italic* and __bold__ text.

**Installation**
- Download it.

SHA-256 (SignatureExtractor-1.0.2-setup.exe): `""" + "ab" * 32 + "`\n"


# ------------------------------------------------------------------ parser
def test_markers_pick_the_ui_language_and_strip_markdown():
    assert RN.changes(MARKED, "ru") == [
        "Кнопки поворота фото на 90° (Ctrl+R, Ctrl+Shift+R).",
        "В справке — новый раздел «Поворот фото», см. справку.",
        "Длинный пункт, который продолжается на следующей строке.",
    ]
    assert RN.changes(MARKED, "en") == [
        "Rotate buttons (_Ctrl+R_ keeps underscores: setup_file_name).",
        "Italic and bold text.",
    ]


def test_markers_in_any_order_and_crlf():
    swapped = MARKED.split("---")[1] + "\n---\n" + MARKED.split("---")[0]
    assert RN.changes(swapped, "ru")[0].startswith("Кнопки поворота")
    assert RN.changes(swapped, "en")[0].startswith("Rotate buttons")
    assert RN.changes(MARKED.replace("\n", "\r\n"), "en") == RN.changes(MARKED, "en")


def test_install_section_and_sha_line_are_never_shown():
    for lang in ("ru", "en"):
        items = RN.changes(MARKED, lang)
        text = " ".join(items)
        assert "setup.exe" not in text and "Скачайте" not in text and "Download" not in text
        assert not re.search(r"[0-9a-f]{64}", text)
    # a SHA line inside the list is dropped too
    sneaky = "<!-- lang:en -->\n**What's changed**\n- Fix.\n- SHA-256: `" + "c" * 64 + "`\n"
    assert RN.changes(sneaky, "en") == ["Fix."]


def test_no_other_language_fallback():
    only_ru = MARKED.split("---")[0]
    assert RN.changes(only_ru, "ru")
    assert RN.changes(only_ru, "en") == []


def test_dash_fallback_for_old_notes_ru_first():
    old = MARKED.replace("<!-- lang:ru -->\n", "").replace("<!-- lang:en -->\n", "")
    assert RN.changes(old, "ru") == RN.changes(MARKED, "ru")
    assert RN.changes(old, "en") == RN.changes(MARKED, "en")


@pytest.mark.parametrize("body", ["", None, "garbage", "- a\n- b", "**Что изменилось**\n\nтекст без списка",
                                  "<!-- lang:ru -->", "---\n---\n", "**Что изменилось**", "\x00\x01 ##"])
def test_empty_or_garbage_gives_nothing(body):
    assert RN.changes(body, "ru") == [] and RN.changes(body, "en") == []


def test_published_v1_0_has_no_changes_section():
    body = (FIX / "v1.0_published.md").read_text(encoding="utf-8")
    assert "**Что умеет**" in body
    assert RN.changes(body, "ru") == [] and RN.changes(body, "en") == []     # → link only


def test_published_v1_0_1_both_languages():
    body = (FIX / "v1.0.1_published.md").read_text(encoding="utf-8")
    ru, en = RN.changes(body, "ru"), RN.changes(body, "en")
    assert len(ru) == len(en) == 7
    assert ru[0].startswith("Установщик стал меньше: 46,0 МБ") and en[0].startswith("Smaller installer: 46.0 MB")
    assert ru[-1] == "В самой программе видимых изменений нет, кроме номера версии."
    assert all("`" not in s and "**" not in s and "SHA" not in s for s in ru + en)
    assert not any(re.search(r"[A-Za-z]", s) and "Signature Extractor" not in s for s in ru)   # RU only


def test_template_and_future_notes_have_markers():
    tpl = (ROOT / "docs" / "release_notes" / "TEMPLATE.md").read_text(encoding="utf-8")
    assert len(RN.MARKER.findall(tpl)) == 2
    assert RN.changes(tpl, "ru") == ["Первое изменение.", "Второе изменение."]
    assert RN.changes(tpl, "en") == ["First change.", "Second change."]
    for f in sorted((ROOT / "docs" / "release_notes").glob("v*.md")):
        if U.parse_version(f.stem) <= U.parse_version("1.0.1"):
            continue                                   # published before remark 124
        text = f.read_text(encoding="utf-8")
        assert RN.changes(text, "ru") and RN.changes(text, "en"), f.name


def test_release_page_url():
    data = {"tag_name": "v1.0.2", "body": MARKED, "assets": [],
            "html_url": "https://github.com/someone/test-repo/releases/tag/v1.0.2"}
    assert U.parse_release(data).page == data["html_url"]
    data.pop("html_url")
    assert U.parse_release(data).page == f"{REPO_URL}/releases/tag/v1.0.2"
    data["html_url"] = "javascript:alert(1)"
    assert U.parse_release(data).page == f"{REPO_URL}/releases/tag/v1.0.2"


def test_i18n_rows():
    from core.i18n import I18n
    csv = ROOT / "i18n" / "strings_ru_en.csv"
    ru, en = I18n(csv, "ru"), I18n(csv, "en")
    assert ru.t("update.current", current="1.0.1") == "(у вас 1.0.1)"
    assert en.t("update.current", current="1.0.1") == "(you have 1.0.1)"
    assert (ru.t("update.changes_title"), en.t("update.changes_title")) == ("Что изменилось", "What's changed")
    assert (ru.t("update.all_changes"), en.t("update.all_changes")) == ("Все изменения на GitHub", "All changes on GitHub")
    assert (ROOT / "assets" / "icons" / "open_external.png").exists()


# ------------------------------------------------------------------ dialog (Tk)
from tests.test_stage5 import app, pump  # noqa: E402,F401  (module-scoped app fixture, RU light)

LONG = MARKED.replace("* Длинный пункт,", "\n".join(f"- Пункт номер {i} с текстом средней длины." for i in range(8))
                      + "\n* Длинный пункт,")


def _show(app, body, page="https://github.com/x/y/releases/tag/v1.0.2"):
    from ui.widgets.overlay import Popup
    Popup.close_current()
    rel = U.Release("1.0.2", "https://x/i.exe", "SignatureExtractor-1.0.2-setup.exe", None, body, page)
    up = app.updates
    opened = []
    app_open = app.open_url
    app.open_url = opened.append
    try:
        dlg = up.show(rel)
    finally:
        app.open_url = app_open
    dlg.on_link = opened.append
    pump(app, 40)
    return dlg, opened


def _texts(box):
    return [box.itemcget(i, "text") for i in box.find_all() if box.type(i) == "text"]


def test_dialog_normal_state(app):
    from ui.dialogs.update import NOTES_MAX_H, WIDTH
    from ui.widgets.controls import Button
    dlg, opened = _show(app, MARKED)
    assert dlg.pw == WIDTH == 480
    assert [b[0] for b in dlg.buttons_spec] == ["Скачать", "Позже"]
    assert [w.kind for w in dlg.widgets if isinstance(w, Button)] == ["primary", "secondary"]
    runs = [r for ln in dlg.lines for r in ln]
    assert runs[0][1] == "normal" and "Версия 1.0.2 готова к установке" in runs[0][0]
    assert runs[-1] == (" (у вас 1.0.1)".replace("1.0.1", app.VERSION_STR), "muted")
    body = dlg.widgets[0]
    assert "Что изменилось" in _texts(body)
    nb = dlg.notes_box
    assert nb is not None and not dlg.notes_scroll and nb.lh == dlg.notes_content_h < NOTES_MAX_H
    assert dlg.notes == RN.changes(MARKED, "ru")
    # spec: list 8 px under the heading, link 14 px under the list, body padding 20 → footer
    assert abs((nb.ly - dlg.py) - 130.5) < 0.6
    assert abs((dlg.link.ly - (nb.ly + nb.lh)) - 14) < 0.1
    assert abs((dlg.py + 1 + dlg._body_h()) - (dlg.link.ly + dlg.link.lh + 20)) < 0.1
    # the link opens the release page, the dialog stays open
    dlg.link.command()
    assert opened == ["https://github.com/x/y/releases/tag/v1.0.2"] and not dlg.closed
    dlg.escape()                                     # Esc = «Позже»
    assert dlg.closed


def test_dialog_long_list_scrolls(app):
    from ui.dialogs.update import NOTES_MAX_H
    dlg, _ = _show(app, LONG)
    nb = dlg.notes_box
    assert dlg.notes_scroll and nb.lh == NOTES_MAX_H and dlg.notes_content_h > NOTES_MAX_H
    assert nb.scroll == 0
    nb.wheel_handler(-120)
    assert nb.scroll == 48
    nb.wheel_handler(-120 * 100)
    assert nb.scroll == pytest.approx(dlg.notes_content_h - NOTES_MAX_H)
    nb.wheel_handler(120 * 100)
    assert nb.scroll == 0
    # the wheel reaches the list through the global dispatcher while the dialog is open
    from ui.widgets.scroll import ScrollArea
    assert str(app.root) in ScrollArea._global_bound
    dlg.close()


def test_dialog_fallback_link_only(app):
    for body in ("", "garbage", (FIX / "v1.0_published.md").read_text(encoding="utf-8")):
        dlg, opened = _show(app, body)
        assert dlg.notes_box is None and dlg.link is not None
        assert "Что изменилось" not in _texts(dlg.widgets[0])
        assert abs((dlg.link.ly - dlg.py) - 100.3) < 0.6        # 14 px under the version line
        dlg.link.command()
        assert opened and not dlg.closed
        dlg.close()


def test_dialog_downloading_hides_notes_and_link(app):
    dlg, _ = _show(app, MARKED)
    dlg.on_download = lambda: None                   # no network
    dlg._activate(0)
    pump(app, 30)
    assert dlg.downloading and dlg.notes_box is None and dlg.link is None
    assert "Что изменилось" not in _texts(dlg.widgets[0])
    assert [b[0] for b in dlg.buttons_spec] == ["Отмена"]
    dlg.set_progress(42, 100)
    assert "Скачивание… 42 %" in "".join(s for ln in dlg.lines for s, _ in ln)
    dlg.close()


def test_dialog_english(app):
    from core.i18n import I18n
    old = app.i18n
    app.i18n = I18n(ROOT / "i18n" / "strings_ru_en.csv", "en")
    try:
        dlg, _ = _show(app, MARKED)
        assert dlg.notes == RN.changes(MARKED, "en")
        assert "What's changed" in _texts(dlg.widgets[0])
        assert dlg.lines[-1][-1] == (f" (you have {app.VERSION_STR})", "muted")
        dlg.close()
    finally:
        app.i18n = old
