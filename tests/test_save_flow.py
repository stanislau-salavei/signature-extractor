"""Behaviour of saving on screen 3 (ui/pages/export/save_flow.py, remark 135): the save dialog, «Если файл уже
есть», errors with «Повторить», «Готово» / «Открыть папку», and saving a batch to a folder."""
import errno
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from core import export as ex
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
    tmp = tmp_path_factory.mktemp("save_flow")
    with fresh_app(tmp) as a:
        a.tmp = tmp
        a.photo = _sheet(tmp / "a.png")
        (tmp / "batch").mkdir()
        _sheet(tmp / "batch" / "one.png")
        _sheet(tmp / "batch" / "two.png", 30)
        yield a


def _close():
    while current_dialog() is not None:
        current_dialog().close()


@pytest.fixture(autouse=True)
def clean(app):
    _close()
    app.settings.set("if_exists", "ask")
    yield
    _close()
    page = app.export_page
    if page is not None and page._saving and page._sess is not None:
        page.cancel_batch_save()
    app.settings.set("if_exists", "ask")


def _body(dlg):
    return "".join(t for line in dlg.lines for t, _ in line)


def _export(app, paths):
    app.go_home()
    pump(app, 30)
    app.open_paths(paths)
    assert pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.result is not None,
                timeout=25)
    if app.batch is not None:
        assert pump(app, until=lambda: app.batch.ready_for_export(), timeout=30)
    app.go_export()
    assert pump(app, until=lambda: app.page == "export" and app.export_page.source is not None, timeout=15)
    page = app.export_page
    page.formats = {"PNG": True, "SVG": True, "DXF": False}
    page.saved = None
    page.bar.layout(0, page.lh - 64, page.lw)
    return page


def _single(app):
    return _export(app, [app.photo])


def _names(folder):
    return sorted(p.name for p in Path(folder).iterdir())


def _wait_saved(app, page):
    assert pump(app, until=lambda: not page._saving and (page.saved is not None or current_dialog() is not None),
                timeout=30)


# ------------------------------------------------------------------ one photo
def test_save_dialog_suggests_the_folder_and_the_name(app, monkeypatch, tmp_path):
    page = _single(app)
    app.settings.set("save_folder", str(tmp_path / "Подписи"))
    seen = {}
    monkeypatch.setattr("ui.pages.export.save_flow.filedialog.asksaveasfilename", lambda **k: seen.update(k) or "")
    page.on_save_click()
    assert seen["initialdir"] == str(tmp_path / "Подписи") and (tmp_path / "Подписи").is_dir()
    assert seen["initialfile"] == "подпись_a.png" and seen["defaultextension"] == ".png"
    assert [f for f, _ in seen["filetypes"]] == ["PNG", "SVG"]
    assert page.saved is None and not page._saving                # cancelled: nothing happens


def test_save_writes_every_chosen_format(app, monkeypatch, tmp_path):
    page = _single(app)
    monkeypatch.setattr("ui.pages.export.save_flow.filedialog.asksaveasfilename",
                        lambda **k: str(tmp_path / "моя подпись.png"))
    page.on_save_click()
    _wait_saved(app, page)
    assert _names(tmp_path) == ["моя подпись.png", "моя подпись.svg"]
    assert page.saved == (2, tmp_path) and not app.has_unsaved()
    assert page.bar.done.visible and page.bar.open.visible and not page.bar.save.visible


def test_no_format_means_no_save(app, monkeypatch):
    page = _single(app)
    page.formats = {"PNG": False, "SVG": False, "DXF": False}
    page.bar.layout(0, page.lh - 64, page.lw)
    assert page.bar.save.disabled
    called = []
    monkeypatch.setattr("ui.pages.export.save_flow.filedialog.asksaveasfilename", lambda **k: called.append(k))
    page.on_save_click()
    assert called == []


def test_the_save_button_counts_the_files(app):
    page = _single(app)
    assert page.bar.save.label == "Сохранить (2 файла)"
    page.formats["DXF"] = True
    page.bar.layout(0, page.lh - 64, page.lw)
    assert page.bar.save.label == "Сохранить (3 файла)"


