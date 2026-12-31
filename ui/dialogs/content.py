"""ContentDialog (04, 20, 29, 30, 31, 34, 43): smoke over the window, panel radius 8,
body padding 24 24 20 (title 20/600 lh 25, gap 16, text 14 lh 20.3), footer 81 with equal buttons."""
from __future__ import annotations

import logging
import time
import tkinter as tk
from typing import Callable, List, Optional, Sequence, Tuple

from PIL import Image, ImageTk

from ui import gfx
from ui.theme import S, Theme, elide, text_width
from ui.widgets.base import Box, FocusRingHook, Tooltip
from ui.widgets.controls import Button, CheckRow, TextBox
from ui.widgets.overlay import DIALOG_SHADOW, Popup, _paste_clip, grab_window

log = logging.getLogger(__name__)


def wrap_runs(runs: Sequence[Tuple[str, str]], width: float, px: float = 14) -> List[List[Tuple[str, str]]]:
    """Greedy word wrap of (text, weight) runs into lines of runs.  A word split between runs (e.g. bold
    «_» + ".") moves to the next line as a whole, so punctuation never starts a line on its own."""
    words: List[List[Tuple[str, str]]] = []
    open_word = False
    for text, weight in runs:
        parts = text.split(" ")
        for i, wd in enumerate(parts):
            token = wd if i == len(parts) - 1 else wd + " "
            if not token:
                continue
            if not open_word:
                words.append([])
            words[-1].append((token, weight))
            open_word = not token.endswith(" ")
    lines: List[List[Tuple[str, str]]] = [[]]
    cur_w = 0.0
    for word in words:
        ww = sum(text_width(tk, px, wt) for tk, wt in word)
        if cur_w + ww > width and cur_w > 0 and "".join(tk for tk, _ in word).strip():
            lines.append([])
            cur_w = 0.0
            word = [(word[0][0].lstrip(), word[0][1])] + word[1:]
            ww = sum(text_width(tk, px, wt) for tk, wt in word)
        for token, weight in word:
            if not token:
                continue
            if lines[-1] and lines[-1][-1][1] == weight:
                lines[-1][-1] = (lines[-1][-1][0] + token, weight)
            else:
                lines[-1].append((token, weight))
        cur_w += ww
    return lines


TITLE_LH = 26


class _Body(Box):
    def __init__(self, master, dlg):
        super().__init__(master, bg="dialog")
        self.dlg = dlg

    def draw(self):
        d = self.dlg
        for i, ln in enumerate(d.title_lines):
            self.text(0, 12.5 + TITLE_LH * i, ln, 20, "semibold")
        y = 25 + d.title_extra + 16
        for line in d.lines:
            x = 0.0
            for text, weight in line:
                # remark 124: a «muted» run is regular text in the muted colour («(у вас 1.0.1)»)
                self.text(x, y + 10.15, text, 14, weight, color="muted" if weight == "muted" else "text")
                x += text_width(text, 14, weight)
            y += 20.3
        if d.field_label:
            self.text(0, y + 8, d.field_label, 13)
        if d.rows:
            # 47: file list — bg #F3F3F3-like chip, stroke, radius 4, rows 36 (pad 0 12), dividers
            y += 14
            lw = self.dlg.width - 50
            lh = 2 + len(d.rows) * 36 + (len(d.rows) - 1)
            self.rrect(0, y, lw, lh, 4, "chip", "card_stroke")
            ry = y + 1
            for i, (name, size) in enumerate(d.rows):
                if i:
                    self.create_rectangle(S(1), S(ry), S(lw - 1), S(ry) + max(1, S(1)), width=0,
                                          fill=Theme.c("divider_bg"))
                    ry += 1
                sw = text_width(size, 13.5)
                self.text(13, ry + 18, elide(name, lw - 26 - sw - 12, 13.5), 13.5)
                self.text(lw - 13, ry + 18, size, 13.5, color="muted", anchor="e")
                ry += 36


