"""Remark 134: keyboard focus — Tab / Shift+Tab order, the focus ring, Enter / Space and ←/→ in groups.

Agreed with the mockups (/workspace/mockups/r134_focus, not in the repository):

* ring: 2 px ``focus_outer`` (#1A1A1A light, #FFFFFF dark) with a 1 px ``focus_inner`` line inside it
  (#FFFFFF / #000000), 2 px from the control; radius = the control radius + 2 inside, + 4 outside;
* text fields get no ring (the accent line, the caret and the selected text show the focus);
* a group (Авто / Вручную, the preview background, the До / После handle) is one stop, ←/→ inside it;
  the header steps are separate stops, the active step is skipped; «Тонкая настройка» = the card header;
* order by areas: header → toolbar → preview → right panel → bottom, wrapping around; disabled and
  hidden controls are skipped; no ring when a screen opens, the first Tab puts it on the first stop;
* a mouse click hides the ring; Enter / Space press the focused control.

A widget takes part through the ``focus_*`` methods of :class:`ui.widgets.base.Box`.  The ring is an
image item on the focused widget (inside its bounds) plus thin strips in its parent for the part that
lies outside the widget (Tk widgets cannot draw outside themselves)."""
from __future__ import annotations

import logging
import tkinter as tk
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageTk

from ui.theme import S, Scale, Theme
from ui.widgets.base import Box, FocusRingHook
from ui.widgets.scroll import ScrollArea

log = logging.getLogger(__name__)

GAP = 2.0           # control → ring
WIDTH = 2.0         # dark (light in the dark theme) ring
INNER = 1.0         # contrasting line on the inside of the ring
EXTENT = GAP + WIDTH
ROW_TOLERANCE = 12  # logical px: stops whose centres differ less are on one row (left → right)
RING_TAG = "se_focus_ring"
SUPERSAMPLE = 4

Stop = Tuple[Box, object]


