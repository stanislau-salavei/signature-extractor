"""Repository-wide rules: ruff, dead code, lazy imports, every caught error is logged."""
import ast
import dataclasses
import inspect
from pathlib import Path

import pytest

from core import processing as P


ROOT = Path(__file__).resolve().parents[1]


def test_r78_no_ai_in_code_settings_and_requirements():
    assert "ai" not in {f.name for f in dataclasses.fields(P.ProcessParams)}
    assert "ai_alpha" not in inspect.signature(P.process).parameters
    assert not (ROOT / "core" / "ai.py").exists()
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "onnx" not in req and "is-net" not in req and "directml" not in req
    from core import settings as S
    assert "ai_default" not in S.DEFAULT_SETTINGS and "gpu_acceleration" not in S.DEFAULT_SETTINGS
    from core import batch as B
    assert list(inspect.signature(B.process_job).parameters) == ["job", "state", "photo"]


def test_r81_every_caught_error_is_logged():
    """All `except` blocks of the app log (or re-raise); only an empty queue (end of polling) is not an error."""
    levels = {"debug", "info", "warning", "error", "exception", "critical"}
    bad, total = [], 0
    for f in sorted(list((ROOT / "core").glob("*.py")) + list((ROOT / "ui").rglob("*.py")) + [ROOT / "main.py"]):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ExceptHandler):
                continue
            total += 1
            if node.type is not None and ast.unparse(node.type) == "queue.Empty":
                continue
            ok = any(isinstance(s, ast.Raise) or (isinstance(s, ast.Call) and isinstance(s.func, ast.Attribute)
                                                  and s.func.attr in levels)
                     for s in ast.walk(ast.Module(body=node.body, type_ignores=[])))
            if not ok:
                bad.append(f"{f.relative_to(ROOT)}:{node.lineno}")
    assert total > 90 and bad == [], bad


def _uses(tree, names):
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} & names


