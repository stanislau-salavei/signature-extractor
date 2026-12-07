"""ui/platform_win.py: Windows integration that can be checked on any system (remark 150)."""
from __future__ import annotations

import sys
from pathlib import Path

from ui import platform_win as pw


def test_r150_explorer_by_full_path(monkeypatch):
    monkeypatch.setenv("WINDIR", r"D:\Win")
    assert pw.explorer_exe() == str(Path(r"D:\Win") / "explorer.exe")
    monkeypatch.delenv("WINDIR")
    monkeypatch.setenv("SystemRoot", r"E:\Sys")
    assert pw.explorer_exe() == str(Path(r"E:\Sys") / "explorer.exe")


def test_r150_reveal_file_starts_explorer_with_the_full_path(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("WINDIR", r"C:\Windows")
    monkeypatch.setattr(pw.subprocess, "Popen", lambda cmd, *a, **k: calls.append(cmd))
    f = tmp_path / "settings.broken-1.json"
    assert pw.reveal_file(f)
    assert calls == [f'"{Path(r"C:\Windows") / "explorer.exe"}" /select,"{f}"']
