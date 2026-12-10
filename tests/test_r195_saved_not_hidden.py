"""Remark 195: the saved files are not hidden on Windows — ``os.replace`` keeps the hidden attribute of the
temp file (remark 191), so ``write_outputs`` clears it on every final file.  Linux: a fake kernel32;
Windows: the real attributes."""
import ctypes
import logging
import os
from pathlib import Path

import pytest

from core import export as ex

HIDDEN, ARCHIVE, READONLY = 0x2, 0x20, 0x1


class FakeKernel32:
    """Attributes per path name; a file without an entry has FILE_ATTRIBUTE_ARCHIVE."""

    def __init__(self, fail_set=False, fail_get=False):
        self.attrs, self.fail_set, self.fail_get, self.calls = {}, fail_set, fail_get, []

    def GetFileAttributesW(self, path):          # noqa: N802 (Win32 name)
        self.calls.append(("get", Path(path).name))
        return -1 if self.fail_get else self.attrs.get(Path(path).name, ARCHIVE)   # ctypes c_int: -1 = INVALID

    def SetFileAttributesW(self, path, value):   # noqa: N802
        self.calls.append(("set", Path(path).name, value))
        if self.fail_set:
            return 0
        self.attrs[Path(path).name] = value
        return 1


def _fake_windows(monkeypatch, k32):
    monkeypatch.setattr(ex, "_on_windows", lambda: True)

    class WinDLL:
        kernel32 = k32
    monkeypatch.setattr(ctypes, "windll", WinDLL, raising=False)
    real = os.replace

    def replace(a, b):                    # like Windows: the moved file keeps the attributes of the temp file
        real(a, b)
        if Path(a).name in k32.attrs:
            k32.attrs[Path(b).name] = k32.attrs.pop(Path(a).name)
    monkeypatch.setattr(ex.os, "replace", replace)


@pytest.mark.skipif(os.name == "nt", reason="fake kernel32 (the real one is checked below)")
def test_r195_hidden_bit_cleared_after_replace_other_attributes_kept(tmp_path, monkeypatch):
    k32 = FakeKernel32()
    _fake_windows(monkeypatch, k32)
    real_hide = ex._hide

    def hide(p):                           # the temp file also has READONLY → only HIDDEN is cleared
        real_hide(p)
        if p.name.startswith(".sig.svg"):
            k32.attrs[p.name] |= READONLY
    monkeypatch.setattr(ex, "_hide", hide)
    (tmp_path / "sig.png").write_bytes(b"old")
    written = ex.write_outputs(tmp_path, "sig", {"PNG": b"p", "SVG": b"s", "DXF": b"d"})
    assert [p.name for p in written] == ["sig.png", "sig.svg", "sig.dxf"]
    assert ("set", ".sig.png.tmp", HIDDEN) in k32.calls                    # the temp file was hidden …
    assert k32.attrs["sig.png"] == ex.FILE_ATTRIBUTE_NORMAL                # … the saved one is not
    assert k32.attrs["sig.svg"] == READONLY
    assert k32.attrs["sig.dxf"] == ex.FILE_ATTRIBUTE_NORMAL
    assert all(not a & HIDDEN for a in k32.attrs.values())


@pytest.mark.skipif(os.name == "nt", reason="fake kernel32")
def test_r195_not_hidden_file_untouched_and_failures_only_logged(tmp_path, monkeypatch, caplog):
    k32 = FakeKernel32()
    _fake_windows(monkeypatch, k32)
    f = tmp_path / "x.png"
    f.write_bytes(b"x")
    ex._unhide(f)                                          # ARCHIVE only: nothing to change
    assert k32.calls == [("get", "x.png")]
    caplog.set_level(logging.WARNING, logger=ex.log.name)
    for k in (FakeKernel32(fail_get=True), FakeKernel32(fail_set=True)):
        k.attrs["x.png"] = HIDDEN | ARCHIVE
        _fake_windows(monkeypatch, k)
        ex._unhide(f)                                      # no exception
    assert sum("x.png" in r.getMessage() for r in caplog.records) == 2
    _fake_windows(monkeypatch, FakeKernel32(fail_set=True))
    written = ex.write_outputs(tmp_path, "sig", {"PNG": b"p"})     # a failure does not fail the save
    assert [p.read_bytes() for p in written] == [b"p"]


def test_r195_off_windows_nothing_is_called(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "_on_windows", lambda: False)
    k32 = FakeKernel32()

    class WinDLL:
        kernel32 = k32
    monkeypatch.setattr(ctypes, "windll", WinDLL, raising=False)
    ex.write_outputs(tmp_path, "sig", {"PNG": b"p"})
    assert k32.calls == []


@pytest.mark.skipif(os.name != "nt", reason="real file attributes: Windows only")
def test_r195_windows_saved_files_are_not_hidden(tmp_path):
    get = ctypes.windll.kernel32.GetFileAttributesW
    (tmp_path / "sig.svg").write_bytes(b"old")
    written = ex.write_outputs(tmp_path, "sig", {"PNG": b"p", "SVG": b"s", "DXF": b"d"})
    for p in written:
        a = get(str(p)) & 0xFFFFFFFF
        assert a != 0xFFFFFFFF and not a & HIDDEN, (p.name, hex(a))
    tmp = tmp_path / ".probe.png.tmp"                       # and _hide still hides a temp file
    tmp.write_bytes(b"x")
    ex._hide(tmp)
    assert get(str(tmp)) & HIDDEN
