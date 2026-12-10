"""Dialog 32 «Доступна новая версия» (stage 5) and its download state.

Remark 124 (mockups /workspace/mockups/update_notes/32n_update_notes*.png): width 480; «Версия X готова к
установке (у вас Y)» with the bracket muted; «Что изменилось» and the list of the release notes in the UI
language (core/release_notes.py), at most 188 px high — longer lists scroll with the wheel (2 px bar, fade at
the bottom); the link «Все изменения на GitHub» opens the release page and the dialog stays open.  Notes that
cannot be read → only the link.

«Скачать» keeps the dialog open: the text becomes «Скачивание… N %» with a progress bar and the only
button is «Отмена» (user decision 2026-11-18; no mockup) — normal width, right-aligned (remark 46).  The
heading, the list and the link are hidden then.  Esc = «Позже» / «Отмена»."""
from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from PIL import Image

from ui import gfx
from ui.dialogs.content import ContentDialog, _Body, wrap_runs
from ui.theme import F, S, Theme, text_width
from ui.widgets.base import Box, Control
from ui.widgets.controls import gfx_mix
from ui.widgets.scroll import ScrollArea, bar_geometry, draw_bar

BAR_H, BAR_GAP = 4, 14

# remark 124: metrics measured in the mockup HTML (/workspace/feedback/r124/SPEC.md)
WIDTH = 480
HEAD_GAP, HEAD_LH, HEAD_TO_LIST = 18, 18.2, 8     # version line → heading → list
ITEM_PX, ITEM_LH, ITEM_GAP = 14, 20.3, 6
ITEM_INDENT, DOT, DOT_X, DOT_Y = 16, 5, 2, 8
NOTES_MAX_H = 188
SCROLL_PAD = 14                                    # text column gives way to the bar when the list scrolls
BAR_RIGHT_GAP = 2.0
FADE_H = 22
LINK_GAP, LINK_LH, LINK_PX = 14, 18.2, 14
LINK_ICON, LINK_ICON_GAP, LINK_ICON_DY = 12, 6, 3.1
WHEEL_STEP = 48.0
class _Bar(Box):
    def __init__(self, master, dlg):
        super().__init__(master, bg="dialog")
        self.dlg = dlg

    def draw(self):
        w = self.lw
        self.rrect(0, 0, w, BAR_H, BAR_H / 2, "toggle_off_stroke")
        f = max(0.0, min(1.0, self.dlg.fraction))
        if f > 0:
            self.rrect(0, 0, max(BAR_H, w * f), BAR_H, BAR_H / 2, "accent")


class _UpdateBody(_Body):
    """Title and version line (ContentDialog) + the «Что изменилось» heading."""

    def draw(self):
        super().draw()
        d = self.dlg
        if d.show_notes():
            self.text(0, d.head_top() + HEAD_LH / 2, d.app.t("update.changes_title"), 14, "semibold")


class _Notes(Box):
    """The list of changes: a clipped, wheel-scrolled column (remark 124)."""

    def __init__(self, master, dlg):
        super().__init__(master, bg="dialog")
        self.dlg = dlg
        self.scroll = 0.0

    @property
    def max_scroll(self) -> float:
        return max(0.0, self.dlg.notes_content_h - self.lh)

    def wheel_handler(self, delta):
        self.scroll_to(self.scroll - delta / 120 * WHEEL_STEP)

    def scroll_to(self, v: float):
        v = max(0.0, min(float(v), self.max_scroll))
        if abs(v - self.scroll) > 0.01:
            self.scroll = v
            self.redraw()

    def draw(self):
        d = self.dlg
        y = -self.scroll
        accent = Theme.c("accent")
        for lines in d.note_lines:
            h = len(lines) * ITEM_LH
            if y + h >= 0 and y <= self.lh:
                self.put_cached(DOT_X, y + DOT_Y, ("bul", DOT, accent), lambda: gfx.circle(DOT, accent))
                for i, ln in enumerate(lines):
                    self.text(ITEM_INDENT, y + ITEM_LH * i + ITEM_LH / 2, ln, ITEM_PX)
            y += h + ITEM_GAP
        if not d.notes_scroll:
            return
        bg = Theme.c("dialog")
        if self.scroll < self.max_scroll - 0.5:
            w = self.lw
            self.put_cached(0, self.lh - FADE_H, ("fade", round(w, 2), FADE_H, bg), lambda: _fade(w, FADE_H, bg))
        g = bar_geometry(self.lw, 0.0, self.lh, 0.0, self.lh, d.notes_content_h, self.scroll,
                         rest_gap=BAR_RIGHT_GAP)
        if g:
            draw_bar(self, g, 0.0, bg, lambda x, yy, key, f: self.put_cached(x, yy, key, f))