@pytest.mark.parametrize("button, expect", [
    (0, ["sig (2).png", "sig (2).svg", "sig.png"]),        # «Сохранить с номером»
    (1, ["sig.png", "sig.svg"]),                                      # «Заменить»
    (2, ["sig.png"]),                                                 # «Отмена»
])
def test_file_exists_question(app, tmp_path, button, expect):
    page = _single(app)
    (tmp_path / "sig.png").write_bytes(b"old")
    page.save_to(tmp_path, "sig", ["PNG", "SVG"])
    dlg = current_dialog()
    assert dlg.title == "Файл уже существует"
    assert _body(dlg) == f"В папке «{tmp_path.name}» уже есть файл sig.png"
    assert [b[0] for b in dlg.buttons_spec] == ["Сохранить с номером", "Заменить", "Отмена"]
    dlg._activate(button)
    pump(app, 30)
    if button != 2:
        _wait_saved(app, page)
    assert _names(tmp_path) == expect
    assert ((tmp_path / "sig.png").read_bytes() == b"old") == (button != 1)


@pytest.mark.parametrize("mode, expect", [
    ("add_number", ["sig (2).png", "sig.png"]),
    ("replace", ["sig.png"]),
])
def test_if_exists_setting_answers_without_asking(app, tmp_path, mode, expect):
    page = _single(app)
    page.formats = {"PNG": True, "SVG": False, "DXF": False}
    (tmp_path / "sig.png").write_bytes(b"old")
    app.settings.set("if_exists", mode)
    page.save_to(tmp_path, "sig", ["PNG"])
    assert current_dialog() is None
    _wait_saved(app, page)
    assert _names(tmp_path) == expect


def test_a_failed_save_can_be_retried(app, monkeypatch, tmp_path):
    page = _single(app)
    real = ex.write_outputs
    calls = []

    def flaky(folder, base, outputs):
        calls.append(base)
        if len(calls) == 1:
            raise ex.SaveFailed("busy", Path(folder) / f"{base}.png", PermissionError(errno.EACCES, "x"))
        return real(folder, base, outputs)
    monkeypatch.setattr(ex, "write_outputs", flaky)
    page.start_write(tmp_path, "sig", ["PNG", "SVG"])
    _wait_saved(app, page)
    dlg = current_dialog()
    assert dlg.title == "Не удалось сохранить файлы" and page.saved is None and app.has_unsaved()
    assert page.bar.save.visible and not page.bar.save.disabled
    dlg._activate(0)                                                  # «Повторить»
    pump(app, 30)
    _wait_saved(app, page)
    assert calls == ["sig", "sig"] and _names(tmp_path) == ["sig.png", "sig.svg"] and page.saved == (2, tmp_path)


def test_done_returns_to_a_clean_screen1(app, tmp_path):
    page = _single(app)
    page.start_write(tmp_path, "sig", ["PNG"])
    _wait_saved(app, page)
    page.on_done()
    pump(app, 30)
    assert app.page == "import" and app.job is None and app.batch is None


def test_open_folder_shows_the_save_folder(app, monkeypatch, tmp_path):
    page = _single(app)
    opened = []
    monkeypatch.setattr(app, "open_folder", opened.append)
    page.open_saved_folder()
    assert opened == []                                                # nothing saved yet
    page.start_write(tmp_path, "sig", ["PNG"])
    _wait_saved(app, page)
    page.open_saved_folder()
    assert opened == [tmp_path]


def test_a_settings_change_after_saving_asks_for_a_new_save(app, tmp_path):
    page = _single(app)
    page.start_write(tmp_path, "sig", ["PNG"])
    _wait_saved(app, page)
    assert not app.has_unsaved()
    page.changed()
    assert page.saved is None and page.bar.save.visible


# ------------------------------------------------------------------ a batch
def _batch(app):
    page = _export(app, [app.tmp / "batch"])
    page.formats = {"PNG": True, "SVG": False, "DXF": False}
    page.bar.layout(0, page.lh - 64, page.lw)
    return page


def _tpl(app, stem):
    return ex.expand_template(app.settings.name_template(app.t("settings.name_template.value")), stem)


def test_batch_save_asks_for_a_folder(app, monkeypatch, tmp_path):
    page = _batch(app)
    assert page.bar.save.label == "Сохранить в папку…"
    seen = {}
    monkeypatch.setattr("ui.pages.export.save_flow.filedialog.askdirectory", lambda **k: seen.update(k) or "")
    page.on_save_click()
    assert seen["title"] == "Сохранить в папку…" and not page._saving       # cancelled
    monkeypatch.setattr("ui.pages.export.save_flow.filedialog.askdirectory", lambda **k: str(tmp_path))
    page.on_save_click()
    _wait_saved(app, page)
    assert _names(tmp_path) == [_tpl(app, "one") + ".png", _tpl(app, "two") + ".png"]
    assert page.saved == (2, tmp_path) and app.batch.saved and not app.saving and not page.dim.active