class ContentDialog(Popup):
    body_cls = _Body              # remark 124: dialog 32 draws more under the text
    dims_title = True             # remark 202
    closes_on_resize = False      # remark 197: survives a resize / maximize, re-rendered once it settles

    def __init__(self, app, title: str, body, buttons: Sequence[Tuple[str, str, Optional[Callable]]],
                 width: float = 420, field: Optional[dict] = None, on_close=None,
                 check: Optional[str] = None, rows: Optional[Sequence[Tuple[str, str]]] = None,
                 esc_index: Optional[int] = None):
        """``body`` = str or [(text, weight), ...]. ``field`` = {label, value, on_ok(text)->bool}.
        ``check`` = label of a checkbox row under the text (44); button callbacks then get its value.
        ``rows`` = [(name, right text)] list box under the text (47)."""
        Tooltip.cancel(None)
        super().__init__(app, on_close)
        km = FocusRingHook.manager
        if km is not None:
            km.enter_dialog()           # remark 168: the dialog's buttons and fields are the Tab stops
        self.title = title
        # stage 5 (51): a long title («Удалить размер «…»?») wraps; lines 26 apart
        self.title_lines = ["".join(t for t, _ in ln).rstrip() for ln in
                            wrap_runs([(title, "semibold")], width - 50, 20)] if title else [""]
        self.title_extra = TITLE_LH * (len(self.title_lines) - 1)
        runs = [(body, "normal")] if isinstance(body, str) else list(body)
        self.lines = wrap_runs(runs, width - 2 - 48) if body else []
        self.field_label = field.get("label") if field else None
        self.buttons_spec = list(buttons)
        self.width = width
        self.field = field
        self.check_label = check
        self.esc_index = esc_index    # Esc = this button (e.g. «Отмена» that must reach its callback)
        self.checked = False
        self.rows = list(rows or [])[:8]   # long lists are cut to 8 rows (window height)
        self.button_w = getattr(self, "button_w", None)   # fixed width → buttons right-aligned
        self.widgets: List[tk.Widget] = []
        # Enter = the blue (primary) button; the first one if none is blue (remark 128: «Открыть папку» | «ОК»)
        self.enter_index = next((i for i, b in enumerate(self.buttons_spec) if b[1] in ("primary", "danger")), 0)
        self.cv.bind("<Return>", lambda e: self._activate(self.enter_index))
        self.render()
        # remark 197: only a change of the window SIZE re-snapshots the backdrop (a move needs nothing: the
        # backdrop is the client area); one debounced job, so a drag of the title bar is never fought
        self._win_size = (self.root.winfo_width(), self.root.winfo_height())
        self._resnap_job = None
        self.root.bind("<Configure>", self._on_resize, add="+")
        self._sync_title()

    def _body_h(self):
        h = 24 + 25 + self.title_extra + (16 + len(self.lines) * 20.3 if self.lines else 0)
        if self.field:
            h += 16 + 16 + 8 + 32  # gap + label line + gap + entry
        if self.check_label:
            h += 16 + 20
        if self.rows:
            h += 14 + 2 + len(self.rows) * 36 + (len(self.rows) - 1)
        return h + 20

    def render(self):
        old_text = None
        tb = getattr(self, "textbox", None)
        if self.field and tb is not None and tb in self.widgets:
            old_text = tb.get()
        W, H = self.app.width(), self.app.height()
        w = self.width
        body_h = self._body_h()
        h = 1 + body_h + 81 + 1
        # centred in the whole window incl. the 32 px title bar, as in the mockups
        x, y = round((W - w) / 2, 1), round(max(8, (H - h) / 2 - 16), 1)
        self.px, self.py, self.pw, self.ph = x, y, w, h
        img = self.backdrop.copy()
        smoke = Image.new("RGBA", img.size, (0, 0, 0, int(255 * (0.5 if Theme.dark() else 0.3))))
        img.alpha_composite(smoke)
        pad = 60
        sh = gfx.shadow_box(w, h, 8, DIALOG_SHADOW, pad)
        _paste_clip(img, sh, S(x - pad), S(y - pad))
        panel = gfx.rrect(w, h, 8, Theme.c("dialog"), Theme.c("dialog_stroke"))
        _paste_clip(img, panel, S(x), S(y))
        foot = gfx.rrect(w - 2, 81, 7, Theme.c("dialog_foot"), corners=(False, False, True, True))
        _paste_clip(img, foot, S(x + 1), S(y + 1 + body_h))
        line = Image.new("RGBA", (S(x + w - 1) - S(x + 1), max(1, S(1))), gfx.rgba(Theme.c("divider_bg")))
        _paste_clip(img, line, S(x + 1), S(y + 1 + body_h))
        self._imgs = [ImageTk.PhotoImage(img)]
        km = FocusRingHook.manager
        if km is not None and self.widgets:
            km.drop(self.widgets)       # remark 168: the widgets are made anew (resize): no ring left behind
        self.cv.delete("all")
        self.cv.create_image(0, 0, image=self._imgs[0], anchor="nw")
        for wd in self.widgets:
            wd.destroy()
        self.widgets.clear()
        body = self.body_cls(self.root, self)
        body.geom(x + 25, y + 25, w - 50, body_h - 44)
        body.lift()
        self.widgets.append(body)
        if self.field:
            value = self.field.get("value", "") if old_text is None else old_text
            tb = TextBox(self.root, self.app, value, width=w - 50, bg="dialog",
                         apply_button=False, on_apply=lambda t: self._activate(0) or True)
            fy = y + 1 + 24 + 25 + self.title_extra + (16 + len(self.lines) * 20.3 if self.lines else 0) + 16 + 16 + 8
            tb.geom(x + 25, fy, w - 50, 32)
            tb.lift()
            self.widgets.append(tb)
            self.textbox = tb
            self.root.after(10, lambda: (tb.entry.focus_set(), tb.entry.select_range(0, "end")))
        if self.check_label:
            cy = y + 1 + 24 + 25 + self.title_extra + (16 + len(self.lines) * 20.3 if self.lines else 0) + 16
            cb = CheckRow(self.root, self.check_label, checked=self.checked, bg="dialog",
                          command=lambda v: setattr(self, "checked", v))
            cb.geom(x + 25, cy - 1, min(w - 50, 28 + text_width(self.check_label, 14) + 4), 22)
            cb.lift()
            self.widgets.append(cb)
        n = len(self.buttons_spec)
        inner = w - 2 - 48
        bw = (inner - 8 * (n - 1)) / n if not self.button_w else self.button_w
        bx0 = x + 1 + 24 if not self.button_w else x + w - 1 - 24 - n * bw - 8 * (n - 1)
        by = y + 1 + body_h + 25
        for i, (label, kind, _cb) in enumerate(self.buttons_spec):
            b = Button(self.root, label, kind=kind, bg="dialog_foot", command=lambda i=i: self._activate(i), pad=10)
            b.geom(bx0 + i * (bw + 8), by, bw, 32)
            b.lift()
            self.widgets.append(b)
        if not self.field:
            self.cv.focus_set()

    RESNAP_MS = 150         # remark 203: final snapshot after the last size change
    LIVE_MS = 30            # remark 203: first frame starts soon; later size changes don't postpone it
    RESNAP_PAINT_MS = 40    # remark 197: the window repaints itself without the dialog in this time

    def _on_resize(self, e):
        if self.closed or e.widget is not self.root:
            return
        size = (e.width, e.height)
        if size == self._win_size:
            return                  # remark 197: a pure move (title-bar drag) — nothing to redo
        self._win_size = size
        self._last_resize = time.monotonic()
        self._resize_dirty = True
        if self._resnap_job is None:
            self._resize_frames = 0
            self._resnap_job = self.root.after(self.LIVE_MS, self._resnap)
        elif self._settling:
            # the previous frame is already on screen: start the next live frame now
            self.root.after_cancel(self._resnap_job)
            self._settling = False
            self._resnap_job = self.root.after(self.LIVE_MS, self._resnap)
        # otherwise a capture is already running: it checks _resize_dirty when it ends

    _settling = False
    _resize_dirty = False
    _resize_frames = 0

    def _resnap(self):
        """Remark 197: hide the dialog and let the normal event loop repaint the window under it — no nested
        event-loop update (inside Windows' move / size loop it fought the drag) — then grab and re-render."""
        self._resnap_job = None
        if self.closed:
            return
        for wd in self.widgets:
            wd.place_forget()
        area = getattr(self, "area", None)          # help dialog: its scrolling area is not in self.widgets
        if area is not None:
            area.place_forget()
            area.bar.place_forget()
        self.cv.place_forget()
        self._resnap_job = self.root.after(self.RESNAP_PAINT_MS, self._regrab)

    def _regrab(self):
        self._resnap_job = None
        if self.closed:
            return
        self._resize_dirty = False
        self.root.update_idletasks()
        self.backdrop = grab_window(self.root)
        self.cv.place(x=0, y=0, relwidth=1, relheight=1)
        self.cv.tk.call("raise", self.cv._w)
        self.render()
        self._resize_frames += 1
        if self.backdrop.size != (self.root.winfo_width(), self.root.winfo_height()):
            self._resize_dirty = True
        if self._resize_dirty:
            self._resnap_job = self.root.after(self.LIVE_MS, self._resnap)
        else:
            self._settling = True
            self._resnap_job = self.root.after(self.RESNAP_MS, self._settle)

    def _settle(self):
        """Remark 203: the resize has ended.  Several live frames → one last snapshot of the settled layout."""
        self._resnap_job = None
        self._settling = False
        if self.closed:
            return
        idle = (time.monotonic() - self._last_resize) * 1000
        if idle < self.RESNAP_MS - 5:
            self._settling = True
            self._resnap_job = self.root.after(max(1, int(self.RESNAP_MS - idle)), self._settle)
            return
        if self._resize_frames > 1:
            self._resize_frames = -1                 # the next frame becomes 0 → ends without another final one
            self._resnap()

    def focus_widgets(self) -> list:
        """Remark 168: what Tab goes over — the dialog's widgets (fields, check box, links, buttons)."""
        extra = [a for a in (getattr(self, "area", None),) if a is not None]
        return list(self.widgets) + extra

    def after_close(self):
        km = FocusRingHook.manager
        if km is not None:
            km.leave_dialog()

    def escape(self):
        if self.esc_index is not None:
            self._activate(self.esc_index)
        else:
            self.close()

    def _press(self, e):
        pass  # modal: clicks outside do nothing

    def _activate(self, i):
        if self.closed:
            return
        label, kind, cb = self.buttons_spec[i]
        if self.field and i == 0 and cb is not None:
            ok = cb(self.textbox.get())
            if ok is False:
                return
            self.close()
            return
        self.close()
        if cb:
            if self.check_label:
                v = self.checked
                self.root.after(1, lambda: cb(v))
            else:
                self.root.after(1, cb)

    def close(self):
        self._settling = False
        if getattr(self, "_resnap_job", None) is not None:
            try:
                self.root.after_cancel(self._resnap_job)
            except tk.TclError:
                log.debug("ContentDialog.close: after_cancel failed", exc_info=True)
            self._resnap_job = None
        for wd in self.widgets:
            try:
                wd.destroy()
            except tk.TclError:
                log.debug("ContentDialog.close: tk.TclError caught", exc_info=True)   # remark 81
        self.widgets.clear()
        super().close()
