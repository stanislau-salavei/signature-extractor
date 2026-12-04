"""What changed in a release, for dialog 32 (remark 124, no Tk).

The notes of a GitHub release (``docs/release_notes/<tag>.md`` + the SHA-256 line added by CI) are bilingual.
``changes(text, lang)`` returns the plain-text items of the «Что изменилось» / "What's changed" section in the
UI language:

* Language blocks are found by hidden markers ``<!-- lang:ru -->`` / ``<!-- lang:en -->`` (GitHub does not show
  them).  A block runs from its marker to the next marker.
* Older notes without markers (v1.0, v1.0.1): the text is split on ``---`` lines, Russian first, English second.
* In the block, the section starts at a heading line «Что изменилось» / "What's changed" (bold ``**…**`` or a
  ``#`` heading) and ends at the next heading, rule or marker, or at a plain paragraph after the list.
* Items are the list lines of the section (continuation lines are joined); markdown is stripped and lines with
  a SHA-256 are dropped, so the installation section and the checksum never reach the dialog.

Nothing found → ``[]`` and the dialog shows only the link to the release page; the other language is never
used instead."""
from __future__ import annotations

import re
from typing import List, Optional

MARKER = re.compile(r"<!--\s*lang\s*:\s*([A-Za-z-]+)\s*-->", re.I)
RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
HEADINGS = {
    "ru": ("что изменилось",),
    "en": ("what's changed", "what’s changed", "whats changed"),
}
_HEADING_LINE = re.compile(r"^\s{0,3}(?:#{1,6}\s+(?P<h>.+?)\s*#*\s*|\*\*(?P<b>[^*]+?)\*\*\s*:?|__(?P<u>[^_]+?)__\s*:?)\s*$")
_ITEM = re.compile(r"^\s{0,3}(?:[-*+]|\d{1,3}[.)])\s+(?P<t>.*)$")
_HEX64 = re.compile(r"\b[0-9a-fA-F]{64}\b")
MAX_ITEMS = 40
MAX_CHARS = 400


def _blocks(text: str) -> dict:
    """{lang: block text} — by markers, else by ``---`` (RU first, EN second)."""
    marks = list(MARKER.finditer(text))
    if marks:
        out = {}
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            out.setdefault(m.group(1).lower().split("-")[0], text[m.end():end])
        return out
    parts, cur = [], []
    for line in text.split("\n"):
        if RULE.match(line):
            parts.append("\n".join(cur))
            cur = []
        else:
            cur.append(line)
    parts.append("\n".join(cur))
    parts = [p for p in parts if p.strip()]
    return {lang: p for lang, p in zip(("ru", "en"), parts, strict=False)}


def _heading(line: str) -> Optional[str]:
    m = _HEADING_LINE.match(line)
    if not m:
        return None
    h = m.group("h") or m.group("b") or m.group("u") or ""
    return strip_markdown(h).rstrip(":").strip().lower()


def strip_markdown(s: str) -> str:
    """Inline markdown and HTML → plain text («**Отмена**» → «Отмена», ``[t](url)`` → t, `` `x` `` → x)."""
    s = re.sub(r"<!--.*?-->", "", s)
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", "", s)               # images
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)              # links
    s = re.sub(r"<(https?://[^>]+)>", r"\1", s)                 # autolinks
    s = re.sub(r"</?[A-Za-z][^>]*>", "", s)                     # html tags
    s = re.sub(r"`+([^`]*)`+", r"\1", s)                        # code
    s = re.sub(r"(\*\*|__)(.+?)\1", r"\2", s)                   # bold
    s = re.sub(r"(?<![\w*])\*(?!\s)([^*]+?)(?<!\s)\*(?![\w*])", r"\1", s)   # *italic* (not snake_case _x_)
    s = re.sub(r"~~(.+?)~~", r"\1", s)
    s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!>~|])", r"\1", s)       # escapes
    return re.sub(r"\s+", " ", s).strip()


def changes(text: str, lang: str) -> List[str]:
    """Items of the changes section in ``lang`` ("ru" / "en"); [] if there is none."""
    if not text or not isinstance(text, str):
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lang = (lang or "").lower().split("-")[0]
    block = _blocks(text).get(lang)
    want = HEADINGS.get(lang)
    if not block or not want:
        return []
    items: List[str] = []
    inside = False
    for line in block.split("\n"):
        h = _heading(line)
        if not inside:
            inside = h in want
            continue
        if h is not None or RULE.match(line) or MARKER.search(line):
            break
        if not line.strip():
            continue
        m = _ITEM.match(line)
        if m:
            items.append(m.group("t"))
        elif items and line[:1] in (" ", "\t"):
            items[-1] += " " + line.strip()         # continuation of the item above
        elif items:
            break                                   # a plain paragraph after the list ends the section
    out = []
    for it in items:
        t = strip_markdown(it)
        if not t or _HEX64.search(t) or "sha-256" in t.lower():
            continue
        out.append(t if len(t) <= MAX_CHARS else t[:MAX_CHARS - 1].rstrip() + "…")
    return out[:MAX_ITEMS]
