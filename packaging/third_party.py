"""Remark 178: THIRD_PARTY_LICENSES.txt — the licence texts of everything the installer ships besides the
program itself (GNU GPLv3, LICENSE.txt): Python, Tcl/Tk, the PyInstaller bootloader and every runtime library
with its dependencies (requirements.txt), taken at build time from the installed packages' metadata
(``*.dist-info/licenses``, ``LICENSE*``, ``COPYING*``, ``NOTICE*`` …), so a version change brings its own texts.

    python packaging/third_party.py [OUT]       # default build/THIRD_PARTY_LICENSES.txt

packaging/build.py writes it before PyInstaller; the spec puts it next to the program, the installer next to
LICENSE.txt, and «О программе» opens it (ui/dialogs/about.py)."""
from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
FILE_NAME = "THIRD_PARTY_LICENSES.txt"
OUT = ROOT / "build" / FILE_NAME
BOOTLOADER = ("pyinstaller",)                     # its bootloader is part of SignatureExtractor.exe
_LICENSE_NAME = re.compile(r"^(licen[cs]e|copying|notice|authors|copyright)", re.IGNORECASE)
RULE = "=" * 78


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def runtime_names(req_file: Path = ROOT / "requirements.txt") -> List[str]:
    names = []
    for line in req_file.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line and not line.startswith("-"):
            names.append(re.split(r"[<>=!~;\[ ]", line)[0])
    return names


def closure(names: Iterable[str]) -> List[metadata.Distribution]:
    """The installed distributions of ``names`` and of everything they require (no extras), by name."""
    seen, out, todo = set(), [], list(names)
    while todo:
        n = _norm(todo.pop())
        if n in seen:
            continue
        seen.add(n)
        try:
            dist = metadata.distribution(n)
        except metadata.PackageNotFoundError:
            continue
        out.append(dist)
        for req in dist.requires or []:
            if "extra ==" in req:
                continue
            if ";" in req and "sys_platform" in req and "win32" not in req:
                continue
            todo.append(re.split(r"[<>=!~;\[ (]", req.strip())[0])
    return sorted(out, key=lambda d: _norm(d.metadata["Name"]))


def license_files(dist: metadata.Distribution) -> List[Tuple[str, str]]:
    """(relative name, text) of the licence files in the distribution's metadata folder."""
    found = []
    for f in dist.files or []:
        parts = Path(str(f)).parts
        if not parts or not parts[0].endswith(".dist-info"):
            continue
        name = Path(str(f)).name
        if "licenses" in parts[1:-1] or _LICENSE_NAME.match(name):
            if name.endswith((".json", ".pyc")):
                continue
            try:
                text = Path(dist.locate_file(f)).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            found.append(("/".join(parts[1:]), text))
    return sorted(found)


def licence_label(dist: metadata.Distribution) -> str:
    m = dist.metadata
    expr = m.get("License-Expression")
    if expr:
        return expr
    lic = (m.get("License") or "").strip()
    if lic and "\n" not in lic and len(lic) < 80:
        return lic
    classifiers = [c.split("::")[-1].strip() for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(classifiers) or "see the text below"


def python_licence() -> Optional[Tuple[str, str]]:
    base = Path(sys.base_prefix)
    ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    for p in (base / "LICENSE.txt", base / "Lib" / "LICENSE.txt", base / "lib" / f"python{ver}" / "LICENSE.txt"):
        if p.is_file():
            return str(p), p.read_text(encoding="utf-8", errors="replace")
    return None


def tcl_tk_licences() -> List[Tuple[str, str]]:
    """license.terms of Tcl and Tk as bundled with this Python (Windows: <python>\\tcl\\…)."""
    roots = [Path(sys.base_prefix) / "tcl"]
    try:
        import tkinter
        lib = Path(tkinter.Tcl().eval("info library"))
        roots += [lib, lib.parent]
    except Exception:          # no Tk on this build machine: reported by the caller as missing
        pass
    found, seen = [], set()
    for r in roots:
        if not r.is_dir():
            continue
        for p in sorted(r.glob("**/license.terms")):
            key = p.read_bytes()
            if key in seen:
                continue
            seen.add(key)
            found.append((str(p), p.read_text(encoding="utf-8", errors="replace")))
    return found


def build_text(strict: bool = True) -> Tuple[str, List[str]]:
    """The file's text and the list of components whose licence text was not found (``strict``: an error)."""
    dists = closure(runtime_names() + list(BOOTLOADER))
    missing = [n for n in runtime_names() + list(BOOTLOADER) if _norm(n) not in {_norm(d.metadata["Name"]) for d in dists}]
    sections, summary = [], []
    py = python_licence()
    pyver = sys.version.split()[0]
    summary.append(f"  Python {pyver} — PSF License Agreement (and the components listed in its text)")
    if py:
        sections.append((f"Python {pyver}", "PSF-2.0", [("LICENSE.txt", py[1])]))
    else:
        missing.append("Python")
    tk = tcl_tk_licences()
    try:
        import tkinter
        tkver = tkinter.Tcl().eval("info patchlevel")
    except Exception:
        tkver = "?"
    summary.append(f"  Tcl/Tk {tkver} — Tcl/Tk License (BSD-style)")
    if tk:
        sections.append((f"Tcl/Tk {tkver}", "TCL", [(Path(p).parent.name + "/license.terms", t) for p, t in tk]))
    elif not (py and "Tcl" in py[1]):
        missing.append("Tcl/Tk")
    for d in dists:
        name, ver = d.metadata["Name"], d.version
        files = license_files(d)
        label = licence_label(d)
        note = " (bootloader in SignatureExtractor.exe)" if _norm(name) in BOOTLOADER else ""
        summary.append(f"  {name} {ver} — {label}{note}")
        if files:
            sections.append((f"{name} {ver}{note}", label, files))
        else:
            missing.append(name)
    head = [
        "Signature Extractor — third-party licences",
        RULE,
        "Signature Extractor is free software under the GNU General Public License, version 3 (LICENSE.txt).",
        "It is distributed together with the following components by other authors. Their licence texts",
        "follow in full, as their authors require (generated at build time from the installed packages).",
        "",
        "Components:",
        *summary,
        "",
    ]
    body = []
    for title, label, files in sections:
        body += [RULE, title, f"Licence: {label}", RULE]
        for fname, text in files:
            body += [f"--- {fname} ---", text.rstrip("\n"), ""]
    if strict and missing:
        raise SystemExit("no licence text found for: " + ", ".join(missing))
    return "\n".join(head + body) + "\n", missing


def write(out: Path = OUT, strict: bool = True) -> Path:
    text, _ = build_text(strict)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\r\n" if sys.platform == "win32" else "\n")
    return out


if __name__ == "__main__":
    p = write(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
    print(f"{p}: {p.stat().st_size / 1e3:.0f} kB")
