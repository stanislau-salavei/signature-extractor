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
lies outside the widget (Tk widgets cannot draw outside themselves).

Remark 166: a card (``focus_inside``) gets its ring inside its own bounds — the outer edge on the card
edge, radius = the card radius — so the ring is never cut by the column it scrolls in or hidden by the
neighbouring cards.  Any other ring that would leave the visible area of its parents (the window, a
scrolled column) is pulled in on that side, so the whole ring stays visible; the layout never moves."""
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


def visible_area(w) -> Tuple[float, float, float, float]:
    """Remark 166: the part of the parents of ``w`` it can be seen in, in ``w``'s logical coordinates
    (x0, y0, x1, y1): every parent clips its children, a scrolled column clips to its view."""
    x0, y0, x1, y1 = -1e9, -1e9, 1e9, 1e9
    px = py = 0.0                     # origin of w in the coordinates of node.master
    node = w
    while node is not None and getattr(node, "master", None) is not None:
        m = node.master
        if isinstance(m, ScrollArea) and node is m.inner:
            px, py = px, py - m.scroll
        elif isinstance(node, ScrollArea):
            px, py = px + node.x, py + node.y
        elif isinstance(node, Box):
            px, py = px + node.lx, py + node.ly
        else:
            try:
                px, py = px + node.winfo_x() / Scale.factor, py + node.winfo_y() / Scale.factor
            except tk.TclError:
                log.debug("visible_area: widget gone", exc_info=True)
        if isinstance(m, ScrollArea):
            mw, mh = m.view_w, m.view_h
        elif isinstance(m, Box):
            mw, mh = m.lw, m.lh
        else:
            try:
                mw, mh = m.winfo_width() / Scale.factor, m.winfo_height() / Scale.factor
            except tk.TclError:
                log.debug("visible_area: parent gone", exc_info=True)
                mw = mh = 1e9
            if mw <= 1 / Scale.factor or mh <= 1 / Scale.factor:      # not mapped yet: no limit known
                mw = mh = 1e9
        x0, y0 = max(x0, -px), max(y0, -py)
        x1, y1 = min(x1, -px + mw), min(y1, -py + mh)
        node = m
    return x0, y0, x1, y1


def ring_rect(w, part) -> Tuple[float, float, float, float, float]:
    """Remark 166: the (x, y, w, h, radius) the ring is drawn around — ``focus_rect`` moved in by EXTENT
    for a card (``focus_inside``), then pulled in on any side that would leave the visible area."""
    x, y, fw, fh, r = w.focus_rect(part)
    if getattr(w, "focus_inside", False):
        x, y, fw, fh, r = x + EXTENT, y + EXTENT, fw - 2 * EXTENT, fh - 2 * EXTENT, max(0.0, r - EXTENT)
    ax0, ay0, ax1, ay1 = visible_area(w)
    l, t, rr, b = x - EXTENT, y - EXTENT, x + fw + EXTENT, y + fh + EXTENT
    if rr - l <= ax1 - ax0 and b - t <= ay1 - ay0:     # only when the whole ring can fit at all
        dl, dt = max(0.0, ax0 - l), max(0.0, ay0 - t)
        dr, db = max(0.0, rr - ax1), max(0.0, b - ay1)
        if dl or dt or dr or db:
            x, y, fw, fh = x + dl, y + dt, fw - dl - dr, fh - dt - db
    return x, y, max(1.0, fw), max(1.0, fh), r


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
        self._saved = None              # remark 168: the page focus while a dialog is open
        FocusRingHook.manager = self
        FocusRingHook.widget = None

    # ------------------------------------------------------------------ stops
    def stops(self) -> List[Stop]:
        seen, out = set(), []
        for area in self.app.focus_areas():
            # remark 168: a list = several widgets (a dialog's) read as one area
            members = [a for a in (area if isinstance(area, (list, tuple)) else [area])
                       if a is not None and _usable(a)]
            if not members:
                continue
            items = []
            for w in (x for m in members for x in _walk(m)):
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

    def _typing_in(self, stops: List[Stop]) -> Optional[int]:
        """Index of the text-field stop whose entry has the keyboard focus (e.g. a dialog's first field)."""
        try:
            f = self.app.root.focus_get()
        except (tk.TclError, KeyError):
            log.debug("focus_get failed", exc_info=True)
            return None
        if f is None:
            return None
        for i, (w, _p) in enumerate(stops):
            if getattr(w, "entry", None) is f:
                return i
        return None

    # ------------------------------------------------------------------ dialogs (remark 168)
    def enter_dialog(self) -> None:
        """A dialog opened: keep the page focus aside (no ring under the dialog); its own stops start fresh."""
        if self._saved is None:
            self._saved = (self.current, self.visible, self._scope)
        self.current, self.visible, self._scope = None, False, None
        self._clear()

    def drop(self, widgets) -> None:
        """The focused widget is about to be destroyed (a dialog redraws its widgets): no focus, no ring."""
        if self.current is not None and any(self.current[0] is w or str(self.current[0]).startswith(str(w) + ".")
                                            for w in widgets):
            self.current, self.visible = None, False
            self._clear()

    def leave_dialog(self) -> None:
        """The dialog closed: its ring goes; the page gets its focus (and ring) back when it is still there."""
        saved, self._saved = self._saved, None
        self.current, self.visible, self._scope = None, False, None
        self._clear()
        if saved is None:
            return
        cur, visible, scope = saved
        if cur is not None and scope == self.app.focus_scope() and _usable(cur[0]):
            self.current, self.visible, self._scope = cur, visible, scope
            self.paint()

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
            i = self._typing_in(stops)      # remark 168: Tab from the field that has the caret goes on from it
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
        if not self.visible or self.current is None:
            return None
        if Popup.current is not None and Popup.current is not self.app.open_dialog():
            return None                               # a menu or a list: its own keys (remark 168: not a dialog)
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
            x, y, fw, fh, r = ring_rect(w, self.current[1])
            w.create_image(S(x - EXTENT), S(y - EXTENT), image=self._photo(fw, fh, r), anchor="nw", tags=RING_TAG)
            w.tag_raise(RING_TAG)
        except tk.TclError:
            log.debug("paint_inside failed", exc_info=True)

    def _paint_strips(self, w) -> None:
        """The parts of the ring outside the widget, on strips in its parent (above the neighbours)."""
        x, y, fw, fh, r = ring_rect(w, self.current[1])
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
