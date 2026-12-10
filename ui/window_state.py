"""The window size and closing the window (remarks 92, 127); mixed into ``ui.app.App`` (remark 136)."""
from __future__ import annotations

import logging
import sys

import customtkinter as ctk

from core import window_geom as WG

from ui import platform_win
from ui.dialogs.content import ContentDialog
from ui.widgets.overlay import Popup

log = logging.getLogger("ui.app")   # the log lines keep the name they had before remark 136

CLIENT_W, CLIENT_H = 1280, 768      # 1280 × 800 together with the 32 px title bar (mockups)
MIN_W, MIN_H = 1024, 648            # 1024 × 680 window


class WindowStateMixin:
    # ------------------------------------------------------------------ window size (remark 92)
    def _window_scale(self) -> float:
        try:
            return float(ctk.ScalingTracker.get_window_scaling(self.root)) or 1.0
        except Exception:
            log.warning("_window_scale: Exception caught", exc_info=True)   # remark 115
            return 1.0

    def _apply_initial_geometry(self):
        """Size and maximized state from the last launch; the position is not remembered — centred in the
        work area; a size larger than the current screen is reduced to fit."""
        scale = self._window_scale()
        w, h, x, y, maxi, mw, mh = WG.initial_geometry(
            self.settings.get("window"), platform_win.work_area(self.root), platform_win.frame_extra(self.root),
            scale, (CLIENT_W, CLIENT_H), (MIN_W, MIN_H))
        self.root.minsize(mw, mh)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self._normal_size = (w, h)
        self._start_maximized = maxi
        self._was_maximized = maxi

    def is_maximized(self) -> bool:
        try:
            if sys.platform.startswith("win"):
                return self.root.state() == "zoomed"
            # X11 (development only): without a window manager the attribute may not be applied
            return bool(int(self.root.attributes("-zoomed"))) or bool(getattr(self, "_x11_zoomed", False))
        except Exception:
            log.debug("is_maximized: Exception caught", exc_info=True)
            return False

    def set_maximized(self, on: bool):
        try:
            if sys.platform.startswith("win"):
                self.root.state("zoomed" if on else "normal")
            else:
                self._x11_zoomed = bool(on)
                self.root.attributes("-zoomed", bool(on))
        except Exception:
            log.warning("set_maximized: Exception caught", exc_info=True)
        self._was_maximized = bool(on)

    def _track_window(self, e):
        try:
            st = self.root.state()
        except Exception:
            log.debug("_track_window: Exception caught", exc_info=True)
            return
        if st not in ("normal", "zoomed"):           # minimized: keep what was known before
            return
        maxi = self.is_maximized()
        self._was_maximized = maxi
        if not maxi and e.width > 1 and e.height > 1:
            sc = self._window_scale()
            self._normal_size = (e.width / sc, e.height / sc)

    def save_window_state(self):
        """Remember the normal size and the maximized flag (logical px) in settings.json."""
        try:
            w, h = getattr(self, "_normal_size", (CLIENT_W, CLIENT_H))
            val = WG.to_saved(w, h, getattr(self, "_was_maximized", False))
            if self.settings.get("window") != val:
                self.settings.set("window", val)
        except Exception:
            log.warning("save_window_state: Exception caught", exc_info=True)

    def _on_close(self):
        """× / Alt+F4 (remark 127: asks first when processed signatures are not saved)."""
        self.confirm_close(self._close_now)

    def _close_now(self):
        self.save_window_state()
        self.settings.flush()                   # remark 192: a change still waiting for its debounce
        try:
            self.worker.cancel("process")
        except Exception:
            log.warning("App._on_close: Exception caught", exc_info=True)
        self.root.destroy()

    def save_in_progress(self) -> bool:
        """A batch (17) or a single save (screen 3) is being written."""
        return bool(self.saving or (self.export_page is not None and getattr(self.export_page, "_saving", False)))

    def confirm_close(self, then):
        """Remark 127: while files are written, wait for the end of the save; with unsaved processed signatures
        (screens 2–3) ask «Закрыть без сохранения?» («Закрыть» blue, «Отмена»); otherwise run ``then`` at once."""
        if self._close_waiting:
            return
        if self.save_in_progress():
            self._close_waiting = True

            def wait():
                if self.save_in_progress():
                    self.root.after(100, wait)
                    return
                self._close_waiting = False
                self.confirm_close(then)
            self.root.after(100, wait)
            return
        if not self.has_unsaved():
            then()
            return
        if getattr(Popup.current, "close_question", False):
            return                                   # already asking
        Popup.close_current()
        t = self.t
        dlg = ContentDialog(self, t("dialog.close.title"), t("dialog.close.body"),
                            [(t("common.close"), "primary", then), (t("common.cancel"), "secondary", None)])
        dlg.close_question = True
