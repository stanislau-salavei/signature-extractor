"""Build and release files: installer script, PyInstaller spec, CI workflow, pins, release notes."""
import re
from pathlib import Path

import pytest

from core import updater as U


ROOT = Path(__file__).resolve().parents[1]


# ================================================================== 84: release v1.0
def test_r84_release_is_v1_0():
    from ui import app as A
    from ui.pages import settings_page as SP
    from core import updater as U
    assert A.VERSION == "1.0.3" and A.RELEASE_TAG == "v1.0.3" and SP.RELEASE_TAG == A.RELEASE_TAG
    assert not U.is_newer("v1.0", "1.0") and U.is_newer("v1.1", "1.0") and U.is_newer("v1.0.1", "1.0")
    notes = next((p for p in (ROOT / "NOTES.md", ROOT.parent / "NOTES.md") if p.exists()), None)   # repo / local
    if notes is not None:
        assert "tag `v1.0`" in notes.read_text(encoding="utf-8")


PKG = ROOT / "packaging"


ISS = PKG / "installer.iss"


# The workflow lives in .github/workflows; until the box's GitHub token has the «workflow» scope it waits in
# packaging/ci/ (same file, moved by one commit) — the tests check whichever is there.
WF = next((p for p in (ROOT / ".github" / "workflows" / "build-installer.yml",
                       ROOT / "packaging" / "ci" / "build-installer.yml") if p.exists()),
          ROOT / ".github" / "workflows" / "build-installer.yml")


def iss_text():
    raw = ISS.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "Inno Setup needs UTF-8 with BOM for the Russian texts"
    return raw.decode("utf-8-sig").replace("\r\n", "\n")


