"""core/release_notes.py: the language-marked release notes shown in the update window."""
from __future__ import annotations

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


def test_r152_notes_for_the_current_version_exist():
    """Remark 152: a tag that can't be deleted or moved (rulesets, remark 145) must never be pushed without its
    notes — develop turns red as soon as core/version.py names a version without docs/release_notes/v<ver>.md
    carrying both language blocks with a change list (the draft-release job would fail on the tag)."""
    from core.version import RELEASE_TAG, VERSION
    f = ROOT / "docs" / "release_notes" / f"{RELEASE_TAG}.md"
    assert f.is_file(), f"write {f.relative_to(ROOT)} for version {VERSION} before tagging (docs/RELEASING.md § 2)"
    text = f.read_text(encoding="utf-8")
    assert len(RN.MARKER.findall(text)) == 2, "both <!-- lang:ru --> and <!-- lang:en --> markers"
    assert "**Что изменилось**" in text and "**What's changed**" in text
    assert RN.changes(text, "ru") and RN.changes(text, "en"), f.name
    assert "SHA-256 (SignatureExtractor" not in text   # CI appends the checksum line