def _fade(w: float, h: float, color: str) -> Image.Image:
    """Transparent → ``color`` from top to bottom (the list continues below)."""
    W, H = max(1, S(w)), max(1, S(h))
    r, g, b, _ = gfx.rgba(color)
    im = Image.new("RGBA", (W, H), (r, g, b, 0))
    alpha = Image.linear_gradient("L").resize((W, H))
    im.putalpha(alpha)
    return im


class _ExtLink(Control):
    """«Все изменения на GitHub ↗»: link text + the external-link glyph, hover slightly lighter."""

    def __init__(self, master, text: str, command):
        super().__init__(master, bg="dialog", command=command, cursor="hand2")
        self.label = text

    def natural_width(self) -> float:
        return text_width(self.label, LINK_PX) + LINK_ICON_GAP + LINK_ICON + 1

    def draw(self):
        c = Theme.c("link")
        if self.hover:
            c = gfx_mix(c, Theme.c(self.bg_token), 0.2)
        self.create_text(0, S(self.lh / 2), text=self.label, font=F(LINK_PX), fill=c, anchor="w")
        x = text_width(self.label, LINK_PX) + LINK_ICON_GAP
        self.put_cached(x, LINK_ICON_DY, ("ic", "open_external", LINK_ICON, c),
                        lambda: gfx.icon("open_external", LINK_ICON, c))


