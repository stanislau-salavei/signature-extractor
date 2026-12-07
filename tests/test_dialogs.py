"""ui/dialogs/*: in-window dialogs, the colour dialog, text wrapping."""
import time
from pathlib import Path

import pytest
from tests.ui_helpers import has_display



ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ 24, 25: in-window dialogs
def test_no_child_windows_left():
    assert not (ROOT / "ui" / "dialogs" / "child.py").exists()
    fh = pytest.importorskip("ui.dialogs.formats_help")
    cd = pytest.importorskip("ui.dialogs.color_dialog")
    from ui.dialogs.content import ContentDialog
    assert issubclass(fh.HelpWindow, ContentDialog) and issubclass(cd.CustomColorDialog, ContentDialog)


def test_dialogs_stay_inside_the_main_window(app_small):
    """Remarks 24, 25: help, colour and confirmation dialogs are drawn in the window, not as OS windows."""
    import tkinter as tk
    from tests.ui_helpers import current_dialog, descendants, pump
    from ui.dialogs.color_dialog import CustomColorDialog
    from ui.dialogs.content import ContentDialog
    from ui.dialogs.formats_help import HelpWindow
    a = app_small
    for open_one in (lambda: HelpWindow.open(a, "formats"), lambda: CustomColorDialog(a, None, lambda n, h: None),
                     lambda: ContentDialog(a, "t", "b", [("OK", "primary", None)]), a.open_settings, a.open_help):
        open_one()
        pump(a, 50)
        assert not [w for w in descendants(a.root) if isinstance(w, tk.Toplevel)]
        while current_dialog() is not None:
            current_dialog().close()
    a.close_help()
    a.close_settings()


def test_rgb_fields_fit_255(settings_app):
    """Remark 33: «255» and the «×» fit in the R, G and B fields of the real dialog."""
    from tests.ui_helpers import current_dialog
    from ui.dialogs.color_dialog import CustomColorDialog
    from ui.theme import text_width
    from ui.widgets.controls import TextBox
    dlg = CustomColorDialog(settings_app, None, lambda n, h: None)
    try:
        w = dlg.rgb_layout()[0]
        assert [f.lw for f in dlg.f_rgb] == [w] * 3
        assert w >= 11 + text_width("255", 13) + TextBox.CLEAR_AREA
    finally:
        while current_dialog() is not None:
            current_dialog().close()


def test_rgb_layout(settings_app):
    from ui.dialogs.color_dialog import CustomColorDialog
    from ui.theme import text_width
    w, xs, hex_w = CustomColorDialog.rgb_layout(None)
    assert w >= 11 + text_width("255", 13) + 30 and 64 <= w <= 72
    assert xs[2] + w == 398 and xs[1] - xs[0] == w + 8 and 20 + hex_w + 10 == xs[0]


def test_wrap_keeps_glued_punctuation_with_its_word():
    if not has_display():
        pytest.skip("no X display")
    import tkinter as tk
    from ui.dialogs.content import wrap_runs
    from ui.theme import text_width
    r = tk.Tk()
    try:
        runs = [("aaa bbb ccc ", "normal"), ("«_»", "semibold"), (".", "normal")]
        w = text_width("aaa bbb ccc ", 14) + text_width("«_»", 14, "semibold") + 1   # «_» fits, "." doesn't
        lines = wrap_runs(runs, w, 14)
        assert lines[-1] == [("«_»", "semibold"), (".", "normal")]
        assert wrap_runs([("hello world foo bar", "normal")], 60, 14)[0] == [("hello ", "normal")]
    finally:
        r.destroy()


"""Remarks 46–58 (2026-11-18, «Вноси правки»): update «Отмена» width (46), Settings colour card (47),
«Требует внимания» for doubts (48), help texts (49), «Толщина DXF» (50), Export card order (51), blue ink
over a stamp (52), a separate flourish (53), DPI 72 (54), print / stamp next to blue ink (55, 56),
crossed strokes in the auto frame (57), swatches wrap + «Удалить цвет» on screen 3 (58)."""


def pump(app, ms=50, until=None, timeout=10.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def test_r46_cancel_button_normal_width_on_the_right(app):
    from ui.dialogs.update import UpdateDialog
    from ui.widgets.controls import Button
    dlg = UpdateDialog(app, "1.1", lambda: None, lambda: None, lambda: None)
    pump(app, 30)
    two = [w for w in dlg.widgets if isinstance(w, Button)]
    w2 = two[0].lw
    dlg.start_download()
    pump(app, 30)
    btns = [w for w in dlg.widgets if isinstance(w, Button)]
    assert len(btns) == 1 and abs(btns[0].lw - w2) < 1.0
    assert abs((btns[0].lx + btns[0].lw) - (two[1].lx + two[1].lw)) < 1.0     # right edge as «Позже»
    dlg.close()
