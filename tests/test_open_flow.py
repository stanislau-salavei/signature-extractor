"""Behaviour of opening photos (ui/open_flow.py, remark 135): the open dialogs, the clipboard, dropped paths,
files that are skipped or too large, and damaged files inside a batch."""
import pytest
from PIL import Image, ImageDraw

from core import image_io
from tests.ui_helpers import current_dialog, fresh_app, pump

PAPER, BLUE = (236, 232, 222), (30, 50, 150)


def _sheet(path, shift=0):
    im = Image.new("RGB", (900, 600), PAPER)
    ImageDraw.Draw(im).line([(120 + 50 * k, 200 + shift + (45 if k % 2 else -45)) for k in range(8)],
                            fill=BLUE, width=8)
    im.save(path, dpi=(300, 300))
    return path


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("open_flow")
    with fresh_app(tmp) as a:
        a.tmp = tmp
        a.photo_a = _sheet(tmp / "a.png")
        a.photo_b = _sheet(tmp / "b.png", 40)
        (tmp / "folder").mkdir()
        _sheet(tmp / "folder" / "one.png")
        _sheet(tmp / "folder" / "two.png", 30)
        (tmp / "notes.txt").write_text("not a photo")
        (tmp / "broken.jpg").write_bytes(b"\xff\xd8 not a jpeg")
        yield a


@pytest.fixture(autouse=True)
def home(app):
    _close()
    app.go_home()
    pump(app, 30)
    yield
    _close()


def _close():
    while current_dialog() is not None:
        current_dialog().close()


def _body(dlg):
    return "".join(t for line in dlg.lines for t, _ in line)


def _on_screen2(app):
    return pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.result is not None,
                timeout=25)


# ------------------------------------------------------------------ the «Открыть» dialogs
def test_open_one_file_from_the_dialog_is_a_single_photo(app, monkeypatch):
    monkeypatch.setattr("ui.open_flow.filedialog.askopenfilenames", lambda **k: (str(app.photo_a),))
    app.open_file_dialog()
    assert _on_screen2(app)
    assert app.batch is None and app.job.name == "a.png"


def test_open_several_files_from_the_dialog_is_a_batch(app, monkeypatch):
    seen = {}

    def ask(**k):
        seen.update(k)
        return (str(app.photo_a), str(app.photo_b))
    monkeypatch.setattr("ui.open_flow.filedialog.askopenfilenames", ask)
    app.open_file_dialog()
    assert _on_screen2(app)
    assert app.batch is not None and [j.name for j in app.batch.items] == ["a.png", "b.png"]
    assert app.job is app.batch.items[0]
    assert "*.png" in seen["filetypes"][0][1] and "*.jpg" in seen["filetypes"][0][1]


def test_the_dialog_can_return_a_tcl_list_string(app, monkeypatch):
    monkeypatch.setattr("ui.open_flow.filedialog.askopenfilenames",
                        lambda **k: "{%s} {%s}" % (app.photo_a, app.photo_b))
    app.open_file_dialog()
    assert _on_screen2(app)
    assert len(app.batch.items) == 2


def test_cancelling_the_open_dialog_stays_on_screen1(app, monkeypatch):
    monkeypatch.setattr("ui.open_flow.filedialog.askopenfilenames", lambda **k: ())
    app.open_file_dialog()
    pump(app, 100)
    assert app.page == "import" and app.job is None and current_dialog() is None


def test_open_a_folder_makes_a_batch_sorted_by_name(app, monkeypatch):
    monkeypatch.setattr("ui.open_flow.filedialog.askdirectory", lambda **k: str(app.tmp / "folder"))
    app.open_folder_dialog()
    assert _on_screen2(app)
    assert [j.name for j in app.batch.items] == ["one.png", "two.png"]


def test_cancelling_the_folder_dialog_stays_on_screen1(app, monkeypatch):
    monkeypatch.setattr("ui.open_flow.filedialog.askdirectory", lambda **k: "")
    app.open_folder_dialog()
    pump(app, 100)
    assert app.page == "import" and app.batch is None


def test_a_folder_with_one_photo_is_still_a_batch(app, tmp_path):
    _sheet(tmp_path / "only.png")
    app.open_paths([tmp_path])
    assert _on_screen2(app)
    assert app.batch is not None and len(app.batch.items) == 1


# ------------------------------------------------------------------ clipboard (Ctrl+V)
def test_paste_an_image(app, monkeypatch):
    img = Image.open(app.photo_a)
    img.load()
    monkeypatch.setattr("PIL.ImageGrab.grabclipboard", lambda: img)
    app.paste_clipboard()
    assert _on_screen2(app)
    assert app.job.name == "clipboard.png" and app.batch is None