def iss_setup():
    out, sect = {}, None
    for line in iss_text().splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            sect = s
        elif sect == "[Setup]" and "=" in s and not s.startswith(";"):
            k, v = s.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def build_mod():
    import importlib.util
    spec = importlib.util.spec_from_file_location("se_build", PKG / "build.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ================================================================== version (one place)
def test_version_one_place():
    from core import version as V
    assert V.VERSION == "1.0.3" and V.RELEASE_TAG == "v1.0.3"
    b = build_mod()
    assert b.read_version() == "1.0.3"
    import ast
    for p in ("ui/app.py", "ui/pages/settings_page.py"):
        tree = ast.parse((ROOT / p).read_text(encoding="utf-8"))
        assert any(isinstance(n, ast.ImportFrom) and n.module == "core.version" for n in tree.body), p
        assigned = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        assert not assigned & {"VERSION", "RELEASE_TAG"}, p


def test_build_helpers(tmp_path):
    b = build_mod()
    assert b.num_version("1.0") == (1, 0, 0, 0) and b.num_version("1.0.1") == (1, 0, 1, 0)
    assert b.installer_name("1.0") == "SignatureExtractor-1.0-setup.exe"
    vi = b.version_info_text("1.0.1")
    assert "filevers=(1, 0, 1, 0)" in vi and "'ProductVersion', '1.0.1'" in vi and "Stanislau Salavei" in vi
    f = tmp_path / "version.py"
    f.write_text('"""doc"""\nVERSION = "1.0"\nRELEASE_TAG = "v" + VERSION\n', encoding="utf-8")
    b.write_version("1.0.1", f)
    assert b.read_version(f) == "1.0.1" and 'RELEASE_TAG = "v" + VERSION' in f.read_text()
    with pytest.raises(SystemExit):
        b.write_version("1.0-beta", f)


def test_sha_file_is_what_the_updater_reads(tmp_path):
    b = build_mod()
    exe = tmp_path / "SignatureExtractor-1.0-setup.exe"
    exe.write_bytes(b"installer" * 1000)
    digest = b.sha256_of(exe)
    line = b.sha_line(digest, exe.name)
    assert line == f"{digest}  {exe.name}\n"
    assert U.sha_from_text(line) == digest == U.file_sha256(exe)


# ================================================================== installer
def test_iss_per_user_no_uac_and_paths():
    s = iss_setup()
    assert s["PrivilegesRequired"] == "lowest" and "PrivilegesRequiredOverridesAllowed" not in s
    assert s["DefaultDirName"] == r"{localappdata}\Programs\Signature Extractor"
    assert s["DisableDirPage"] == "yes"
    assert s["OutputBaseFilename"] == "SignatureExtractor-{#AppVersion}-setup"
    assert s["SetupIconFile"] == r"..\assets\app.ico"
    assert s["AppId"].startswith("{{") and len(s["AppId"]) == 39 and s["AppId"].endswith("}")


def test_iss_windows_10_1809_x64_only():
    s = iss_setup()
    assert s["MinVersion"] == "10.0.17763"
    assert s["ArchitecturesAllowed"] == "x64compatible"
    assert s["ArchitecturesInstallIn64BitMode"] == "x64compatible"


def test_iss_name_in_installed_apps_d9():
    t = iss_text()
    # remark 121: the name by the install language; Russian keeps the full D9 name, English is English only
    assert "ru.AppName=Извлечение подписи (Signature Extractor)" in t.splitlines()
    assert "en.AppName=Signature Extractor" in t.splitlines()
    s = iss_setup()
    assert s["AppName"] == s["UninstallDisplayName"] == "{cm:AppName}"
    assert s["AppVerName"] == "{cm:AppName} {#AppVersion}"
    assert "AppTitle" not in t


def test_iss_languages_shortcuts_and_language_argument():
    t = iss_text()
    langs = re.findall(r'^Name: "(\w+)"; MessagesFile: "([^"]+)"', t, re.M)
    assert langs == [("en", "compiler:Default.isl"), ("ru", r"compiler:Languages\Russian.isl")]  # English first
    s = iss_setup()
    assert s["ShowLanguageDialog"] == "no" and s["LanguageDetectionMethod"] == "uilanguage"
    assert "en.ShortcutName=Signature Extractor" in t and "ru.ShortcutName=Извлечение подписи" in t
    assert "en.LangArg=en" in t and "ru.LangArg=ru" in t
    icons = [l for l in t.splitlines() if l.startswith("Name: \"{auto")]
    start = [l for l in icons if "{autoprograms}" in l]
    desk = [l for l in icons if "{autodesktop}" in l]
    assert len(start) == 1 and "Tasks:" not in start[0]                   # Start menu — always
    assert len(desk) == 1 and "Tasks: desktopicon" in desk[0]               # desktop — by the check box
    for l in start + desk:
        assert 'Parameters: "--installer-language {cm:LangArg}"' in l
    assert re.search(r'^Name: "desktopicon";.*Flags: unchecked$', t, re.M)  # off by default
    assert "installer_language.txt" not in t and "[Registry]" not in t and "SetEnvironmentVariable" not in t


def test_iss_run_after_install_also_silent():
    t = iss_text()
    run = t.split("[Run]", 1)[1].strip().splitlines()
    entry = [l for l in run if l.startswith("Filename:")]
    assert len(entry) == 1
    assert "--installer-language {cm:LangArg}" in entry[0] and "postinstall" in entry[0]
    assert "skipifsilent" not in entry[0]           # D5: the new version opens after /SILENT


def test_iss_running_app_and_settings_untouched():
    """The installer and updates never touch the settings; only an interactive uninstall with «Remove settings»
    ticked removes them (remark 122, see test_iss_uninstall_remove_settings)."""
    from ui import platform_win as PW
    s = iss_setup()
    t = iss_text()
    assert f'#define AppMutexName "{PW.INSTANCE_MUTEX}"' in t and s["AppMutex"] == "{#AppMutexName}"
    assert s["CloseApplications"] == "yes"
    assert "[UninstallDelete]" not in t
    assert "{app}\\..\\" not in t
    before_code = t.split("[Code]", 1)[0]
    assert "{userappdata}" not in before_code
    code = t.split("[Code]", 1)[1]
    assert code.count("{userappdata}") == 1 and "settings.json" in code
    assert "{userappdata}" in code.split("procedure RemoveAppData;", 1)[1].split("end;", 1)[0]


def test_iss_uninstall_remove_settings():
    """Remark 122: a «Remove settings» check box (ticked) before uninstalling; silent uninstalls never ask/remove."""
    from core import logs as L
    from core import settings as S
    t = iss_text()
    lines = t.splitlines()
    for line in ("ru.RemoveSettings=Удалить настройки", "en.RemoveSettings=Remove settings",
                 "ru.RemoveButton=Удалить", "en.RemoveButton=Remove"):
        assert line in lines, line
    assert any(l.startswith("ru.RemoveSettingsNote=") and "Сохранённые подписи не удаляются" in l for l in lines)
    assert any(l.startswith("en.RemoveSettingsNote=") and "Saved signature files are not deleted" in l for l in lines)
    code = t.split("[Code]", 1)[1]
    init = code.split("function InitializeUninstall: Boolean;", 1)[1].split("\nend;", 1)[0]
    assert "RemoveSettings := False;" in init and "if not UninstallSilent then" in init
    assert "Check.Checked := True;" in code                                    # ticked by default
    step = code.split("procedure CurUninstallStepChanged", 1)[1].split("\nend;", 1)[0]
    assert "usPostUninstall" in step and "RemoveSettings and not UninstallSilent" in step
    # the same names as the program uses
    body = code.split("procedure RemoveAppData;", 1)[1].split("\nend;", 1)[0]
    assert f"{{userappdata}}\\{S.APP_DIR_NAME}'" in body
    assert "'\\settings.json'" in body and "settings_*.tmp" in body                  # core/settings.Settings.save
    assert f"'\\{L.LOG_GLOB}'" in body                                               # remark 177: every window's log + backups
    assert "'\\settings.broken-*.json'" in body                                      # remark 149 (copies of remark 128)
    assert "DeleteFile(Dir + '\\settings.lock')" in body                                 # remark 144
    # core/updater.update_dir (remark 138) and the temp folder older versions downloaded to
    assert "{localappdata}\\Signature Extractor\\updates'" in body
    assert "GetTempDir + 'SignatureExtractor-update'" in body
    # only these files: the folder goes only if empty, nothing else is deleted recursively there
    assert "RemoveDir(Dir)" in body and "DelTree(Dir," not in body
    assert body.count("DelTree(") == 5


def test_iss_license_note_with_link_no_license_page():
    """Installer polish (2026-11-20): no full licence page, a short note with a clickable link on the Welcome page."""
    s = iss_setup()
    assert "InfoBeforeFile" not in s and "LicenseFile" not in s
    assert "GNU GENERAL PUBLIC LICENSE" in (ROOT / "LICENSE").read_text(encoding="utf-8")[:200]
    t = iss_text()
    assert 'Source: "..\\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"' in t
    assert 'Source: "..\\dist\\SignatureExtractor\\*"' in t
    assert '#define LicenseUrl "https://www.gnu.org/licenses/gpl-3.0.html"' in t
    assert ("ru.LicenseNote=«Извлечение подписи» — свободная программа под лицензией GNU GPL версии 3. "
            "Полный текст: %1 и файл LICENSE в папке программы.") in t
    assert "en.LicenseNote=Signature Extractor is free software under the GNU GPL, version 3." in t
    code = t.split("[Code]", 1)[1]
    assert "TNewLinkLabel.Create" in code and "OnLinkClick := @LicenseLinkClick" in code
    assert '<a href="{#LicenseUrl}">{#LicenseUrl}</a>' in code and "ShellExecAsOriginalUser('open', Link" in code


def test_iss_wizard_pages_and_texts():
    s = iss_setup()
    t = iss_text()
    assert s["WizardStyle"] == "modern"
    assert s["DisableWelcomePage"] == "no" and s["DisableReadyPage"] == "no"
    assert s["DisableDirPage"] == "yes" and s["AlwaysShowDirOnReadyPage"] == "yes"
    assert s["AppComments"] == "{cm:AppComments}" and "ru.AppComments=" in t and "en.AppComments=" in t
    nb = "\u00a0"
    for line in ("ru.WelcomeLabel1=Установка программы «Извлечение" + nb + "подписи»",
                 "ru.WelcomeLabel2=Программа делает из фото или скана подписи чистые файлы PNG, SVG и DXF. "
                 "Всё обрабатывается на вашем компьютере.%n%nПрава администратора не нужны: "
                 "программа ставится только для вашей учётной записи.",
                 "ru.ClickNext=Нажмите «Далее», чтобы продолжить.",
                 "ru.FinishedHeadingLabel=Установка завершена",
                 "ru.FinishedLabel=Программа «Извлечение подписи» установлена. Её можно открыть из меню «Пуск».",
                 "ru.ClickFinish=Нажмите «Завершить», чтобы закрыть мастер установки.",
                 "ru.LaunchApp=Запустить программу", "en.LaunchApp=Launch the program",
                 "en.FinishedHeadingLabel=Setup is complete"):
        assert line in t.splitlines(), line
    # page texts use the short name, the window title keeps the full one with the version
    msgs = t.split("[Messages]", 1)[1].split("[CustomMessages]", 1)[0]
    assert "(Signature Extractor)" not in msgs and "[name" not in msgs
    assert ("WizardForm.Caption := FmtMessage(SetupMessage(msgSetupWindowTitle), "
            "[ExpandConstant('{cm:AppName}') + ' {#AppVersion}'])") in t
    en = [l for l in t.splitlines() if l.startswith("en.")]
    assert not any(ch in l for l in en for ch in "АЕИОУЫЭЮЯаеиоуыэюя")           # no Russian in English texts
    run = [l for l in t.split("[Run]", 1)[1].splitlines() if l.startswith("Filename:")][0]
    assert 'Description: "{cm:LaunchApp}"' in run and "unchecked" not in run       # ticked by default


def test_iss_wizard_images_all_dpi_sizes():
    from PIL import Image
    s = iss_setup()
    assert s["WizardImageFile"] == r"installer\wizard_image_ru_*.png"
    assert s["WizardSmallImageFile"] == r"installer\wizard_small_*.png"
    assert 'Source: "installer\\wizard_image_en_*.png"; Flags: dontcopy' in iss_text()
    d = PKG / "installer"
    wide = [(202, 386), (269, 515), (336, 643), (403, 772), (430, 824), (498, 953), (551, 1055)]  # Inno 6.6 table
    for lang in ("ru", "en"):
        for w, h in wide:
            with Image.open(d / f"wizard_image_{lang}_{w}x{h}.png") as im:
                assert im.format == "PNG" and im.size == (w, h)
    for n in (58, 77, 97, 116, 124, 143, 159):
        with Image.open(d / f"wizard_small_{n}x{n}.png") as im:
            assert im.format == "PNG" and im.size == (n, n) and im.mode == "RGBA"
            assert im.getpixel((0, 0))[3] == 0                    # transparent margin around the icon
    names = sorted(p.name for p in d.iterdir())
    assert len(names) == 21 and all(n.endswith(".png") for n in names)   # no mockups or other files
    for n in ('if Width <= 202', "'551x1055'"):
        assert n in iss_text()


def test_spec_onedir_icon_no_upx_no_ai():
    t = (PKG / "SignatureExtractor.spec").read_text(encoding="utf-8")
    assert "COLLECT(" in t and "exclude_binaries=True" in t           # onedir
    assert 'name="SignatureExtractor"' in t and "console=False" in t
    assert t.count("upx=False") == 2 and '"assets" / "app.ico"' in t
    assert '"i18n"' in t and '"assets"' in t and "customtkinter" in t
    assert "onnx" not in t.replace('"onnxruntime", "torch",', "")       # remark 78: no AI model
    assert "isnet" not in t.lower() and "is-net" not in t.lower()


# ================================================================== workflow (never publishes)
def test_workflow_builds_on_windows_and_only_drafts():
    t = WF.read_text(encoding="utf-8")
    assert "runs-on: windows-2025" in t and "workflow_dispatch:" in t and "pull_request:" in t   # remark 190: pinned
    assert "python packaging/build.py" in t and "actions/upload-artifact@" in t      # pinned to a commit (remark 133)
    assert "SE_SMOKE_REPORT" in t
    creates = [l for l in t.splitlines() if "gh release" in l]
    assert creates and all("--draft" in l for l in creates if "create" in l)
    assert "gh release edit" not in t and "--draft=false" not in t and "publish" not in t.replace(
        "never publishes", "").replace("Nothing is published", "").replace("presses «Publish»", "").lower()
    assert "branches: [stage-6]" not in t            # no double runs; pushes: develop (remark 179) and tags
    assert re.search(r"^permissions:\n  contents: read", t, re.M)


def test_release_notes_draft():
    t = (ROOT / "docs" / "release_notes" / "v1.0.md").read_text(encoding="utf-8")
    assert t.startswith("## Извлечение подписи 1.0\n") and "<!--" not in t      # approved, no draft marker
    assert "## Signature Extractor 1.0" in t
    assert "SignatureExtractor-1.0-setup.exe" in t and "SmartScreen" in t
    assert not re.search(r"\b[0-9a-f]{64}\b", t)     # the checksum is added by the workflow
    assert "AI" not in t.replace("AutoCAD", "") and "DirectX" not in t


def test_release_notes_v101():
    t = (ROOT / "docs" / "release_notes" / "v1.0.1.md").read_text(encoding="utf-8")
    assert t.startswith("## Извлечение подписи 1.0.1\n") and "<!--" not in t
    assert "## Signature Extractor 1.0.1" in t
    assert "SignatureExtractor-1.0.1-setup.exe" in t and "SmartScreen" in t
    assert not re.search(r"\b[0-9a-f]{64}\b", t)
    assert "AI" not in t.replace("AutoCAD", "")


def test_release_notes_v102():
    """1.0.2: the first notes with the language markers that dialog 32 reads (remark 124)."""
    from core import release_notes as RN
    t = (ROOT / "docs" / "release_notes" / "v1.0.2.md").read_text(encoding="utf-8")
    assert t.startswith("<!-- lang:ru -->\n## Извлечение подписи 1.0.2\n")
    assert "<!-- lang:en -->\n## Signature Extractor 1.0.2\n" in t
    assert re.findall(r"<!--.*?-->", t, re.S) == ["<!-- lang:ru -->", "<!-- lang:en -->"]   # no draft marker
    assert "SignatureExtractor-1.0.2-setup.exe" in t and "SmartScreen" in t
    assert not re.search(r"\b[0-9a-f]{64}\b", t)
    assert not re.search(r"(?i)remark|замечани|mockup|макет", t)       # user language, no internal numbers
    body = t + "\n\nSHA-256 (SignatureExtractor-1.0.2-setup.exe): `" + "a" * 64 + "`\n"    # as the workflow adds it
    ru, en = RN.changes(body, "ru"), RN.changes(body, "en")
    assert len(ru) == len(en) == 5
    assert ru[0].startswith("Кнопки поворота фото на 90°") and en[0].startswith("Buttons to rotate the photo by 90°")
    assert any("«Яркий синий»" in x for x in ru) and any('"Bright blue"' in x for x in en)
    assert not any(re.search(r"[A-Za-z]{4,}", x.replace("Ctrl", "").replace("Shift", "").replace("GitHub", ""))
                   for x in ru)                                            # the RU block only
    assert all("setup.exe" not in x and "SHA" not in x for x in ru + en)


# ================================================================== 99: pi-heif instead of pillow-heif
def test_r99_pi_heif_decoder_only():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    spec = (ROOT / "packaging" / "SignatureExtractor.spec").read_text(encoding="utf-8")
    assert re.search(r"^pi-heif\b", req, re.M) and "pillow-heif" not in req
    assert 'collect_submodules("pi_heif")' in spec and "collect_submodules(\"pillow_heif\")" not in spec


# ================================================================== 94: exact versions for the build
def test_r94_constraints_pin_every_requirement():
    pins = {}
    for line in (ROOT / "packaging" / "constraints-win.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            name, _, ver = line.partition("==")
            assert ver and re.fullmatch(r"[0-9][0-9A-Za-z.]*", ver), line
            pins[name.lower().replace("_", "-")] = ver
    for f in ("requirements.txt", "requirements-dev.txt", "packaging/requirements-build.txt"):
        for line in (ROOT / f).read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line and not line.startswith(("-r", "-c")):
                name = re.split(r"[<>=!~ ]", line)[0].lower().replace("_", "-")
                assert name in pins, (f, name)
    wf = (ROOT / ".github" / "workflows" / "build-installer.yml").read_text(encoding="utf-8")
    assert "--require-hashes --no-deps -r packaging/requirements-win.lock" in wf     # remark 133 (tests/test_build_pins.py)


# ================================================================== 98, 104, 105: smaller build; D7, D8
def test_r98_r104_r105_spec_excludes():
    spec = (ROOT / "packaging" / "SignatureExtractor.spec").read_text(encoding="utf-8")
    assert '"opencv_videoio_ffmpeg" not in b[0].lower()' in spec and spec.index("a.binaries = [") < spec.index("COLLECT(")
    for ext in ("**/*.c", "**/*.pyx", "**/*.pxd", "**/*.pyi", "**/*.h", "**/tests/**"):
        assert f'"{ext}"' in spec
    assert '"PIL.AvifImagePlugin", "PIL._avif"' in spec
    assert "AI" not in spec and "remark 78" not in spec                    # D8: no stale AI comments
    assert '"onnxruntime", "torch",' in spec                               # the excludes themselves stay
    wf = (ROOT / ".github" / "workflows" / "build-installer.yml").read_text(encoding="utf-8")
    assert "opencv_videoio_ffmpeg*" in wf and "_avif*" in wf               # checked in the built program


def test_d7_pytest_not_a_runtime_requirement():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "pytest" not in req
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "-r requirements.txt" in dev and re.search(r"^pytest\b", dev, re.M)


# ================================================================== 148: Dependabot
def test_r148_dependabot_weekly_into_develop():
    cfg = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    blocks = cfg.split("- package-ecosystem: ")[1:]
    eco = {b.split("\n", 1)[0].strip('"'): b for b in blocks}
    assert set(eco) == {"pip", "github-actions"}
    for b in eco.values():
        assert 'target-branch: "develop"' in b and 'interval: "weekly"' in b and "groups:" in b
    assert 'directory: "/packaging"' in eco["pip"]
    build = (ROOT / "packaging" / "requirements-build.txt").read_text(encoding="utf-8")
    assert "-c constraints-win.txt" in build          # Dependabot finds the exact versions through it


# ================================================================== 179, 190: CI on develop, hardening
def _run_blocks(t):
    """The ``run:`` scripts of the workflow (single line or ``|`` block)."""
    lines, out, i = t.splitlines(), [], 0
    while i < len(lines):
        m = re.match(r"^(\s*)(- )?run: ?(.*)$", lines[i])
        if m:
            ind = len(m.group(1)) + (2 if m.group(2) else 0)
            body = [m.group(3)] if m.group(3) not in ("|", "") else []
            i += 1
            while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > ind):
                body.append(lines[i])
                i += 1
            out.append("\n".join(body))
            continue
        i += 1
    return out


def test_r179_push_to_develop_tests_and_builds_unsigned():
    t = WF.read_text(encoding="utf-8")
    on = t.split("\npermissions:", 1)[0]
    assert re.search(r"push:\n    branches: \[develop\]", on) and 'tags: ["v*"]' in on
    # signing and the draft release stay tag-only; the screenshots are skipped on a push
    assert "if: startsWith(github.ref, 'refs/tags/v')\n        shell: pwsh\n        env:\n          UPDATE_SIGNING_KEY" in t
    assert t.count("github.event_name != 'push'") == 2


def test_r190_no_expression_pasted_into_a_script_and_tcl_retry():
    t = WF.read_text(encoding="utf-8")
    blocks = _run_blocks(t)
    assert len(blocks) >= 10
    for b in blocks:
        assert "${{" not in b, b
    tests = t.split("- name: Tests (the whole suite, remark 146)", 1)[1].split("\n      - name:", 1)[0]
    assert tests.count("python -m pytest -q -p no:cacheprovider -ra --durations=10") == 2   # one retry only
    assert 'Select-String -Path $log -Pattern "init\\.tcl" -Quiet' in tests and "::warning title=Tcl init.tcl flake::" in tests
    assert "exit $code" in tests
    assert 'Get-ChildItem (Join-Path $env:APPDATA "Signature Extractor") -Filter "signature_extractor*.log"' in t   # 177
    assert "THIRD_PARTY_LICENSES.txt is not in the build" in t                                                  # 178