class UpdateDialog(ContentDialog):
    body_cls = _UpdateBody

    def __init__(self, app, version: str, on_download: Callable[[], None], on_later: Callable[[], None],
                 on_cancel: Callable[[], None], current: Optional[str] = None,
                 notes: Optional[Sequence[str]] = None, page_url: Optional[str] = None,
                 on_link: Optional[Callable[[str], None]] = None):
        self.app = app
        self.version = version
        self.on_download, self.on_later, self.on_cancel = on_download, on_later, on_cancel
        self.downloading = False
        self.fraction = 0.0
        self._bar: Optional[_Bar] = None
        self.current = current
        self.notes: List[str] = [n for n in (notes or []) if n and n.strip()]
        self.page_url = page_url
        self.on_link = on_link
        self.notes_box: Optional[_Notes] = None
        self.link: Optional[_ExtLink] = None
        self._layout_notes()
        t = app.t
        body = [(t("update.body", version=version), "normal")]
        if current:
            body.append((" " + t("update.current", current=current), "muted"))
        super().__init__(app, t("update.title"), body,
                         [(t("common.download"), "primary", None), (t("common.later"), "secondary", None)],
                         width=WIDTH, esc_index=1)

    # --------------------------------------------------------------- notes layout
    def _layout_notes(self):
        inner = WIDTH - 50 - ITEM_INDENT

        def wrap(width):
            out = []
            for n in self.notes:
                out.append(["".join(t for t, _ in ln).strip() for ln in wrap_runs([(n, "normal")], width, ITEM_PX)])
            return out

        def total(lines):
            return sum(len(x) * ITEM_LH for x in lines) + ITEM_GAP * max(0, len(lines) - 1)

        self.note_lines = wrap(inner)
        self.notes_content_h = total(self.note_lines)
        self.notes_scroll = self.notes_content_h > NOTES_MAX_H
        if self.notes_scroll:
            self.note_lines = wrap(inner - SCROLL_PAD)
            self.notes_content_h = total(self.note_lines)
        self.notes_h = min(self.notes_content_h, NOTES_MAX_H)

    def show_notes(self) -> bool:
        return bool(self.notes) and not self.downloading

    def show_link(self) -> bool:
        return bool(self.page_url) and not self.downloading

    def _text_bottom(self) -> float:
        """Bottom of the version line in body coordinates (the body box starts 25 px into the dialog)."""
        return 25 + self.title_extra + (16 + len(self.lines) * 20.3 if self.lines else 0)

    def head_top(self) -> float:
        return self._text_bottom() + HEAD_GAP

    def notes_top(self) -> float:
        return self.head_top() + HEAD_LH + HEAD_TO_LIST

    def link_top(self) -> float:
        return (self.notes_top() + self.notes_h if self.show_notes() else self._text_bottom()) + LINK_GAP

    def open_link(self):
        """The release page in the browser; the dialog stays open (remark 124)."""
        if self.page_url and self.on_link:
            self.on_link(self.page_url)

    # --------------------------------------------------------------- states
    def _activate(self, i):
        if self.closed:
            return
        if not self.downloading:
            if i == 0:
                self.start_download()
            else:
                self.close()
                self.on_later()
            return
        self.close()                      # «Отмена» while downloading
        self.on_cancel()

    def start_download(self):
        t = self.app.t
        self.downloading = True
        self.fraction = 0.0
        self.buttons_spec = [(t("common.cancel"), "secondary", None)]
        # remark 46: «Отмена» keeps the normal width of a two-button footer and sits on the right
        self.button_w = (self.width - 2 - 48 - 8) / 2
        self.esc_index = 0
        self._percent = 0
        self._set_text(0)
        self.render()
        self.on_download()

    def _set_text(self, percent: int):
        self.lines = wrap_runs([(self.app.t("update.downloading", percent=percent), "normal")], self.width - 2 - 48)

    def set_progress(self, done: int, total: int):
        if self.closed or not self.downloading:
            return
        fraction = (done / total) if total else 0.0
        percent = int(round(fraction * 100))
        if percent == getattr(self, "_percent", None):
            return                       # remark 186: redrawn only when the whole percent changes
        self._percent = percent
        self.fraction = fraction
        self._set_text(percent)
        if self.widgets:
            self.widgets[0].redraw()     # the text body
        if self._bar is not None:
            self._bar.redraw()

    # --------------------------------------------------------------- layout
    def _body_h(self):
        h = super()._body_h() + ((BAR_GAP + BAR_H) if getattr(self, "downloading", False) else 0)
        if self.show_link():
            h = 24 + self.link_top() + LINK_LH + 20
        return h

    def render(self):
        super().render()
        self._bar = None
        self.notes_box = self.link = None
        bx, by = self.px + 25, self.py + 25
        if self.show_notes():
            nb = _Notes(self.root, self)
            nb.geom(bx, by + self.notes_top(), self.pw - 50, self.notes_h)
            nb.lift()
            ScrollArea.ensure_dispatch(self.root)
            self.widgets.append(nb)
            self.notes_box = nb
        if self.show_link():
            ln = _ExtLink(self.root, self.app.t("update.all_changes"), self.open_link)
            ln.geom(bx, by + self.link_top(), ln.natural_width(), LINK_LH)
            ln.lift()
            self.widgets.append(ln)
            self.link = ln
        if self.downloading:
            x, y, w = self.px, self.py, self.pw
            by = y + 1 + 24 + 25 + self.title_extra + 16 + len(self.lines) * 20.3 + BAR_GAP
            bar = _Bar(self.root, self)
            bar.geom(x + 25, by, w - 50, BAR_H)
            bar.lift()
            self.widgets.append(bar)
            self._bar = bar