def test_batch_skip_answers_only_this_photo(app, tmp_path):
    page = _batch(app)
    for stem in ("one", "two"):
        (tmp_path / (_tpl(app, stem) + ".png")).write_bytes(b"old")
    page.start_batch_save(tmp_path, ("PNG",))
    assert pump(app, until=lambda: current_dialog() is not None)
    first = current_dialog()
    assert first.title == "Файл уже существует" and first.check_label == "Применить ко всем"
    assert first.esc_index == 2
    first.escape()                                                     # «Отмена» without «Применить ко всем»
    assert pump(app, until=lambda: current_dialog() is not None and current_dialog() is not first)
    assert (_tpl(app, "two") + ".png") in _body(current_dialog())
    current_dialog()._activate(0)                                      # «Сохранить с номером»
    _wait_saved(app, page)
    assert (tmp_path / (_tpl(app, "one") + ".png")).read_bytes() == b"old"
    assert (tmp_path / (_tpl(app, "two") + " (2).png")).exists()
    assert page.saved == (1, tmp_path)


def test_batch_write_error_retries_from_the_failed_file(app, monkeypatch, tmp_path):
    page = _batch(app)
    real = ex.write_outputs
    calls = []

    def flaky(folder, base, outputs):
        calls.append(base)
        if len(calls) == 2:
            raise ex.SaveFailed("no_space", Path(folder) / f"{base}.png", OSError(errno.ENOSPC, "full"))
        return real(folder, base, outputs)
    monkeypatch.setattr(ex, "write_outputs", flaky)
    page.start_batch_save(tmp_path, ("PNG",))
    assert pump(app, until=lambda: current_dialog() is not None, timeout=30)
    dlg = current_dialog()
    assert dlg.title == "Не удалось сохранить файлы" and _body(dlg).startswith("Недостаточно места на диске")
    assert page._saving and app.saving
    dlg._activate(0)                                                   # «Повторить»
    _wait_saved(app, page)
    assert calls == [_tpl(app, "one"), _tpl(app, "two"), _tpl(app, "two")]
    assert page.saved == (2, tmp_path) and app.batch.saved


def test_batch_cancel_in_the_error_window_keeps_what_was_written(app, monkeypatch, tmp_path):
    page = _batch(app)
    real = ex.write_outputs
    calls = []

    def flaky(folder, base, outputs):
        calls.append(base)
        if len(calls) == 2:
            raise ex.SaveFailed("no_access", Path(folder) / f"{base}.png", PermissionError(errno.EACCES, "x"))
        return real(folder, base, outputs)
    monkeypatch.setattr(ex, "write_outputs", flaky)
    page.start_batch_save(tmp_path, ("PNG",))
    assert pump(app, until=lambda: current_dialog() is not None, timeout=30)
    current_dialog().escape()                                          # «Отмена»
    pump(app, 50)
    assert not page._saving and not app.saving and page.saved == (1, tmp_path)
    assert not app.batch.saved and app.has_unsaved()
    assert _names(tmp_path) == [_tpl(app, "one") + ".png"]


def test_batch_render_error_can_be_retried(app, monkeypatch, tmp_path):
    page = _batch(app)
    real = ex.build_outputs
    calls = []

    def flaky(job, *a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("render bug")
        return real(job, *a, **k)
    monkeypatch.setattr(ex, "build_outputs", flaky)
    page.start_batch_save(tmp_path, ("PNG",))
    assert pump(app, until=lambda: current_dialog() is not None, timeout=30)
    assert _body(current_dialog()) == "Папка недоступна или защищена от записи"
    current_dialog()._activate(0)
    _wait_saved(app, page)
    assert len(calls) == 3 and page.saved == (2, tmp_path)


def test_batch_save_locks_navigation_until_it_ends(app, tmp_path):
    page = _batch(app)
    (tmp_path / (_tpl(app, "one") + ".png")).write_bytes(b"old")
    page.start_batch_save(tmp_path, ("PNG",))
    assert pump(app, until=lambda: current_dialog() is not None)
    assert app.saving and page.bar.cancel.visible and not page.bar.back.visible
    app.back_to_process()
    assert app.page == "export"
    page.cancel_batch_save()
    assert not app.saving and page.saved is None and page.bar.save.visible
