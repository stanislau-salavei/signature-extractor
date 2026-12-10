"""Remark 191: a save writes every format to a hidden temp file first and only then moves them all over the
old files — a failure while writing leaves the old files untouched; a failure while moving says exactly which
files are already new; temp files an interrupted save left behind are removed on the next save."""
import errno
import os
import time

import pytest

from core import export as ex
from tests.test_error_messages import _body, _close, _to_export, app  # noqa: F401  (module fixture)
from tests.ui_helpers import current_dialog, pump


def _old(folder):
    for ext in ("png", "svg", "dxf"):
        (folder / f"sig.{ext}").write_bytes(b"old " + ext.encode())


def test_r191_disk_full_while_writing_keeps_all_old_files(tmp_path, monkeypatch):
    _old(tmp_path)
    real = open

    def full_on_dxf(path, mode="r", *a, **k):
        if "w" in mode and str(path).endswith(".dxf.tmp"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, mode, *a, **k)
    monkeypatch.setattr(ex, "open", full_on_dxf, raising=False)
    with pytest.raises(ex.SaveFailed) as ei:
        ex.write_outputs(tmp_path, "sig", {"PNG": b"new", "SVG": b"new", "DXF": b"new"})
    assert ei.value.kind == "no_space" and ei.value.saved == []
    assert [p.name for p in ei.value.not_saved] == ["sig.png", "sig.svg", "sig.dxf"]
    # the PNG and SVG were complete, yet nothing was replaced: no mix of new and old files
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {
        "sig.png": b"old png", "sig.svg": b"old svg", "sig.dxf": b"old dxf"}


def test_r191_error_while_moving_names_what_was_saved(tmp_path, monkeypatch):
    _old(tmp_path)
    real = os.replace

    def busy_svg(a, b):
        if str(b).endswith("sig.svg"):
            raise PermissionError(errno.EACCES, "used by another process")
        return real(a, b)
    monkeypatch.setattr(ex.os, "replace", busy_svg)
    with pytest.raises(ex.SaveFailed) as ei:
        ex.write_outputs(tmp_path, "sig", {"PNG": b"new", "SVG": b"new", "DXF": b"new"})
    e = ei.value
    assert e.kind == "busy" and e.path.name == "sig.svg"
    assert [p.name for p in e.saved] == ["sig.png"] and [p.name for p in e.not_saved] == ["sig.svg", "sig.dxf"]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {      # no temp file left either
        "sig.png": b"new", "sig.svg": b"old svg", "sig.dxf": b"old dxf"}


def test_r191_temp_files_are_hidden_and_leftovers_cleaned(tmp_path, monkeypatch):
    hidden = []
    monkeypatch.setattr(ex, "_hide", lambda p: hidden.append(p.name))
    old = tmp_path / ".other.png.tmp"                    # left by a save that crashed an hour ago
    old.write_bytes(b"x")
    os.utime(old, (time.time() - 3600,) * 2)
    young = tmp_path / ".busy.svg.tmp"                   # may be another window saving right now
    young.write_bytes(b"x")
    mine = tmp_path / ".notes.txt.tmp"                   # not ours
    mine.write_bytes(b"x")
    os.utime(mine, (time.time() - 3600,) * 2)
    ex.write_outputs(tmp_path, "sig", {"PNG": b"p", "DXF": b"d"})
    assert hidden == [".sig.png.tmp", ".sig.dxf.tmp"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [".busy.svg.tmp", ".notes.txt.tmp", "sig.dxf", "sig.png"]


def test_r191_save_window_lists_saved_and_not_saved_files(app, monkeypatch):  # noqa: F811
    _to_export(app)
    page = app.export_page

    def fail(folder, base, outputs):
        e = ex.SaveFailed("busy", folder / "подпись.svg", OSError(errno.EACCES, "x"))
        e.saved, e.not_saved = [folder / "подпись.png"], [folder / "подпись.svg", folder / "подпись.dxf"]
        raise e
    monkeypatch.setattr(ex, "write_outputs", fail)
    page.start_write(app.tmp / "out", "подпись", ["PNG", "SVG", "DXF"])
    assert pump(app, until=lambda: current_dialog() is not None, timeout=20)
    dlg = current_dialog()
    assert dlg.title == "Не удалось сохранить файлы"
    assert _body(dlg) == ("Файл «подпись.svg» открыт в другой программе. Закройте его и повторите. "
                          "Уже сохранено: подпись.png. Не сохранено: подпись.svg, подпись.dxf.")
    _close()
    e = ex.SaveFailed("no_space", app.tmp / "x.png", OSError())
    assert page.save_error_body(e) == "Недостаточно места на диске. Освободите место или выберите другую папку."
