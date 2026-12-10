"""Remark 131: the error windows name the reason — a photo that was read but failed to process is not «damaged»;
a failed save says whether the file is open in another program, the disk is full or the folder can't be written."""
import errno
import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from core import export as ex
from core import processing as P
from tests.ui_helpers import current_dialog, fresh_app, pump
from ui import platform_win

PAPER, BLUE = (236, 232, 222), (30, 50, 150)


class _WinErr(OSError):
    def __init__(self, winerror, err=None):
        super().__init__(err, "windows error")
        self.winerror = winerror


@pytest.mark.parametrize("exc, stage, kind", [
    (PermissionError(errno.EACCES, "denied"), "replace", "busy"),
    (_WinErr(32), "replace", "busy"),                       # sharing violation
    (_WinErr(33), "replace", "busy"),                       # lock violation
    (PermissionError(errno.EACCES, "denied"), "write", "no_access"),
    (PermissionError(errno.EACCES, "denied"), "folder", "no_access"),
    (FileNotFoundError(errno.ENOENT, "no drive"), "folder", "no_access"),
    (OSError(errno.ENOSPC, "full"), "write", "no_space"),
    (_WinErr(112), "write", "no_space"),
    (_WinErr(39), "replace", "no_space"),
])
def test_classify(exc, stage, kind):
    e = ex.classify_save_error(exc, stage, Path("x/y.png"))
    assert isinstance(e, ex.SaveFailed) and isinstance(e, OSError) and e.kind == kind and e.cause is exc


def test_write_outputs_busy_target(tmp_path, monkeypatch):
    def replace(a, b):
        raise PermissionError(errno.EACCES, "used by another process")
    monkeypatch.setattr(ex.os, "replace", replace)
    with pytest.raises(ex.SaveFailed) as ei:
        ex.write_outputs(tmp_path, "sig", {"PNG": b"png"})
    assert ei.value.kind == "busy" and ei.value.path == tmp_path / "sig.png"
    assert list(tmp_path.iterdir()) == []                  # no temp file left


def test_write_outputs_disk_full(tmp_path, monkeypatch):
    real = open

    def full(path, mode="r", *a, **k):
        if "w" in mode:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, mode, *a, **k)
    monkeypatch.setattr(ex, "open", full, raising=False)
    with pytest.raises(ex.SaveFailed) as ei:
        ex.write_outputs(tmp_path, "sig", {"PNG": b"png", "SVG": b"svg"})
    assert ei.value.kind == "no_space"


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs POSIX permissions")
def test_write_outputs_read_only_folder(tmp_path):
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o500)
    try:
        with pytest.raises(ex.SaveFailed) as ei:
            ex.write_outputs(ro, "sig", {"PNG": b"png"})
        assert ei.value.kind == "no_access"
        with pytest.raises(ex.SaveFailed) as ei:
            ex.write_outputs(ro / "sub", "sig", {"PNG": b"png"})
        assert ei.value.kind == "no_access"
    finally:
        ro.chmod(0o700)


def test_write_outputs_ok_unchanged(tmp_path):
    out = ex.write_outputs(tmp_path / "new", "sig", {"SVG": b"svg", "PNG": b"png"})
    assert [p.name for p in out] == ["sig.png", "sig.svg"] and (tmp_path / "new" / "sig.png").read_bytes() == b"png"


# ------------------------------------------------------------------ UI
def _sheet(path):
    im = Image.new("RGB", (900, 600), PAPER)
    ImageDraw.Draw(im).line([(120 + 50 * k, 200 + (45 if k % 2 else -45)) for k in range(8)], fill=BLUE, width=8)
    im.save(path, dpi=(300, 300))
    return path


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("r131")
    with fresh_app(tmp) as a:
        a.tmp = tmp
        a.photo_path = _sheet(tmp / "sheet.png")
        yield a


def _body(dlg):
    return "".join(t for line in dlg.lines for t, _ in line)


def _close():
    while current_dialog() is not None:
        current_dialog().close()


