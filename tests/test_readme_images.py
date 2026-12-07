"""README screenshots: both languages show the same set of real app screenshots."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMG = re.compile(r'src="(docs/images/[^"]+)"')


def _images(name):
    return IMG.findall((ROOT / name).read_text(encoding="utf-8"))


def test_readme_images_exist():
    for name in ("README.md", "README.ru.md"):
        for src in _images(name):
            assert (ROOT / src).is_file(), f"{name}: {src} is missing"


def test_ru_readme_mirrors_en_screenshots():
    en = [s.replace("_en.png", "_LANG.png") for s in _images("README.md")]
    ru = [s.replace("_ru.png", "_LANG.png") for s in _images("README.ru.md")]
    assert ru == en
    text = (ROOT / "README.ru.md").read_text(encoding="utf-8")
    assert "## Скриншоты" in text
    assert "docs/images/settings_ru.png" in text