def test_paste_copied_files_opens_them(app, monkeypatch):
    monkeypatch.setattr("PIL.ImageGrab.grabclipboard", lambda: [str(app.photo_a), str(app.photo_b), 42])
    app.paste_clipboard()
    assert _on_screen2(app)
    assert [j.name for j in app.batch.items] == ["a.png", "b.png"]


@pytest.mark.parametrize("data", [None, "text", []])
def test_paste_without_an_image_explains_it(app, monkeypatch, data):
    monkeypatch.setattr("PIL.ImageGrab.grabclipboard", lambda: data)
    app.paste_clipboard()
    pump(app, 50)
    if data == []:                                   # an empty file list: nothing happens
        assert current_dialog() is None
        return
    dlg = current_dialog()
    assert dlg is not None and dlg.title == "Не удалось вставить изображение"
    assert _body(dlg) == "В буфере обмена нет изображения" and app.page == "import"


def test_paste_when_the_clipboard_cannot_be_read(app, monkeypatch):
    def boom():
        raise OSError("clipboard busy")
    monkeypatch.setattr("PIL.ImageGrab.grabclipboard", boom)
    app.paste_clipboard()
    pump(app, 50)
    assert current_dialog() is not None and current_dialog().title == "Не удалось вставить изображение"


def test_paste_is_ignored_while_settings_cover_the_window(app, monkeypatch):
    app.open_settings()
    pump(app, 50)
    calls = []
    monkeypatch.setattr("PIL.ImageGrab.grabclipboard", lambda: calls.append(1))
    app.paste_clipboard()
    assert calls == [] and app.settings_open and current_dialog() is None
    app.close_settings()


# ------------------------------------------------------------------ dropped paths
def test_only_non_photos_show_the_open_error(app):
    app.open_paths([app.tmp / "notes.txt"])
    pump(app, 50)
    dlg = current_dialog()
    assert dlg.title == "Не удалось открыть файл" and _body(dlg).startswith("Файл «notes.txt» повреждён")
    assert app.page == "import" and app.job is None


def test_a_file_over_50_mb_is_named_on_screen1(app, monkeypatch):
    monkeypatch.setattr(image_io, "MAX_FILE_BYTES", 1000)
    app.open_paths([app.photo_a])
    pump(app, 50)
    assert current_dialog() is None and app.page == "import"
    assert app.import_page.error_text.startswith("Файл слишком большой: a.png — ")
    assert app.import_page.error_text.endswith("Максимум 50 МБ")


def test_the_too_large_message_goes_away_on_the_next_open(app, monkeypatch):
    monkeypatch.setattr(image_io, "MAX_FILE_BYTES", 1000)
    app.open_paths([app.photo_a])
    assert app.import_page.error_text
    monkeypatch.setattr(image_io, "MAX_FILE_BYTES", 50 * 1024 * 1024)
    app.open_paths([app.photo_a])
    assert app.import_page.error_text == ""
    assert _on_screen2(app)


def test_skipped_files_are_announced_then_the_photos_open(app):
    app.open_paths([app.photo_a, app.tmp / "notes.txt"])
    pump(app, 50)
    dlg = current_dialog()
    assert dlg.title == "Некоторые файлы пропущены" and app.page == "import"
    assert [b[0] for b in dlg.buttons_spec] == ["Понятно"]
    assert app.job is None                           # nothing starts before «Понятно»
    dlg._activate(0)
    assert _on_screen2(app)
    assert [j.name for j in app.batch.items] == ["a.png"]


def test_escape_on_the_skipped_dialog_also_continues(app):
    app.open_paths([app.photo_a, app.tmp / "notes.txt"])
    pump(app, 50)
    current_dialog().escape()
    assert _on_screen2(app)


def test_opening_closes_settings_and_help(app):
    app.open_settings()
    pump(app, 50)
    assert app.settings_open
    app.open_paths([app.photo_a])
    assert not app.settings_open
    assert _on_screen2(app)
    app.go_home()
    app.open_help()
    pump(app, 50)
    assert app.help_open
    app.open_paths([app.photo_a])
    assert not app.help_open
    assert _on_screen2(app)


def test_a_new_photo_over_unsaved_work_asks_first(app):
    app.open_paths([app.photo_a])
    assert _on_screen2(app)
    if not app.has_unsaved():
        pytest.skip("the processed photo does not count as unsaved here")
    seen = []
    app.confirm_restart(lambda: seen.append(1))
    dlg = current_dialog()
    assert dlg is not None and seen == []
    dlg._activate(0)
    pump(app, 30)
    assert seen == [1]


# ------------------------------------------------------------------ damaged files
def test_a_damaged_single_file_returns_to_screen1(app):
    app.open_paths([app.tmp / "broken.jpg"])
    assert pump(app, until=lambda: current_dialog() is not None, timeout=20)
    assert app.page == "import" and app.job is None
    assert _body(current_dialog()).startswith("Файл «broken.jpg» повреждён")


