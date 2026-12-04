"""ui/keys.py: keyboard shortcuts, any keyboard layout, Esc."""
import time
from types import SimpleNamespace

import pytest



# ================================================================== 80: keyboard layouts
def test_r80_latin_letter_from_key_code():
    from ui import keys as K
    assert K.latin_letter("o", 32, "x11") == "o" and K.latin_letter("O", 0, "win32") == "o"
    # Russian layout: the key of O gives «щ», of S «ы», of Z «я», of Y «н», of V «м»
    for sym, x11, vk, letter in (("Cyrillic_shcha", 32, 79, "o"), ("Cyrillic_yeru", 39, 83, "s"),
                                 ("Cyrillic_ya", 52, 90, "z"), ("Cyrillic_en", 29, 89, "y"), ("Cyrillic_em", 55, 86, "v")):
        assert K.latin_letter(sym, x11, "x11") == letter
        assert K.latin_letter(sym, vk, "win32") == letter
    assert K.latin_letter("Escape", 9, "x11") is None and K.latin_letter("F1", 112, "win32") is None


def _ev(keysym, keycode, shift=False):
    return SimpleNamespace(keysym=keysym, keycode=keycode, state=0x4 | (0x1 if shift else 0))


def test_r80_shortcuts_with_russian_layout(app, monkeypatch):
    from ui import keys as K
    close_all()
    app.go_home()
    pump(app, 30)
    ws = app.root.tk.call("tk", "windowingsystem")
    code = {c: k for k, c in K.KEYCODES[ws].items()} if ws in K.KEYCODES else None
    if code is None:
        pytest.skip("unknown windowing system")
    calls = []
    monkeypatch.setattr(app, "open_file_dialog", lambda: calls.append("open"))
    monkeypatch.setattr(app, "go_export", lambda: calls.append("export"))
    monkeypatch.setattr(app, "undo", lambda: calls.append("undo"))
    monkeypatch.setattr(app, "redo", lambda: calls.append("redo"))
    monkeypatch.setattr(app, "paste_clipboard", lambda: calls.append("paste"))
    app.root.focus_set()
    pump(app, 20)
    for sym, letter, shift in (("Cyrillic_shcha", "o", False), ("Cyrillic_yeru", "s", False), ("Cyrillic_ya", "z", False),
                               ("Cyrillic_en", "y", False), ("Cyrillic_YA", "z", True), ("Cyrillic_em", "v", False),
                               ("o", "o", False)):
        assert app._ctrl_key(_ev(sym, code[letter], shift)) == "break"
    assert calls == ["open", "export", "undo", "redo", "redo", "paste", "open"]
    assert app._ctrl_key(_ev("Cyrillic_a", code["f"])) is None        # Ctrl+F: not a shortcut


def test_r80_text_field_editing_with_russian_layout(app):
    import tkinter as tk
    from ui import keys as K
    ws = app.root.tk.call("tk", "windowingsystem")
    if ws not in K.KEYCODES:
        pytest.skip("unknown windowing system")
    code = {c: k for k, c in K.KEYCODES[ws].items()}
    e = tk.Entry(app.root)
    e.place(x=0, y=0)
    got = []
    for ev in ("<<SelectAll>>", "<<Copy>>", "<<Paste>>", "<<Cut>>"):
        e.bind(ev, lambda _e, ev=ev: got.append(ev), add="+")
    e.focus_force()
    pump(app, 50, until=lambda: app.root.focus_get() is e, timeout=2)
    if app.root.focus_get() is not e:
        e.destroy()
        pytest.skip("no keyboard focus on this display")
    for sym, letter in (("Cyrillic_ef", "a"), ("Cyrillic_es", "c"), ("Cyrillic_em", "v"), ("Cyrillic_che", "x")):
        assert app._ctrl_key(_ev(sym, code[letter])) == "break"
    assert got == ["<<SelectAll>>", "<<Copy>>", "<<Paste>>", "<<Cut>>"]
    # a Latin layout is left to Tk's own Entry bindings (no second copy)
    assert app._ctrl_key(_ev("c", code["c"])) is None and len(got) == 4
    e.destroy()


def test_r80_bound_by_one_layout_independent_handler(app):
    b = app.root.bind_all("<Control-KeyPress>")
    assert "_ctrl_key" in b or b
    for seq in ("<Control-o>", "<Control-s>", "<Control-z>", "<Control-v>"):
        assert not app.root.bind_all(seq), seq        # no per-character bindings left


def pump(app, ms=50, until=None, timeout=15.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def close_all():
    from ui.widgets.overlay import Popup
    while Popup.current is not None:
        Popup.close_current()


def pump_s5(app, ms=50, until=None, timeout=10.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


def popups():
    from ui.widgets.overlay import Popup
    return Popup


def close_all_s5():
    P = popups()
    while P.current is not None:
        P.close_current()


def settings(app):
    close_all_s5()
    if not app.settings_open:
        app.open_settings()
    pump_s5(app, 60)
    sp = app.settings_page
    sp.c_sizes.is_open = True
    sp.sync()
    pump_s5(app, 30)
    return sp


# ------------------------------------------------------------------ 6. Esc
def test_esc_in_field_then_page(app):
    sp = settings(app)
    box = sp.name_box
    box.entry.focus_force()
    pump_s5(app, 30)
    box.entry.insert("end", "_x")
    r = box._esc()
    assert r == "break" and app.settings_open and "_x" not in box.entry.get()
    assert app.root.focus_get() is not box.entry
    app._esc()
    assert not app.settings_open
    # a dialog over Settings: Esc closes only the dialog
    app.open_settings()
    pump_s5(app, 30)
    sp._confirm_reset()
    app._esc()
    assert popups().current is None and app.settings_open
    app._esc()
    assert not app.settings_open
    app.open_help("start")
    pump_s5(app, 30)
    app._esc()
    assert not app.help_open
    assert app._esc() is None                         # screen 1: Esc does not close the window
    assert app.root.winfo_exists()
