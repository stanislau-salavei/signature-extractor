"""Remarks 175 / 183: a folder is opened with its subfolders, listed in the background worker; a folder without
photos says so on screen 1.  Synthetic images only."""
import threading

import pytest
from PIL import Image, ImageDraw

from core import image_io as IO
from tests.ui_helpers import current_dialog, fresh_app, pump

PAPER, BLUE = (236, 232, 222), (30, 50, 150)


def _sheet(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (600, 400), PAPER)
    ImageDraw.Draw(im).line([(80 + 40 * k, 200 + (40 if k % 2 else -40)) for k in range(8)], fill=BLUE, width=7)
    im.save(path, dpi=(300, 300))
    return path


def test_r175_scan_includes_subfolders_in_name_order(tmp_path):
    for rel in ("b.png", "A.jpg", "sub2/z.png", "sub1/deep/y.png", "sub1/x.png", ".hidden/h.png", "sub1/.h.png"):
        _sheet(tmp_path / rel)
    (tmp_path / "sub1" / "notes.txt").write_text("x")
    scan = IO.scan_inputs([tmp_path])
    rel = [p.relative_to(tmp_path).as_posix() for p in scan.photos]
    assert rel == ["A.jpg", "b.png", "sub1/x.png", "sub1/deep/y.png", "sub2/z.png"]
    assert [p.name for p in scan.skipped_other] == ["notes.txt"]


def test_r175_empty_and_nested_only_folders(tmp_path):
    (tmp_path / "empty").mkdir()
    assert IO.scan_inputs([tmp_path / "empty"]).photos == []
    _sheet(tmp_path / "nested" / "2026" / "12" / "s.png")
    assert [p.name for p in IO.scan_inputs([tmp_path / "nested"]).photos] == ["s.png"]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    with fresh_app(tmp_path_factory.mktemp("r175")) as a:
        yield a


def _home(app):
    while current_dialog() is not None:
        current_dialog().close()
    app.go_home()
    pump(app, 30)


def test_r175_folder_without_photos_says_so(app, tmp_path):
    _home(app)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "readme.txt").write_text("x")
    (tmp_path / "docs" / "sub").mkdir()
    for folder in (tmp_path / "docs", tmp_path / "docs" / "sub"):
        app.open_paths([folder])
        assert pump(app, until=lambda: app.page == "import" and app.import_page.error_text, timeout=10)
        assert app.import_page.error_text == "В этой папке нет фото"
        assert current_dialog() is None
        app.import_page.clear_error()


def test_r175_photos_in_subfolders_open_as_a_batch(app, tmp_path):
    _home(app)
    _sheet(tmp_path / "2026" / "one.png")
    _sheet(tmp_path / "2026" / "dec" / "two.png")
    app.open_paths([tmp_path])
    assert pump(app, until=lambda: app.page == "process" and app.batch is not None and app.job is not None
                and app.job.result is not None, timeout=25)
    assert [j.name for j in app.batch.items] == ["one.png", "two.png"]


def test_r183_folder_is_listed_in_the_worker_with_the_busy_page(app, tmp_path, monkeypatch):
    _home(app)
    _sheet(tmp_path / "p.png")
    gate, seen = threading.Event(), []
    real = IO.scan_inputs

    def slow(paths):
        seen.append(threading.current_thread().name)
        gate.wait(5)
        return real(paths)
    monkeypatch.setattr("core.processing.scan_inputs", slow)
    app.open_paths([tmp_path])
    assert app.page == "busy"                 # at once: the window is not blocked by the listing
    pump(app, 100)
    assert app.page == "busy" and seen == ["export-worker"]
    gate.set()
    assert pump(app, until=lambda: app.page == "process" and app.batch is not None, timeout=25)