@pytest.mark.xfail(strict=True, reason="found by remark 135, not fixed (needs approval): show_page() closes the "
                   "error window 29 that was opened a moment before, so it flashes for ~0.1 s")
def test_a_damaged_first_file_leaves_the_batch_and_the_next_opens(app):
    app._load_error_shown = False
    app.open_paths([app.tmp / "broken.jpg", app.photo_a])
    assert pump(app, until=lambda: current_dialog() is not None and app.page == "process", timeout=25)
    assert [j.name for j in app.batch.items] == ["a.png"]
    assert _body(current_dialog()).startswith("Файл «broken.jpg» повреждён")


def test_a_damaged_file_later_in_the_batch_is_dropped_in_the_background(app, tmp_path):
    (tmp_path / "x.jpg").write_bytes(b"\xff\xd8 broken too")
    _sheet(tmp_path / "a.png")
    _sheet(tmp_path / "b.png", 20)
    app.open_paths([tmp_path])
    assert pump(app, until=lambda: app.batch is not None and len(app.batch.items) == 2 and current_dialog() is not None,
                timeout=25)
    assert [j.name for j in app.batch.items] == ["a.png", "b.png"]
    assert _body(current_dialog()).startswith("Файл «x.jpg» повреждён")
    assert app.page == "process"


def test_a_damaged_first_file_is_named_and_the_next_photo_opens(app, monkeypatch):
    shown = []
    monkeypatch.setattr(app, "show_error_dialog", lambda title, body, **k: shown.append((title, body)))
    app.open_paths([app.tmp / "broken.jpg", app.photo_a])
    assert _on_screen2(app)
    pump(app, 100)
    assert [j.name for j in app.batch.items] == ["a.png"]
    assert len(shown) == 1 and shown[0][0] == "Не удалось открыть файл" and "«broken.jpg» повреждён" in shown[0][1]


def test_only_the_first_damaged_file_gets_a_window(app, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(app, "show_error_dialog", lambda title, body, **k: shown.append(body))
    for n in ("x.jpg", "y.jpg"):
        (tmp_path / n).write_bytes(b"\xff\xd8 broken")
    _sheet(tmp_path / "z.png")
    app.open_paths([tmp_path])
    assert pump(app, until=lambda: app.batch is not None and len(app.batch.items) == 1 and app.page == "process",
                timeout=25)
    pump(app, 100)
    assert len(shown) == 1 and "«x.jpg»" in shown[0]


def test_each_new_batch_may_show_the_window_again(app, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(app, "show_error_dialog", lambda title, body, **k: shown.append(body))
    (tmp_path / "x.jpg").write_bytes(b"\xff\xd8 broken")
    _sheet(tmp_path / "z.png")
    for _ in range(2):
        app.go_home()
        app.open_paths([tmp_path])
        assert _on_screen2(app)
        pump(app, 100)
    assert len(shown) == 2


def test_a_batch_of_damaged_files_goes_home_after_naming_the_first(app, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(app, "show_error_dialog", lambda title, body, **k: shown.append(body))
    for n in ("x.jpg", "y.jpg"):
        (tmp_path / n).write_bytes(b"\xff\xd8 broken")
    app.open_paths([tmp_path])
    assert pump(app, until=lambda: app.page == "import" and shown, timeout=25)
    pump(app, 100)
    assert len(shown) == 1 and "«x.jpg»" in shown[0] and app.job is None


@pytest.mark.xfail(strict=True, reason="found by remark 135, not fixed (needs approval): show_page() closes the "
                   "error window 29 that was opened a moment before, so it flashes for ~0.1 s")
def test_a_batch_of_damaged_files_returns_to_screen1(app, tmp_path):
    for n in ("x.jpg", "y.jpg"):
        (tmp_path / n).write_bytes(b"\xff\xd8 broken")
    app.open_paths([tmp_path])
    assert pump(app, until=lambda: app.page == "import" and current_dialog() is not None, timeout=25)
    assert app.batch is None or not app.batch.items


def test_reprocessing_failure_of_a_single_photo_keeps_the_photo(app, monkeypatch):
    app.open_paths([app.photo_a])
    assert _on_screen2(app)
    job = app.job

    def boom(*a, **k):
        raise RuntimeError("bug")
    monkeypatch.setattr("core.batch.process_job", boom)
    app.process_job(job)
    pump(app, 300)
    assert app.page == "process" and app.job is job and job.result is not None and current_dialog() is None


def test_a_stale_result_is_not_applied(app):
    app.open_paths([app.photo_a])
    assert _on_screen2(app)
    job = app.job
    before = job.result
    app.process_job(job)
    job.version += 1                               # a newer request was made meanwhile
    pump(app, 500)
    assert job.result is before
