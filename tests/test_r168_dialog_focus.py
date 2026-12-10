"""Remark 168: in every dialog the buttons (and links, the check box) are Tab stops in visual order together
with the text fields, with the fully visible ring of remark 166; Enter / Space press the focused one."""
import pytest

from ui import focus as FM
from ui.dialogs.about import AboutDialog
from ui.dialogs.color_dialog import CustomColorDialog
from ui.dialogs.content import ContentDialog
from ui.dialogs.formats_help import HelpWindow
from ui.dialogs.sizes import SizeDialog, confirm_delete_size
from ui.dialogs.update import UpdateDialog
from ui.widgets.base import FocusRingHook
from tests.ui_helpers import current_dialog, fresh_app, pump

SZ = {"id": "a1", "name": "Штамп", "w_mm": 30, "h_mm": 10}


@pytest.fixture(params=["light", "dark"])
def app(tmp_path, request):
    with fresh_app(tmp_path, size="1280x768", theme=request.param) as a:
        a.root.focus_force()
        pump(a, 20)
        yield a


def _tab(app, back=False):
    w = app.root.focus_get() or app.root
    w.event_generate("<Shift-Tab>" if back else "<Tab>")
    pump(app, 10)
    return app.kbd_focus.current


def _name(w):
    lab = getattr(w, "label", None)
    return type(w).__name__ + (f":{lab}" if isinstance(lab, str) and lab else "")


def _round(app, dlg, limit=30):
    """Tab once round the dialog: names of the stops, each ring checked against the visible area."""
    seen, out = [], []
    for _ in range(limit):
        st = _tab(app)
        assert st is not None
        if st in seen:
            break
        seen.append(st)
        w, part = st
        assert w in dlg.widgets or any(str(w).startswith(str(d) + ".") for d in dlg.widgets)
        out.append(_name(w))
        if w.focus_ring:
            x, y, fw, fh, _r = FM.ring_rect(w, part)
            ax0, ay0, ax1, ay1 = FM.visible_area(w)
            assert x - FM.EXTENT >= ax0 and y - FM.EXTENT >= ay0
            assert x + fw + FM.EXTENT <= ax1 and y + fh + FM.EXTENT <= ay1
            assert FocusRingHook.widget is w and w.find_withtag(FM.RING_TAG)
    return out


def _open(app, fn):
    dlg = fn()
    pump(app, 40)
    if app.root.focus_get() is None:
        dlg.cv.focus_force()
        pump(app, 10)
    return dlg


def _close(app):
    if current_dialog() is not None:
        app._esc()
        pump(app, 20)
    assert current_dialog() is None
    assert not app.kbd_focus._strips and FocusRingHook.widget is None


def test_r168_every_dialog_has_its_buttons_as_stops_in_visual_order(app):
    t = app.t
    nop = lambda *a: None
    cases = [
        (lambda: SizeDialog(app), ["TextBox", "TextBox", "Button:Сохранить", "Button:Отмена", "TextBox"]),
        (lambda: confirm_delete_size(app, SZ), ["Button:Удалить", "Button:Отмена"]),
        (lambda: CustomColorDialog(app, None, nop), ["TextBox"] * 5 + ["Button:Отмена", "Button:Добавить"]),
        (lambda: ContentDialog(app, t("template.save.title"), "", [(t("common.save"), "primary", nop),
                               (t("common.cancel"), "secondary", None)], field={"label": t("common.name"), "value": "x"}),
         ["Button:Сохранить", "Button:Отмена", "TextBox"]),
        (lambda: ContentDialog(app, t("file_exists.title"), "a.png", [(t("file_exists.keep_both"), "primary", nop),
                               (t("common.replace"), "secondary", nop), (t("common.cancel"), "secondary", nop)],
                               width=560, check=t("batch.apply_all"), esc_index=2),
         ["CheckRow", f"Button:{t('file_exists.keep_both')}", "Button:Заменить", "Button:Отмена"]),
        (lambda: AboutDialog(app), [f"Link:{t('settings.source_code')}", f"Link:{t('settings.release_notes')}",
                                    "Link:GNU GPLv3", f"Link:{t('about.third_party')}", f"Link:{t('common.show_log')}", f"Button:{t('settings.report_issue')}",
                                    "Button:ОК"]),
        (lambda: UpdateDialog(app, "1.1.0", nop, nop, nop, current="1.0.2", notes=["A", "B"],
                              page_url="https://example.org"),
         [f"_ExtLink:{t('update.all_changes')}", "Button:Скачать", "Button:Позже"]),
        (lambda: HelpWindow.open(app), [f"Button:{t('common.got_it')}"]),
    ]
    for fn, expect in cases:
        dlg = _open(app, fn)
        names = _round(app, dlg)
        # (a dialog that opens with the caret in a field: the first Tab goes on to the next stop)
        assert names == expect, names
        _close(app)


def test_r168_enter_and_space_press_the_focused_button_escape_closes(app):
    got = []
    mk = lambda: ContentDialog(app, "Q", "", [("A", "primary", lambda: got.append("A")),
                                              ("B", "secondary", lambda: got.append("B"))], esc_index=None)
    _open(app, mk)
    assert _name(_tab(app)[0]) == "Button:A"
    assert _name(_tab(app)[0]) == "Button:B"
    w = app.kbd_focus.current[0]
    w.event_generate("<Return>")
    pump(app, 20)
    assert current_dialog() is None and got == ["B"]
    _open(app, mk)
    _tab(app)
    app.kbd_focus.current[0].event_generate("<space>")
    pump(app, 20)
    assert current_dialog() is None and got == ["B", "A"]
    _open(app, mk)
    _tab(app)
    app.kbd_focus.current[0].event_generate("<Escape>")
    pump(app, 20)
    assert current_dialog() is None and got == ["B", "A"]
    assert not app.kbd_focus._strips


def test_r168_shift_tab_and_the_size_dialog_save_from_the_button(app):
    app.open_settings()
    pump(app, 100)
    dlg = _open(app, lambda: SizeDialog(app))
    dlg.boxes["name"].entry.focus_force()
    pump(app, 10)
    w, _ = _tab(app, back=True)                     # from «Название» back to «Отмена»
    assert _name(w) == "Button:Отмена"
    w, _ = _tab(app, back=True)
    assert _name(w) == "Button:Сохранить"
    for k, v in (("name", "Штамп"), ("w", "30"), ("h", "10")):
        dlg.boxes[k].entry.delete(0, "end")
        dlg.boxes[k].entry.insert(0, v)
    w.event_generate("<Return>")
    pump(app, 30)
    assert current_dialog() is None
    assert any(s.get("name") == "Штамп" for s in app.settings.get("custom_sizes"))


def test_r168_enter_in_a_dialog_field_still_applies(app):
    got = []
    dlg = _open(app, lambda: ContentDialog(app, "Name", "", [("OK", "primary", lambda v: got.append(v)),
                                                             ("Cancel", "secondary", None)],
                                           field={"label": "N", "value": "abc"}))
    dlg.textbox.entry.focus_force()
    pump(app, 10)
    dlg.textbox.entry.event_generate("<Return>")
    pump(app, 20)
    assert current_dialog() is None and got == ["abc"]


def test_r168_resize_redraws_the_dialog_without_a_ring_left_behind(app):
    dlg = _open(app, lambda: confirm_delete_size(app, SZ))
    _tab(app)
    assert app.kbd_focus._strips
    dlg.render()
    pump(app, 10)
    assert not app.kbd_focus._strips and app.kbd_focus.current is None
    _close(app)
