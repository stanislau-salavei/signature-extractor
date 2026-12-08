"""Remark 80: Ctrl shortcuts by the physical key, so they work with any keyboard layout.

Tk names the key by the character of the current layout: with the Russian layout Ctrl+O arrives as
``Cyrillic_shcha`` and a ``<Control-o>`` binding never fires.  The key code does not depend on the layout
(Windows: the virtual-key code, VK_A…VK_Z = 65…90; X11: the hardware code of the key), so the Latin
letter is taken from the key symbol when it is Latin and from the key code otherwise."""
from __future__ import annotations

import logging
import string
import sys
import tkinter as tk
from typing import Optional

from ui.widgets.overlay import MenuPopup, Popup

log = logging.getLogger(__name__)

_X11 = dict(zip("qwertyuiop", range(24, 34), strict=True))
_X11.update(zip("asdfghjkl", range(38, 47), strict=True))
_X11.update(zip("zxcvbnm", range(52, 59), strict=True))

KEYCODES = {
    "win32": {65 + i: c for i, c in enumerate(string.ascii_lowercase)},     # VK_A … VK_Z
    "x11": {code: c for c, code in _X11.items()},                          # evdev / xfree86 key codes
}

SHIFT = 0x0001
ALT = 0x20000 if sys.platform.startswith("win") else 0x0008     # Tk: Alt = Mod1 on X11, 0x20000 on Windows


def latin_letter(keysym: str, keycode: int, windowing: str) -> Optional[str]:
    """The Latin letter of the pressed key (lower case) or None for other keys."""
    if len(keysym) == 1 and keysym.lower() in string.ascii_lowercase:
        return keysym.lower()
    return KEYCODES.get(windowing, {}).get(keycode)


def is_latin_keysym(keysym: str) -> bool:
    return len(keysym) == 1 and keysym.lower() in string.ascii_lowercase


# text fields: the standard editing shortcuts as Tk virtual events (Tk itself binds them to Latin keysyms only)
ENTRY_EVENTS = {"a": "<<SelectAll>>", "c": "<<Copy>>", "v": "<<Paste>>", "x": "<<Cut>>", "z": "<<Undo>>",
                "y": "<<Redo>>"}