def test_processing_failure_is_not_a_damaged_file(app, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("bug in the pipeline")
    monkeypatch.setattr(P, "process", boom)
    app.open_paths([app.photo_path])
    assert pump(app, until=lambda: current_dialog() is not None, timeout=20)
    dlg = current_dialog()
    assert dlg.title == "Не удалось обработать фото" and app.page == "import"           # remark 141
    assert _body(dlg) == "Не удалось обработать фото «sheet.png». Попробуйте другое фото или сообщите об ошибке."
    # remark 151: «Показать журнал» (secondary, as «Открыть папку» of remark 128) before the blue «ОК»
    assert [(b[0], b[1]) for b in dlg.buttons_spec] == [("Показать журнал", "secondary"), ("ОК", "primary")]
    assert dlg.buttons_spec[dlg.enter_index][0] == "ОК"                                 # Enter stays «ОК»
    shown = []
    monkeypatch.setattr(platform_win, "reveal_file", lambda path: shown.append(Path(path)) or True)
    dlg._activate(0)
    pump(app, 5)
    assert current_dialog() is None
    assert shown and (shown[0].name.startswith("signature_extractor") or shown[0].name == "Signature Extractor")
    _close()


def test_r151_show_log_selects_the_log_file(app, monkeypatch, tmp_path):
    import logging
    from core import logs
    log_file = tmp_path / "Signature Extractor" / logs.LOG_NAME
    monkeypatch.setattr("ui.app.log_path", lambda: log_file)
    shown = []
    monkeypatch.setattr(platform_win, "reveal_file", lambda path: shown.append(Path(path)) or True)
    assert app.show_log_file() and shown == [log_file.parent]           # no log yet: its folder
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("x", encoding="utf-8")
    logging.getLogger("ui.test").warning("flushed before Explorer opens")
    assert app.show_log_file() and shown[-1] == log_file


def test_r151_damaged_file_and_retry_windows_have_no_show_log(app):
    bad = app.tmp / "broken2.jpg"
    bad.write_bytes(b"\xff\xd8 not a jpeg")
    app.open_paths([bad])
    assert pump(app, until=lambda: current_dialog() is not None, timeout=20)
    assert [b[0] for b in current_dialog().buttons_spec] == ["ОК"]
    _close()


def test_a_damaged_file_keeps_its_message(app):
    bad = app.tmp / "broken.jpg"
    bad.write_bytes(b"\xff\xd8 not a jpeg")
    app.open_paths([bad])
    assert pump(app, until=lambda: current_dialog() is not None, timeout=20)
    assert _body(current_dialog()).startswith("Файл «broken.jpg» повреждён или не относится")
    assert current_dialog().title == "Не удалось открыть файл"                         # remark 141: unchanged
    _close()


def test_open_error_body_texts(app):
    assert app.open_error_body(P.ProcessingError("a.png")).startswith("Не удалось обработать фото «a.png»")
    assert app.open_error_body(P.ImageLoadError("b.png")).startswith("Файл «b.png» повреждён")
    assert app.open_error_body(RuntimeError("x"), "c.png").startswith("Файл «c.png» повреждён")
    assert app.open_error_title(P.ProcessingError("a.png")) == "Не удалось обработать фото"   # remark 141
    assert app.open_error_title(P.ImageLoadError("b.png")) == "Не удалось открыть файл"
    assert app.open_error_title(RuntimeError("x")) == "Не удалось открыть файл"
    assert app.open_error_body(P.ImageTooLargeError("d.png", 612)) == \
        "Фото слишком большое (612 Мп). Уменьшите его или отсканируйте с меньшим разрешением."   # remark 143
    assert app.open_error_title(P.ImageTooLargeError("d.png", 612)) == "Не удалось открыть файл"
    app.set_language_pref("en")
    try:
        assert app.open_error_title(P.ProcessingError("a.png")) == "Couldn't process the photo"
        assert app.open_error_body(P.ProcessingError("a.png")) == \
            "Couldn't process the photo “a.png”. Try another photo or report the problem."
        assert app.open_error_body(P.ImageTooLargeError("d.png", 612)) == \
            "The photo is too large (612 MP). Make it smaller or scan it at a lower resolution."   # remark 143
    finally:
        app.set_language_pref("ru")


def _to_export(app):
    app.go_home()
    pump(app, 30)
    app.open_paths([app.photo_path])
    assert pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.result is not None,
                timeout=20)
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=10)


@pytest.mark.parametrize("kind, ru, en", [
    ("busy", "Файл «подпись.png» открыт в другой программе. Закройте его и повторите.",
     "The file “подпись.png” is open in another program. Close it and try again."),
    ("no_space", "Недостаточно места на диске. Освободите место или выберите другую папку.",
     "There isn't enough space on the disk. Free up some space or choose another folder."),
    ("no_access", "Нет доступа к папке. Выберите другую папку.",
     "You don't have access to the folder. Choose another folder."),
    (None, "Папка недоступна или защищена от записи", "The folder isn't available or is read-only"),
])
def test_save_error_window_names_the_reason(app, monkeypatch, kind, ru, en):
    _to_export(app)
    page = app.export_page

    def fail(folder, base, outputs):
        if kind is None:
            raise RuntimeError("something else")
        raise ex.SaveFailed(kind, Path(folder) / "подпись.png", OSError(errno.EIO, "x"))
    monkeypatch.setattr(ex, "write_outputs", fail)
    page.start_write(app.tmp / "out", "подпись", ["PNG"])
    assert pump(app, until=lambda: current_dialog() is not None, timeout=20)
    dlg = current_dialog()
    assert dlg.title == "Не удалось сохранить файлы" and _body(dlg) == ru
    assert [b[0] for b in dlg.buttons_spec] == ["Повторить", "Отмена"]
    _close()
    app.set_language_pref("en")
    try:
        assert page.save_error_body(None if kind is None else ex.SaveFailed(kind, Path("подпись.png"), OSError())) == en
    finally:
        app.set_language_pref("ru")
