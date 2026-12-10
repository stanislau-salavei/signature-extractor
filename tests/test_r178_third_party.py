"""Remark 178: the licence texts of the bundled third-party components are collected at build time into
THIRD_PARTY_LICENSES.txt, shipped next to LICENSE.txt and opened from «О программе»."""
import sys
from pathlib import Path

from tests.ui_helpers import current_dialog, pump

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import third_party as T  # noqa: E402


def test_r178_text_has_every_runtime_library_with_its_licence():
    text, missing = T.build_text(strict=False)
    assert set(missing) <= {"pyinstaller", "Tcl/Tk"}          # build-only / system Tk on this Linux box
    for name in ("customtkinter", "numpy", "opencv-python-headless", "pi_heif", "pillow", "potracer", "ezdxf",
                 "tkinterdnd2", "darkdetect", "pyparsing", "typing_extensions", "fonttools"):
        assert f"\n  {name} " in text, name
    assert "Python " in text and "PSF" in text
    assert "--- LICENSE-3RD-PARTY.txt ---" in text            # OpenCV's bundled code
    assert "--- licenses/LICENSES_bundled.txt ---" in text    # libheif / libde265 (LGPL) of pi-heif
    assert text.startswith("Signature Extractor — third-party licences\n")


def test_r178_build_spec_and_installer_ship_it():
    build = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
    assert "third_party.write(BUILD / third_party.FILE_NAME)" in build
    assert build.index("third_party.write") < build.index('"-m", "PyInstaller"')
    spec = (ROOT / "packaging" / "SignatureExtractor.spec").read_text(encoding="utf-8")
    assert '(str(ROOT / "build" / "THIRD_PARTY_LICENSES.txt"), ".")' in spec
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    assert 'Source: "..\\build\\THIRD_PARTY_LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion' in iss
    from core.version import THIRD_PARTY_FILE
    assert THIRD_PARTY_FILE == T.FILE_NAME


def test_r178_about_dialog_link_opens_the_file(app, tmp_path, monkeypatch):
    from ui.dialogs.about import AboutDialog
    from ui.widgets.controls import Link
    f = tmp_path / T.FILE_NAME
    f.write_text("x", encoding="utf-8")
    monkeypatch.setattr(type(app), "third_party_licenses_path", staticmethod(lambda: f))
    opened = []
    monkeypatch.setattr("ui.app.subprocess.Popen", lambda cmd, *a, **k: opened.append(cmd[-1]))
    monkeypatch.setattr("ui.app.os.startfile", lambda p, *a: opened.append(p), raising=False)      # Windows
    dlg = AboutDialog(app)
    pump(app, 10)
    links = [w for w in dlg.widgets if isinstance(w, Link)]
    lk = next(lk for lk in links if lk.label == "Лицензии сторонних компонентов")      # remark 196: not the last
    gpl = next(lk for lk in links if lk.label == "GNU GPLv3")
    assert lk.ly > gpl.ly                                       # its own row under «Лицензия GNU GPLv3»
    lk.command()
    assert opened == [str(f)]
    monkeypatch.setattr(type(app), "third_party_licenses_path", staticmethod(lambda: None))
    assert app.open_third_party_licenses() is False             # a source run without the file: nothing opens
    while current_dialog() is not None:
        current_dialog().close()