def test_r91_real_photo_tests_skip_without_the_photos():
    """Every test that reads R48 / ZIP4 / SAMPLE3 / PRIVATE has a skipif marker or calls pytest.skip."""
    local = {"R48", "ZIP4", "SAMPLE3", "PRIVATE"}
    bad = []
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        helpers = {n.name for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("test_")
                   and _uses(n, local)}
        for n in tree.body:
            if not (isinstance(n, ast.FunctionDef) and n.name.startswith("test_")):
                continue
            calls = {c.func.id for c in ast.walk(n) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
            if not (_uses(n, local) or calls & helpers):
                continue
            marked = any("skip" in ast.unparse(d) or "needs_" in ast.unparse(d) for d in n.decorator_list)
            skips = "pytest.skip" in ast.unparse(n)
            if not (marked or skips):
                bad.append(f"{f.name}::{n.name}")
    assert bad == []


# ================================================================== 106–109, 111, A14: dead code
def test_r106_unused_core_functions_removed():
    from core import batch as B, processing as P
    assert not hasattr(P, "detect_ink") and not hasattr(P, "_chroma") and hasattr(P, "detect_ink_ex")
    assert not hasattr(B.Batch, "no_dpi_items")
    assert "Test hook" in P.load_image_bytes.__doc__


def test_r107_unused_ui_members_removed():
    from ui import theme, updates
    from ui.pages import export_page, settings_page
    from ui.widgets import controls
    assert not hasattr(export_page.ExportPage, "delete_color")
    assert not hasattr(settings_page.SettingsPage, "reveal_about") and not hasattr(settings_page, "_ver")
    assert not hasattr(theme, "Sf") and not hasattr(controls.Toggle, "label_width")
    assert not hasattr(updates, "last_result")
    assert not any(hasattr(c, "set_labels") for c in vars(controls).values() if isinstance(c, type))


def test_r107_unused_members_absent_on_the_live_window(settings_app):
    from ui.pages import import_page
    sp = settings_app.settings_page
    assert not [n for n in ("lic_y", "right_w", "size_menu", "color_menu") if hasattr(sp, n)]
    assert not hasattr(settings_app, "_sys_dark") and not hasattr(import_page.ImportPage, "_spin_job")
    assert not hasattr(settings_app.import_page, "_spin_job")


def test_r108_test_hooks_marked():
    from core import batch as B
    from ui.dialogs import formats_help
    from ui.widgets import scroll
    assert "Test hook" in B.SaveSession.finished.__doc__
    assert "Test hook" in formats_help.card_titles.__doc__
    assert "Test hook" in scroll.BarMixin.thumb_rect.__doc__ and "Test hook" in scroll.BarMixin.arrows_shown.__doc__


def test_r109_no_pending_skipped(app):
    from core.state import AppState
    assert not hasattr(AppState(), "pending_skipped") and not hasattr(app, "pending_skipped")


def test_r111_unused_icons_removed():
    icons = ROOT / "assets" / "icons"
    for n in ("chev_down_combo", "gpu", "hc_ai", "info_filled", "minimize", "sparkle"):
        assert not (icons / f"{n}.png").exists(), n
    assert list(icons.glob("help_*.png"))


def test_a14_one_scrollbar_mixin():
    from ui.widgets import batch, scroll
    assert issubclass(scroll.ScrollBar, scroll.BarMixin) and issubclass(batch._HBar, scroll.BarMixin)
    for cls in (scroll.ScrollBar, batch._HBar):
        assert "thumb_rect" not in cls.__dict__ and "_thumb" not in cls.__dict__


# ================================================================== 118: small findings A7–A13
def test_a7_a11_unused_constants_and_parameters_removed():
    import inspect
    from core import export, processing, ruling, tinted
    from ui.dialogs import color_dialog, formats_help
    from ui.pages import settings_page
    from ui.widgets import controls, overlay
    for mod, names in ((export, ["CELL_PADDING_MM"]), (processing, ["THICKNESS_RANGE"]), (ruling, ["RULE_SPAN"]),
                       (tinted, ["SOFT", "SEED_AT", "SEED_MM2"]), (color_dialog, ["BOARD_H"]),
                       (formats_help, ["FOOT_H", "PAD_B"]), (settings_page, ["COLOR_COMBO_MIN", "COLOR_COMBO_MAX"]),
                       (overlay, ["SEPARATOR"])):
        for n in names:
            assert not hasattr(mod, n), (mod.__name__, n)
    assert "start_rgb" not in inspect.signature(color_dialog.CustomColorDialog.__init__).parameters
    assert "compact_text" not in inspect.signature(controls.ToolButton.__init__).parameters
    assert "translucent_track" not in inspect.signature(controls.Segmented.__init__).parameters
    from ui import app as A
    assert "force" not in inspect.signature(A.App.layout).parameters


def test_a8_a9_a10_ruff_clean():
    import shutil
    import subprocess
    ruff = shutil.which("ruff") or str(Path(__import__("sys").executable).with_name("ruff"))
    if not Path(ruff).exists():
        pytest.fail("ruff is required for this test: pip install -r requirements-dev.txt (remark 130)")
    r = subprocess.run([ruff, "check", "--no-cache", "--select", "F401,F841,B023,SIM222,RUF034", "core", "ui"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    files = ["core/tinted.py", "ui/pages/export_page.py"] + [f"ui/pages/export/{n}" for n in ("cards.py", "preview_box.py",
                                                                                         "save_flow.py")]
    import ast
    for f in files:                                                    # no branch on a constant (dead code)
        tree = ast.parse((ROOT / f).read_text(encoding="utf-8"))
        consts = [n.lineno for n in ast.walk(tree) if isinstance(n, (ast.If, ast.IfExp, ast.While))
                  and isinstance(n.test, ast.Constant) and not isinstance(n, ast.While)]
        assert consts == [], f


def test_a13_repository_urls_in_one_place():
    from core import updater as U, version as V
    from ui import app as A
    from ui.pages import settings_page as SP
    assert V.REPO_URL == "https://github.com/" + V.REPO_SLUG and V.API_LATEST.startswith("https://api.github.com/repos/" + V.REPO_SLUG)
    assert A.REPO_URL == SP.REPO_URL == V.REPO_URL and U.API_LATEST == V.API_LATEST
    assert A.LICENSE_URL == SP.LICENSE_URL == V.LICENSE_URL
    for f in list((ROOT / "core").glob("*.py")) + list((ROOT / "ui").rglob("*.py")):
        if f.name != "version.py":
            t = f.read_text(encoding="utf-8")
            assert "stanislau-salavei/signature-extractor" not in t and "gpl-3.0.html" not in t, f


def test_c9_heif_and_updater_imported_lazily():
    import subprocess
    import sys
    code = ("import sys; import core.processing as P; a = 'pi_heif' in sys.modules; P.heif_available(); "
            "print(a, 'pi_heif' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert out == ["False", "True"]
    from ui import app as A
    assert isinstance(A.App.__dict__["updates"], property)


# ================================================================== 113, 115, 118 B9
def test_r113_named_layout_and_thresholds():
    from core import processing as P
    from core import tinted as T
    from ui import theme
    from ui.pages import import_page as I
    assert theme.HEADER_H == 64 and theme.ACTION_BAR_H == 64
    assert (I.DROP_TILE, I.DROP_CONTENT_H, I.BUSY_CONTENT_H) == (84, 191, 112)
    assert (P.COLOR_CHROMA, P.INK_CHROMA_MIN, P.MIN_INK_PX, P.INK_SAMPLE_PX) == (14.0, 10.0, 60, 40000)
    assert (T.SMALL_SIDE_PX, T.PAPER_MIN_PX, T.INNER_MIN_PX) == (400, 100, 200)


def test_b9_zip_strict():
    pytest.importorskip("subprocess")
    import shutil
    import subprocess
    import sys
    ruff = shutil.which("ruff") or str(Path(sys.executable).with_name("ruff"))
    if not Path(ruff).exists():
        pytest.fail("ruff is required for this test: pip install -r requirements-dev.txt (remark 130)")
    r = subprocess.run([ruff, "check", "--select", "B905", "--output-format", "concise", "core", "ui"], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


# ================================================================== 114: imports at the top
def test_r114_lazy_imports_only_heavy_platform_or_cycles():
    import shutil
    import subprocess
    import sys
    ruff = shutil.which("ruff") or str(Path(sys.executable).with_name("ruff"))
    if not Path(ruff).exists():
        pytest.fail("ruff is required for this test: pip install -r requirements-dev.txt (remark 130)")
    r = subprocess.run([ruff, "check", "--no-cache", "--preview", "--select", "PLC0415", "--output-format", "concise",
                        "core", "ui"], cwd=ROOT, capture_output=True, text=True)
    allowed = ("potrace", "ezdxf", "pi_heif", "ui.updates", "ctypes", "winreg", "darkdetect", "PIL",
               "core.tinted", "core import tinted", "ui.dialogs.content import wrap_runs", "ui.widgets.overlay import")
    for line in r.stdout.splitlines():
        if not line.startswith(("core", "ui")):
            continue
        f, n = line.split(":")[:2]
        if f.replace("\\", "/") == "ui/smoke.py":      # the smoke test checks that the build can import them
            continue
        code = (ROOT / f).read_text(encoding="utf-8").splitlines()[int(n) - 1]
        assert any(a in code for a in allowed), line
