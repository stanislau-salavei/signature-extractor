"""Main window (screens 1–3 + Settings); the state itself lives in ``core.state`` (remark 82)."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Optional, Sequence

import customtkinter as ctk


# Job / EditState live in core.batch since stage 4 (one class for a single photo and a batch item)
from core.batch import LOADED_MAX, Batch, EditState, Job  # noqa: F401  (re-exported for tests)
from core.i18n import I18n
from core.logs import log_path, tk_callback_error
from core.settings import SettingsManager
from core.state import AppState

# remark 84: Git tag v1.0 (not v1.0.0); RELEASE_TAG, REPO_URL, LICENSE_URL are used as A.* (about dialog, tests)
from core.version import LICENSE_URL, RELEASE_TAG, REPO_URL, THIRD_PARTY_FILE, VERSION  # noqa: F401
from core.worker import BackgroundWorker
from ui import gfx, platform_win
from ui.dialogs.about import AboutDialog
from ui.dialogs.content import ContentDialog
from ui.dialogs.formats_help import HelpWindow
from ui.batch_flow import BatchFlowMixin
from ui.edit_flow import EditFlowMixin
from ui.focus import FocusManager
from ui.keys import KeysMixin
from ui.open_flow import OpenFlowMixin
from ui.pages.export_page import ExportPage
from ui.pages.help_page import HelpPage
from ui.pages.import_page import ImportPage
from ui.pages.process_page import ProcessPage
from ui.pages.settings_page import SettingsPage
from ui.report import ReportMixin
from ui.shell import Header
from ui.theme import HEADER_H, Fonts, Scale, Theme
from ui.widgets.base import Registry, Tooltip
from ui.widgets.overlay import MenuItem, MenuPopup, Popup, TooltipLayer, widget_rect
from ui.window_state import CLIENT_H, CLIENT_W, MIN_H, MIN_W, WindowStateMixin  # noqa: F401  (ui.app.* names)

log = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[1]


try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    class _Root(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self.dnd_ok = True
            except Exception:
                log.warning("tkdnd not available, drag and drop disabled", exc_info=True)
                self.dnd_ok = False
except Exception:  # pragma: no cover
    log.warning("module: Exception caught", exc_info=True)   # remark 81, 115
    DND_FILES = None

    class _Root(ctk.CTk):
        dnd_ok = False


def _state(name: str, doc: str = ""):
    """Remark 82: an App attribute kept in the state controller (core.state.AppState)."""
    return property(lambda self: getattr(self.state, name), lambda self, v: setattr(self.state, name, v), doc=doc)


class App(WindowStateMixin, BatchFlowMixin, EditFlowMixin, KeysMixin, OpenFlowMixin, ReportMixin):
    VERSION_STR = VERSION
    job = _state("job", "current photo")
    batch = _state("batch", "stage 4: folder / several files")
    page = _state("page", "import | busy | process | export")
    saving = _state("saving", "a batch is being written (17): navigation is locked")
    settings_open = _state("settings_open")
    help_open = _state("help_open", "remark 30: «Справка» page from the ⋯ menu")
    _recent = _state("recent", "batch photos kept loaded (current + recent)")
    _load_error_shown = _state("load_error_shown")
    _pending_params = _state("pending_params")
    _work_token = _state("saved_token", "remark 39: snapshot of the last successful save")

    def __init__(self, argv: Sequence[str]):
        platform_win.enable_per_monitor_dpi_v2()
        self.state = AppState(LOADED_MAX)      # remark 82: page, photo, batch, saving … (no UI)
        self.busy_scan = False                 # remark 193: the busy page lists a folder (show_page(scan=True))
        self.settings = SettingsManager(list(argv))
        self.i18n = I18n(ROOT_DIR / "i18n" / "strings_ru_en.csv", self.settings.effective_language())
        self.settings.fix_save_folder(self.t("export.default_folder"))      # remark 83
        self.root = _Root()
        self.root.report_callback_exception = tk_callback_error      # remark 81: callback errors go to the log
        self.settings.defer_saves(self.root.after, self.root.after_cancel)   # remark 192: one write per burst
        gfx.clear_cache()      # PhotoImages belong to one Tk interpreter (several apps in one test run)
        self.root.withdraw()
        Scale.factor = ctk.ScalingTracker.get_widget_scaling(self.root)
        Fonts.init(self.root)
        self.worker = BackgroundWorker()
        self._last_size = (0, 0)

        self._apply_theme(initial=True)
        self.root.title(self.t("app.name"))
        self._set_icon()
        self._apply_initial_geometry()      # remark 92: remembered size, centred, fitted to the screen

        self.header = Header(self.root, self)
        self.import_page = ImportPage(self.root, self)
        self.process_page = None
        self.export_page = None
        self.settings_page = None
        self.help_page = None
        TooltipLayer(self)
        self.kbd_focus = FocusManager(self)          # remark 134: Tab order, focus ring, Enter / Space

        self.root.bind("<Configure>", self._on_configure)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        platform_win.acquire_instance_mutex()          # stage 6: the installer asks to close the running app
        self._bind_keys()
        self._setup_dnd()
        ctk.ScalingTracker.add_widget(self._on_scaling, self.root)
        self._worker_polling = False
        self._close_waiting = False          # remark 127: × pressed while saving, closing after the save
        self.worker.on_submit = self._start_worker_poll     # remark 118 (audit B14): poll only while tasks run
        if self.worker.busy():
            self._start_worker_poll()
        self.root.after(1500, self._poll_system_theme)
        self._updates = None
        self.root.after(3000, lambda: self.updates.startup())     # stage 5: silent check, once a day
        if self.settings.reset_notice is not None:                # remark 128: settings.json was damaged
            self.root.after(300, self.show_settings_reset_notice)
        self.root.deiconify()
        # CustomTkinter remembers a withdraw() made before the first mainloop() and, on Windows,
        # hides the window again when mainloop() starts (it applies the title-bar colour and then
        # skips deiconify). We have shown the window ourselves, so clear that flag.
        self.root._withdraw_called_before_window_exists = False
        self.root.update_idletasks()
        platform_win.set_caption_colors(self.root, Theme.c("bg"), Theme.c("text"), Theme.dark())
        if self._start_maximized:
            self.set_maximized(True)
        self.update_header()
        self.layout()

    # ------------------------------------------------------------------ basics
    def t(self, key: str, **kw) -> str:
        return self.i18n.t(key, **kw)

    def tn(self, key: str, n: int, **kw) -> str:
        return self.i18n.tn(key, n, **kw)

    def width(self) -> float:
        return max(1, self.root.winfo_width()) / Scale.factor

    def height(self) -> float:
        return max(1, self.root.winfo_height()) / Scale.factor

    def run(self):
        try:
            self.root.mainloop()
        finally:
            self.settings.flush()               # remark 192: however the window was closed

    def _set_icon(self):
        ico = ROOT_DIR / "assets" / "app.ico"
        try:
            if sys.platform.startswith("win"):
                platform_win.set_app_user_model_id("StanislauSalavei.SignatureExtractor")
                self.root.iconbitmap(default=str(ico))
            else:
                from PIL import Image, ImageTk
                im = Image.open(ico)
                self._icon_img = ImageTk.PhotoImage(im.resize((32, 32)))
                self.root.iconphoto(True, self._icon_img)
        except Exception:
            log.warning("cannot set window icon", exc_info=True)

    # ------------------------------------------------------------------ theme / language
    def _resolved_mode(self) -> str:
        pref = self.settings.get("theme", "system")
        if pref in ("light", "dark"):
            return pref
        return "dark" if platform_win.system_is_dark() else "light"

    def _apply_theme(self, initial=False):
        changed = Theme.set_mode(self._resolved_mode())
        accent_changed = False
        mode_changed = changed
        if initial or changed or Popup.current is None:     # remark 200: an open dialog keeps its input until closed
            accent_changed = Theme.set_accent(platform_win.system_accent())
        changed = changed or accent_changed
        if mode_changed or initial:              # remark 118 (audit C7): not on every 1.5 s poll of the system theme
            ctk.set_appearance_mode(Theme.mode)
            self.root.configure(fg_color=Theme.c("bg"))
        if initial:
            return
        if changed:
            Popup.close_current()
            Tooltip.cancel(None)
            Registry.refresh_all()
            platform_win.set_caption_colors(self.root, Theme.c("bg"), Theme.c("text"), Theme.dark())

    def set_theme_pref(self, pref: str):
        self.settings.set("theme", pref)
        self._apply_theme()

    def reset_settings(self):
        """Remark 37: every setting back to its default (own size templates and colours stay, last_export is
        forgotten); theme and language apply at once; the work on screens 2–3 is not touched."""
        self.settings.reset_to_defaults()
        self._apply_theme()
        lang = self.settings.effective_language()
        if lang != self.i18n.lang:
            self.set_language_pref(self.settings.get("language", "system"))
        self.settings.fix_save_folder(self.t("export.default_folder"))      # remark 83: in the language after reset
        if self.settings_page is not None:
            self.settings_page.sync()

    def _poll_system_theme(self):
        try:
            if self.settings.get("theme") == "system":
                self._apply_theme()
            elif platform_win.IS_WIN and platform_win.system_accent() != Theme.system_accent:
                self._apply_theme()                         # remark 200: accent changed in Windows Settings
        finally:
            self.root.after(1500, self._poll_system_theme)

    def set_language_pref(self, pref: str):
        self.settings.set("language", pref)
        lang = self.settings.effective_language()
        if lang != self.i18n.lang:
            self.i18n.set_language(lang)
            self.root.title(self.t("app.name"))
            Popup.close_current()
            Registry.refresh_all()
            self.update_header()
            self.layout()

    def _on_scaling(self, widget_scaling, _window_scaling):   # CustomTkinter ScalingTracker callback
        Scale.factor = widget_scaling
        Fonts.clear()
        gfx.clear_cache()
        Popup.close_current()
        Registry.refresh_all()
        self.layout()

    # ------------------------------------------------------------------ layout
    def _on_configure(self, e):
        if e.widget is not self.root:
            return
        self._track_window(e)
        size = (e.width, e.height)
        if size != self._last_size:       # remark 197: a move (same size) touches nothing
            self._last_size = size
            if Popup.current is not None and Popup.current.closes_on_resize:
                Popup.close_current()     # menus, lists; a dialog re-snapshots itself (ContentDialog)
            self.layout()

    def layout(self):
        w, h = self.width(), self.height()
        if self.settings_open and self.settings_page:
            self.settings_page.layout(w, h)
            return
        if self.help_open and self.help_page:
            self.help_page.layout(w, h)
            return
        self.header.layout(w)
        body_h = h - HEADER_H
        pages = {"import": self.import_page, "busy": self.import_page,
                 "process": self.process_page, "export": self.export_page}
        for _name, pg in (("import", self.import_page), ("process", self.process_page), ("export", self.export_page)):
            if pg is None:
                continue
            if pg is pages[self.page]:
                pg.layout(w, body_h)
            else:
                pg.hide()

    def update_header(self):
        labels = [self.t("shell.step.import"), self.t("shell.step.process"), self.t("shell.step.export")]
        can_export = self.can_export()
        if self.page in ("import",) or (self.page == "busy" and self.busy_scan):
            active, done, enabled = 0, set(), {0}        # remark 193: a folder scan is still step 1
        elif self.page == "busy":
            active, done, enabled = 1, {0}, {1}
        elif self.page == "process":
            active, done = 1, {0}
            enabled = {0, 1} | ({2} if can_export else set())
        else:
            active, done, enabled = 2, {0, 1}, {0, 1, 2}
        self.header.stepper.set_state(labels, active, done, enabled)
        self.header.layout(self.width())

    def open_dialog(self):
        """Remark 168: the dialog on top of the window (its buttons and fields are the Tab stops), or None."""
        cur = Popup.current
        return cur if isinstance(cur, ContentDialog) and not cur.closed else None

    def focus_scope(self):
        """Remark 134: what the window shows — a change means a new screen (no focus, no ring);
        remark 168: an open dialog is a scope of its own."""
        return (self.page, self.settings_open, self.help_open, self.open_dialog())

    def focus_areas(self) -> list:
        """Remark 134: Tab order by areas — the header, then the areas of the screen, then the rest of it.
        Remark 168: in a dialog its widgets are one area (a list) in visual order."""
        dlg = self.open_dialog()
        if dlg is not None:
            return [dlg.focus_widgets()]
        if self.settings_open and self.settings_page:
            return [self.settings_page]
        if self.help_open and self.help_page:
            return [self.help_page]
        page = {"process": self.process_page, "export": self.export_page}.get(self.page) or self.import_page
        areas = [self.header]
        if hasattr(page, "focus_areas"):
            areas += page.focus_areas()
        return areas + [page]

    def show_page(self, name: str, scan: bool = False):
        """``scan`` (remark 193): the busy page lists a folder — «Загрузка» on step 1, not «Обработка фото»."""
        self.busy_scan = name == "busy" and scan
        self.state.set_page(name)
        Popup.close_current()
        self.kbd_focus.reset()
        if name == "process" and self.process_page is None:
            self.process_page = ProcessPage(self.root, self)
        if name == "export" and self.export_page is None:
            self.export_page = ExportPage(self.root, self)
        self.import_page.drop.set_mode("busy" if name == "busy" else "idle", scan=self.busy_scan)
        if name == "process":
            self.process_page.on_show()
        if name == "export":
            self.export_page.on_show()
        self.update_header()
        self.layout()

    def on_step_click(self, i: int):
        if self.saving:
            return
        if i == 0:
            self.confirm_restart(self.go_home)
        elif i == 1 and self.page == "export":
            self.show_page("process")
        elif i == 2 and self.page == "process":
            self.go_export()

    # ------------------------------------------------------------------ settings page
    def overlay_open(self) -> bool:
        """A full-window page («Параметры» or «Справка») covers the steps."""
        return self.state.overlay_open()

    def open_settings(self):
        if self.help_open:
            self._hide_help()
        if self.settings_page is None:
            self.settings_page = SettingsPage(self.root, self)
        self.settings_open = True
        Popup.close_current()
        self.kbd_focus.reset()
        for pg in (self.header, self.import_page, self.process_page, self.export_page):
            if pg is not None:
                pg.hide()
        self.settings_page.on_show()
        self.layout()

    def close_settings(self):
        if not self.settings_open:
            return
        self.settings_open = False
        Popup.close_current()
        self.kbd_focus.reset()
        self.settings_page.update_note = ""      # stage 5: the grey update line lasts until Settings close
        self.settings_page.hide()
        self.update_header()
        self.layout()
        if self.page == "export" and self.export_page:
            self.export_page.on_settings_changed()

    # ------------------------------------------------------------------ menu ⋯
    def open_more_menu(self):
        if self.saving:      # stage 4: ⋯ is inactive while a batch is written (17)
            return
        x, y, w, h = widget_rect(self.root, self.header.more)
        items = [MenuItem(self.t("menu.open_file"), self.open_file_dialog, "image_menu"),
                 MenuItem(self.t("menu.add_folder"), self.open_folder_dialog, "folder"),
                 MenuItem(self.t("menu.start_over"), self.start_over, "reset",          # remark 71
                          disabled=not self.has_photos()),
                 None,
                 MenuItem(self.t("menu.settings"), self.open_settings, "gear"),
                 MenuItem(self.t("menu.help"), self.open_help, "help"),
                 MenuItem(self.t("menu.about"), self.open_about, "about")]
        MenuPopup(self, items, x + w, y + h + 4, align_right=True)

    def has_photos(self) -> bool:
        """Remark 71: something is loaded (or loading) — «Начать заново» is grey on screen 1 without photos."""
        return self.state.has_photos()

    def start_over(self):
        """Remark 71: ⋯ › «Начать заново» always asks «Начать заново?», then goes to screen 1."""
        if self.saving or not self.has_photos():
            return

        def go():
            if self.settings_open:
                self.settings_open = False
                self.settings_page.hide()
            if self.help_open:
                self._hide_help()
            self.go_home()
            self.update_header()
            self.layout()
        return ContentDialog(self, self.t("dialog.restart.title"), self.t("dialog.restart.body"),
                             [(self.t("dialog.restart.ok"), "primary", go), (self.t("common.cancel"), "secondary", None)],
                             esc_index=1)

    def open_help(self, topic: str = "start"):
        """⋯ › «Справка»: a page in the main window, like «Параметры» (remark 30)."""
        if self.settings_open:
            self.settings_open = False
            self.settings_page.hide()
        if self.help_page is None:
            self.help_page = HelpPage(self.root, self)
        self.help_open = True
        Popup.close_current()
        self.kbd_focus.reset()
        for pg in (self.header, self.import_page, self.process_page, self.export_page):
            if pg is not None:
                pg.hide()
        self.help_page.on_show(topic)
        self.layout()
        self.help_page.area.scroll_to(0)

    def _hide_help(self):
        self.help_open = False
        Popup.close_current()
        self.kbd_focus.reset()
        self.help_page.hide()

    def close_help(self):
        if not self.help_open:
            return
        self._hide_help()
        self.update_header()
        self.layout()
        cur = {"process": self.process_page, "export": self.export_page}.get(self.page)
        if cur is not None and hasattr(cur, "area"):
            cur.area.bind_wheel()      # hide() unbound the wheel of the page under the help page

    def open_help_prep(self):
        HelpWindow.open(self, "prep")

    def open_formats_help(self):
        HelpWindow.open(self, "formats")

    def open_about(self):
        AboutDialog(self)

    @property
    def updates(self):
        """Remark 118 (audit C9): core.updater (urllib, ssl) is imported when the check starts (3 s after the
        start or «Проверить сейчас»), not while the window opens."""
        if self._updates is None:
            from ui.updates import UpdateController
            self._updates = UpdateController(self)
        return self._updates

    def check_for_updates(self, manual: bool = True):
        self.updates.check(manual=manual)

    def quit(self):
        """Close the app (the update installer has started)."""
        self.save_window_state()
        self.settings.flush()                   # remark 192: a change still waiting for its debounce
        try:
            self.worker.cancel("process")
        except Exception:
            log.warning("App.quit: Exception caught", exc_info=True)   # remark 81
        self.root.after(1, self.root.destroy)

    def open_url(self, url: str):
        try:
            webbrowser.open(url)
        except Exception:
            log.exception("cannot open %s", url)

    @staticmethod
    def third_party_licenses_path() -> Optional[Path]:
        """Remark 178: THIRD_PARTY_LICENSES.txt — next to the installed exe, in _internal of the build, or
        build/ of a source checkout after ``python packaging/third_party.py``; None if there is none."""
        for p in (Path(sys.executable).parent / THIRD_PARTY_FILE, ROOT_DIR / THIRD_PARTY_FILE,
                  ROOT_DIR / "build" / THIRD_PARTY_FILE):
            if p.is_file():
                return p
        return None

    def open_third_party_licenses(self) -> bool:
        """«Лицензии сторонних компонентов» in «О программе» (remark 178): the file in the text editor."""
        path = self.third_party_licenses_path()
        if path is None:
            log.warning("no third-party licence file (a source run without packaging/third_party.py)")
            return False
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(path))  # noqa: S606 — our own file
            else:
                subprocess.Popen(["xdg-open", str(path)])
            return True
        except Exception:
            log.exception("cannot open %s", path)
            return False

    def open_folder(self, path: Path):
        try:
            path.mkdir(parents=True, exist_ok=True)
            if sys.platform.startswith("win"):
                os.startfile(str(path))  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception:
            log.exception("cannot open folder %s", path)

    # ------------------------------------------------------------------ drag and drop
    def _setup_dnd(self):
        if not getattr(self.root, "dnd_ok", False) or DND_FILES is None:
            return
        try:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<DropEnter>>", self._dnd_enter)
            self.root.dnd_bind("<<DropPosition>>", lambda e: e.action)
            self.root.dnd_bind("<<DropLeave>>", self._dnd_leave)
            self.root.dnd_bind("<<Drop>>", self._dnd_drop)
        except Exception:
            log.warning("drop target registration failed", exc_info=True)

    def _dnd_enter(self, e):
        if self.page == "import" and not self.overlay_open():
            self.set_drag_over(True)
        return e.action

    def _dnd_leave(self, e):
        self.set_drag_over(False)
        return e.action

    def _dnd_drop(self, e):
        self.set_drag_over(False)
        try:
            paths = [Path(p) for p in self.root.tk.splitlist(e.data)]
        except Exception:
            log.debug("App._dnd_drop: Exception caught", exc_info=True)   # remark 81
            paths = []
        if paths and not self.saving:
            # decision 7: a drop on screens 2–3 is new work («Начать заново?» when there is unsaved work)
            self.root.after(1, lambda: self.confirm_restart(lambda: self.open_paths(paths)))
        return e.action

    def set_drag_over(self, on: bool):
        if self.page == "import":
            self.import_page.drop.set_mode("over" if on else "idle")

    # remark 39: «Начать заново?» when the work is not saved OR anything changed after the last successful
    # save — edits, Ctrl+Z/Y, «Убрать»/«Добавить», «Применить настройки ко всем», export settings, a cancelled
    # or failed save.  A snapshot of (photo id, version) per photo + the export settings is taken on a
    # successful save; «Назад»/«Далее» change nothing.
    def _export_key(self):
        ep = self.export_page
        return ep.export_key() if ep is not None else None

    def work_token(self):
        return self.state.work_token(self._export_key())

    def mark_saved(self):
        self.state.mark_saved(self._export_key())

    def mark_save_failed(self):
        self.state.mark_save_failed()

    def has_unsaved(self) -> bool:
        return self.state.has_unsaved(self._export_key())

    def confirm_restart(self, then):
        if self.saving:
            return
        if self.has_unsaved():
            ContentDialog(self, self.t("dialog.restart.title"), self.t("dialog.restart.body"),
                          [(self.t("dialog.restart.ok"), "primary", then), (self.t("common.cancel"), "secondary", None)])
        else:
            then()

        # remark 74: «no signature» is the yellow card under the image (process_page.layout), not dialog 30

    def show_settings_reset_notice(self):
        """Remark 128: «Настройки сброшены» once, «Открыть папку» shows the kept copy in Explorer."""
        copy = self.settings.reset_notice
        if copy is None:
            return
        self.settings.reset_notice = None
        t = self.t
        ContentDialog(self, t("settings_reset.title"), t("settings_reset.body"),
                      [(t("common.open_folder"), "secondary", lambda: platform_win.reveal_file(copy)),
                       (t("common.ok"), "primary", None)], width=440)

    def show_error_dialog(self, title, body, width=420, retry=None, on_cancel=None, show_log=False):
        """``show_log`` (remark 151): «Показать журнал» (secondary, as «Открыть папку» of remark 128) before «ОК»."""
        if retry:
            buttons = [(self.t("errors.retry"), "primary", retry), (self.t("common.cancel"), "secondary", on_cancel)]
        else:
            buttons = [(self.t("common.ok"), "primary", None)]
            if show_log:
                buttons.insert(0, (self.t("common.show_log"), "secondary", self.show_log_file))
        ContentDialog(self, title, body, buttons, width=width, esc_index=1 if (retry and on_cancel) else None)

    def show_log_file(self) -> bool:
        """Remark 151: Explorer with this window's log selected (remark 177; written out first; its folder if
        there is no log yet)."""
        for h in logging.getLogger().handlers:
            try:
                h.flush()
            except Exception:
                log.debug("log flush failed", exc_info=True)
        path = log_path()
        return platform_win.reveal_file(path if path.exists() else path.parent)

    def go_home(self, keep_error=False):
        self.reset_batch()
        self.job = None
        if not keep_error:
            self.import_page.clear_error()
        self.show_page("import")

    # ------------------------------------------------------------------ worker
    def _start_worker_poll(self):
        if not self._worker_polling:
            self._worker_polling = True
            self.root.after(30, self._poll_worker)

    def _poll_worker(self):
        try:
            self.worker.poll()
        except Exception:
            log.exception("worker callback failed")
        if self.worker.busy():
            self.root.after(30, self._poll_worker)
        else:
            self._worker_polling = False

    # ------------------------------------------------------------------ formatting
    def fmt_num(self, v: float, digits: int = 1) -> str:
        s = f"{v:.{digits}f}"
        return s.replace(".", ",") if self.i18n.lang == "ru" else s