def ring_image(w: float, h: float, r: float) -> Image.Image:
    """RGBA ring around a ``w`` × ``h`` (logical px) control of radius ``r``; the image is EXTENT larger
    on every side.  Outside → in: WIDTH px focus_outer, INNER px focus_inner, then transparent."""
    W, H = max(1, S(w + 2 * EXTENT)), max(1, S(h + 2 * EXTENT))
    k = SUPERSAMPLE
    f = Scale.factor * k
    big = Image.new("RGBA", (W * k, H * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)

    def rr(inset, fill):
        t = inset * f
        x1, y1 = W * k - 1 - t, H * k - 1 - t
        if x1 > t and y1 > t:
            d.rounded_rectangle((t, t, x1, y1), radius=max(0.0, (r + EXTENT - inset) * f), fill=fill)

    rr(0, Theme.c("focus_outer"))
    rr(WIDTH, Theme.c("focus_inner"))
    rr(WIDTH + INNER, (0, 0, 0, 0))
    return big.resize((W, H), Image.Resampling.BOX)       # area average: no ringing on the 1 px line


def _walk(w):
    yield w
    try:
        kids = w.winfo_children()
    except tk.TclError:
        log.debug("focus walk: widget gone", exc_info=True)
        return
    for c in kids:
        yield from _walk(c)


def _usable(w) -> bool:
    try:
        return bool(w.winfo_exists() and w.winfo_viewable() and getattr(w, "visible", True))
    except tk.TclError:
        log.debug("focus: widget state unknown", exc_info=True)
        return False


def layout_pos(w) -> Tuple[float, float]:
    """Logical position of ``w`` in the window as laid out — a scrolled column counts unscrolled, so the
    order does not change when Tab scrolls it."""
    x = y = 0.0
    node = w
    while node is not None and node.master is not None:
        m = node.master
        if isinstance(m, ScrollArea) and node is m.inner:
            pass                                      # the scroll offset
        elif isinstance(node, ScrollArea):
            x, y = x + node.x, y + node.y
        elif isinstance(node, Box):
            x, y = x + node.lx, y + node.ly
        else:
            try:
                x, y = x + node.winfo_x() / Scale.factor, y + node.winfo_y() / Scale.factor
            except tk.TclError:
                log.debug("layout_pos: widget gone", exc_info=True)
        node = m
    return x, y


def reading_order(items: List[Tuple[Stop, float, float]]) -> List[Stop]:
    """Rows top → bottom (centres within ROW_TOLERANCE), left edges left → right inside a row.
    ``items`` = (stop, left x, centre y)."""
    items = sorted(items, key=lambda it: (it[2], it[1]))
    rows, row_y, row = [], None, -1
    for st, cx, cy in items:
        if row_y is None or cy - row_y > ROW_TOLERANCE:
            row, row_y = row + 1, cy
        rows.append((row, cx, st))
    return [st for _, _, st in sorted(rows, key=lambda t: (t[0], t[1]))]


class FocusManager:
    def __init__(self, app):
        self.app = app
        self.current: Optional[Stop] = None
        self.visible = False            # the ring is shown (focus came from the keyboard)
        self._scope = None
        self._strips: List[tk.Canvas] = []
        self._photos = {}
        FocusRingHook.manager = self
        FocusRingHook.widget = None

    # ------------------------------------------------------------------ stops
    def stops(self) -> List[Stop]:
        seen, out = set(), []
        for area in self.app.focus_areas():
            if area is None or not _usable(area):
                continue
            items = []
            for w in _walk(area):
                if w in seen:
                    continue
                seen.add(w)
                if not isinstance(w, Box) or not _usable(w):
                    continue
                try:
                    parts = w.focus_parts()
                except Exception:
                    log.exception("focus_parts failed in %s", type(w).__name__)
                    continue
                if not parts:
                    continue
                rx, ry = layout_pos(w)
                for p in parts:
                    x, y, fw, fh, _r = w.focus_rect(p)
                    items.append(((w, p), rx + x, ry + y + fh / 2))
            out += reading_order(items)
        return out

    def _index(self, stops: List[Stop], st: Optional[Stop]) -> Optional[int]:
        if st is None:
            return None
        for i, (w, p) in enumerate(stops):
            if w is st[0] and p == st[1]:
                return i
        return None

    def move(self, d: int) -> Optional[Stop]:
        """Tab (``d`` = 1) / Shift+Tab (−1): the next stop, wrapping around."""
        stops = self.stops()
        if not stops:
            self.reset()
            return None
        cur = self.current if self._scope == self.app.focus_scope() else None
        i = self._index(stops, cur)
        if i is None:
            i = 0 if d > 0 else len(stops) - 1
        else:
            i = (i + d) % len(stops)
        self.focus(stops[i])
        return stops[i]

    def focus(self, st: Stop, ring: bool = True) -> None:
        self.current = st
        self._scope = self.app.focus_scope()
        self.visible = ring
        w, part = st
        try:
            w.focus_enter(part)
        except tk.TclError:
            log.debug("focus_enter failed", exc_info=True)
        self.ensure_visible(w, part)
        self.paint()

    def reset(self) -> None:
        """A screen opened (or closed): no focus, no ring."""
        self.current = None
        self.visible = False
        self._scope = None
        self._clear()

    def hide_ring(self) -> None:
        if self.visible:
            self.visible = False
            self._clear()

    # ------------------------------------------------------------------ keys
    def _keyboard_target(self, e=None) -> Optional[Stop]:
        from ui.widgets.overlay import Popup          # overlay imports the widgets; keep this module light
        if not self.visible or self.current is None or Popup.current is not None:
            return None
        w, part = self.current
        if not _usable(w) or not w.focus_ring:        # text fields keep their own keys
            return None
        if self._scope != self.app.focus_scope():
            return None
        if e is not None:
            src = getattr(e, "widget", None)
            if src is not w and src is not self.app.root:   # e.g. Enter in a dialog that has just closed
                return None
        return w, part

    def activate(self, e=None):
        st = self._keyboard_target(e)
        if st is None:
            return None
        w, part = st
        w.focus_activate(part)
        return "break"

    def key(self, name: str, e=None):
        """←/→/↑/↓ on the focused control (a group, a slider, a list); True when it used the key."""
        st = self._keyboard_target(e)
        if st is None:
            return False
        w, part = st
        try:
            return bool(w.focus_key(part, name))
        except Exception:
            log.exception("focus_key failed in %s", type(w).__name__)
            return False

    def mouse(self, e) -> None:
        """A click hides the ring; Tab then goes on from the clicked control (when it is a stop)."""
        self.hide_ring()
        w = getattr(e, "widget", None)
        while w is not None and not isinstance(w, str):
            if isinstance(w, Box):
                try:
                    parts = w.focus_parts()
                except Exception:
                    log.debug("focus_parts failed", exc_info=True)
                    parts = []
                if parts == [None]:
                    self.current = (w, None)
                    self._scope = self.app.focus_scope()
                    return
            w = getattr(w, "master", None)

    # ------------------------------------------------------------------ scrolling
    @staticmethod
    def ensure_visible(w, part) -> None:
        """A stop in a scrolled column is scrolled into view (8 px margin)."""
        try:
            _x, y, _w, h, _r = w.focus_rect(part)
        except Exception:
            log.debug("focus_rect failed", exc_info=True)
            return
        node = w
        while node is not None:
            m = getattr(node, "master", None)
            if isinstance(m, ScrollArea) and node is m.inner:
                top, bottom = y - EXTENT - 8, y + h + EXTENT + 8
                if top < m.scroll:
                    m.scroll_to(top)
                elif bottom > m.scroll + m.view_h:
                    m.scroll_to(bottom - m.view_h)
                return
            y += getattr(node, "ly", 0.0)
            node = m

    # ------------------------------------------------------------------ painting
    def _photo(self, w, h, r):
        key = (round(w, 2), round(h, 2), r, Theme.mode, Scale.factor)
        p = self._photos.get(key)
        if p is None:
            if len(self._photos) > 64:
                self._photos.clear()
            p = self._photos[key] = ImageTk.PhotoImage(ring_image(w, h, r))
        return p

    def _clear(self) -> None:
        old = FocusRingHook.widget
        FocusRingHook.widget = None
        if old is not None:
            try:
                old.delete(RING_TAG)
            except tk.TclError:
                log.debug("ring item gone", exc_info=True)
        for s in self._strips:
            try:
                s.destroy()
            except tk.TclError:
                log.debug("ring strip gone", exc_info=True)
        self._strips = []

    def paint(self) -> None:
        self._clear()
        if not self.visible or self.current is None:
            return
        w, part = self.current
        if not _usable(w) or not w.focus_ring:
            return
        FocusRingHook.widget = w
        self.paint_inside(w)
        self._paint_strips(w)

    def paint_inside(self, w) -> None:
        """The ring item on the widget itself (again after each redraw of the widget)."""
        if self.current is None or self.current[0] is not w:
            return
        try:
            w.delete(RING_TAG)
            x, y, fw, fh, r = w.focus_rect(self.current[1])
            w.create_image(S(x - EXTENT), S(y - EXTENT), image=self._photo(fw, fh, r), anchor="nw", tags=RING_TAG)
            w.tag_raise(RING_TAG)
        except tk.TclError:
            log.debug("paint_inside failed", exc_info=True)

    def _paint_strips(self, w) -> None:
        """The parts of the ring outside the widget, on strips in its parent (above the neighbours)."""
        x, y, fw, fh, r = w.focus_rect(self.current[1])
        photo = self._photo(fw, fh, r)
        ox, oy = S(x - EXTENT), S(y - EXTENT)
        pw, ph = photo.width(), photo.height()
        ww, wh = max(1, S(w.lx + w.lw) - S(w.lx)), max(1, S(w.ly + w.lh) - S(w.ly))
        y0, y1 = max(oy, 0), min(oy + ph, wh)
        pieces = []
        if oy < 0:
            pieces.append((ox, oy, pw, -oy))
        if oy + ph > wh:
            pieces.append((ox, wh, pw, oy + ph - wh))
        if ox < 0 and y1 > y0:
            pieces.append((ox, y0, -ox, y1 - y0))
        if ox + pw > ww and y1 > y0:
            pieces.append((ww, y0, ox + pw - ww, y1 - y0))
        bg = Theme.c(w.bg_token)
        px, py = S(w.lx), S(w.ly)
        for sx, sy, sw, sh in pieces:
            if sw <= 0 or sh <= 0:
                continue
            c = tk.Canvas(w.master, highlightthickness=0, bd=0, bg=bg, takefocus=0, width=sw, height=sh)
            c.create_image(ox - sx, oy - sy, image=photo, anchor="nw")
            c.place(x=px + sx, y=py + sy, width=sw, height=sh)
            c.tk.call("raise", c._w)
            c.focus_strip = True
            self._strips.append(c)