class KeysMixin:
    """Remark 112 (audit B3): the keyboard of the main window (``ui.app.App``)."""

    def _bind_keys(self):
        r = self.root
        # remark 80: one handler for every Ctrl+letter, by the physical key (any keyboard layout, ui/keys.py)
        r.bind_all("<Control-KeyPress>", self._ctrl_key, add="+")
        r.bind_all("<Escape>", self._esc, add="+")
        # stage 4: ← / → switch photos of the batch (screens 2 and 3)
        r.bind_all("<Left>", lambda e: self._arrow_key(-1, e), add="+")
        r.bind_all("<Right>", lambda e: self._arrow_key(1, e), add="+")
        # remark 134: Tab / Shift+Tab over the stops of the screen (replaces Tk's own traversal, which
        # only knew the text fields), Enter / Space press the focused control, ↑/↓ for sliders and lists
        # (Tk 8.6 sends Tab as <<NextWindow>> and Shift+Tab as <<PrevWindow>>; <Tab> for older versions)
        r.bind_all("<Tab>", self._tab_key)
        r.bind_all("<<NextWindow>>", lambda e: self._tab_key(e, 1))
        r.bind_all("<<PrevWindow>>", lambda e: self._tab_key(e, -1))
        for seq in ("<Return>", "<KP_Enter>", "<space>"):
            r.bind_all(seq, self._activate_key, add="+")
        r.bind_all("<Up>", lambda e: self._focus_key("up", e), add="+")
        r.bind_all("<Down>", lambda e: self._focus_key("alt_down" if int(e.state or 0) & ALT else "down", e),
                   add="+")
        # (pages bind <ButtonPress-1> on "all" too, and the more specific sequence wins: bind both)
        r.bind_all("<ButtonPress-1>", self.kbd_focus.mouse, add="+")
        r.bind_all("<ButtonPress>", self.kbd_focus.mouse, add="+")

    def _tab_key(self, e, d=None):
        if d is None:
            d = -1 if int(getattr(e, "state", 0) or 0) & SHIFT else 1
        if Popup.current is not None and Popup.current is self.open_dialog():
            # remark 168: a dialog — Tab / Shift+Tab over its fields and buttons in visual order, with the ring
            self.kbd_focus.move(d)
            return "break"
        if Popup.current is not None:
            # menus and lists: Tk's own traversal (they have no Tab stops)
            try:
                w = e.widget
                nxt = w.tk_focusNext() if d > 0 else w.tk_focusPrev()
                if nxt is not None:
                    self.root.tk.call("tk::TabToWindow", str(nxt))
            except (tk.TclError, AttributeError, KeyError):
                log.debug("dialog Tab traversal failed", exc_info=True)
            return "break"
        self.kbd_focus.move(d)
        return "break"

    def _activate_key(self, e):
        return self.kbd_focus.activate(e)

    def _focus_key(self, name, e):
        if self.kbd_focus.key(name, e):
            return "break"
        dlg = self.open_dialog()
        if dlg is not None and name in ("up", "down") and self.kbd_focus._keyboard_target(e) is not None:
            dlg.key(-1 if name == "up" else 1)      # remark 168: ↑/↓ still scroll a dialog from its button
            return "break"
        return None

    def _arrow_key(self, d, e=None):
        if self.kbd_focus.key("right" if d > 0 else "left", e):     # remark 134: a focused group / slider
            return "break"
        if self.batch is None or self.saving or self.overlay_open() or self.page not in ("process", "export"):
            return None
        if isinstance(self.root.focus_get(), tk.Entry) or Popup.current is not None:
            return None
        self.step_photo(d)
        return "break"

    def _ctrl_key(self, e):
        """Ctrl+O open, Ctrl+S export, Ctrl+Z undo, Ctrl+Y / Ctrl+Shift+Z redo, Ctrl+V paste, Ctrl+R / Ctrl+Shift+R
        turn right / left (remark 123) — whatever the layout.  In a text field with a non-Latin layout the
        field's own Ctrl+A/C/V/X/Z/Y are sent as Tk virtual events (with a Latin layout Tk's class bindings
        already did it)."""
        try:
            ws = self.root.tk.call("tk", "windowingsystem")
        except tk.TclError:
            log.debug("windowingsystem unknown", exc_info=True)
            ws = ""
        letter = latin_letter(str(e.keysym), int(e.keycode or 0), ws)
        if letter is None:
            return None
        shift = bool(int(e.state or 0) & SHIFT)
        focus = self.root.focus_get()
        if isinstance(focus, tk.Entry) and not is_latin_keysym(str(e.keysym)) and letter in ENTRY_EVENTS:
            focus.event_generate(ENTRY_EVENTS[letter])
            return "break"
        if letter == "o":
            return self._key(self.open_file_dialog)
        if letter == "s":
            return self._key(self.go_export)
        if letter == "z":
            return self._key(self.redo if shift else self.undo, text_ok=False)
        if letter == "y":
            return self._key(self.redo, text_ok=False)
        if letter == "v":
            return self._key(self.paste_clipboard, text_ok=False)
        if letter == "r":           # remark 123: Ctrl+R turns right, Ctrl+Shift+R left (screen 2)
            return self._key(lambda: self.rotate(-1 if shift else 1), text_ok=False)
        return None

    def _key(self, fn, text_ok=True):
        if self.saving:
            return "break"
        focus = self.root.focus_get()
        if not text_ok and isinstance(focus, tk.Entry):
            return None  # let the text field handle its own undo / paste
        if Popup.current is not None and not isinstance(Popup.current, MenuPopup):
            return "break"
        fn()
        return "break"

    def _esc(self, e=None):
        if Popup.current is not None:
            getattr(Popup.current, "escape", Popup.current.close)()
            return "break"
        if self.settings_open:
            self.close_settings()
            return "break"
        if self.help_open:
            self.close_help()
            return "break"
        return None
