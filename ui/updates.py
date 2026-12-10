"""Update checks and installs through GitHub Releases (stage 5): the UI side of core/updater.

* ``startup()`` — the silent check: only with «Проверять обновления при запуске» on and at most once a day;
  no network → silence.  A new version shows dialog 32 only on screen 1 (waits there until the user is on it).
* ``check(manual=True)`` — «Проверить сейчас»: dialog 32, or a grey line under «Проверять обновления при
  запуске» («Установлена последняя версия (1.0)» / «Не удалось проверить обновления, нет подключения»).
* «Скачать» → temp folder with progress and «Отмена» → SHA-256 from the .sha256 asset (or the notes) →
  installer started, app closed; a wrong sum → «Файл обновления повреждён, попробуйте ещё раз» and the file is
  deleted; a broken connection → «Не удалось скачать обновление»; remark 129/140: a signature (.sig) that is
  missing or does not match the key of the app → «Не удалось проверить подлинность обновления» and the file
  is deleted.

Network work runs on its own threads (not the processing worker); results come back through a queue polled
on the Tk thread.  ``fetcher`` / ``opener`` / ``launcher`` / ``quit`` are replaceable for tests."""
from __future__ import annotations

import logging
import os
import queue
import threading
from typing import Callable, Optional

from core import release_notes as RN
from core import updater as U
from ui import platform_win
from ui.dialogs.content import ContentDialog
from ui.dialogs.update import UpdateDialog
from ui.widgets.overlay import Popup

log = logging.getLogger(__name__)


class UpdateController:
    POLL_MS = 80

    def __init__(self, app):
        self.app = app
        self.fetcher: Optional[Callable[[str], bytes]] = None
        self.opener = None
        self.api_url = U.api_url()          # stage 6: SE_UPDATE_API points a test build at a test repository
        log.info("update check address: %s%s", self.api_url,                        # remark 93
                 f" ({U.API_ENV})" if self.api_url != U.API_LATEST else "")
        self.dest_dir = None
        self.launcher: Callable = platform_win.launch_installer
        self.others_running: Callable[[], bool] = platform_win.other_instance_running   # remark 176
        self.signing_key: Optional[bytes] = None     # remark 129: test hook (None = the key built into the app)
        self.quit: Callable[[], None] = app.quit
        self._q: "queue.Queue" = queue.Queue()
        self._polling = False
        self._threads = 0             # remark 187: network threads still running (the poll timer stops at 0)
        self._threads_lock = threading.Lock()
        self.checking = False
        self._manual_waiting = False  # remark 188: «Проверить сейчас» pressed during the silent check
        self.pending = None           # Release waiting for screen 1 (silent check)
        self.dialog = None
        self._cancel: Optional[threading.Event] = None

    # ------------------------------------------------------------------ threads → Tk
    def _run(self, fn, done):
        def work():
            try:
                res = fn()
                self._q.put((done, res, None))
            except BaseException as exc:   # noqa: BLE001
                log.debug("UpdateController._run.work: BaseException caught", exc_info=True)   # remark 81
                self._q.put((done, None, exc))
            finally:                       # after the result is queued, so the last poll still delivers it
                with self._threads_lock:
                    self._threads -= 1
        with self._threads_lock:
            self._threads += 1
        threading.Thread(target=work, name="updater", daemon=True).start()
        if not self._polling:
            self._polling = True
            self.app.root.after(self.POLL_MS, self._poll)

    def _idle(self) -> bool:
        with self._threads_lock:
            return self._threads == 0 and self._q.empty()

    def _poll(self):
        """Deliver queued results; remark 187: the timer stops once no network thread runs and the queue is
        empty (the next check or download starts it again)."""
        try:
            while True:
                cb, res, exc = self._q.get_nowait()
                try:
                    cb(res, exc)
                except Exception:
                    log.exception("update callback failed")
        except queue.Empty:
            pass
        if self._idle():
            self._polling = False
            return
        try:
            self.app.root.after(self.POLL_MS, self._poll)
        except Exception:
            log.debug("UpdateController._poll: Exception caught", exc_info=True)   # remark 81
            self._polling = False

    # ------------------------------------------------------------------ checks
    def startup(self):
        try:                              # remark 185: the installer of an update already installed
            U.clear_installed(self.app.VERSION_STR, self.dest_dir)
        except Exception:
            log.warning("UpdateController.startup: Exception caught", exc_info=True)   # remark 81
        s = self.app.settings
        if os.environ.get("SE_NO_UPDATE_CHECK") == "1":
            return
        if not s.get("check_updates", True) or not U.due(s.get("last_update_check")):
            return
        self.check(manual=False)

    def check(self, manual: bool):
        if self.checking:
            # remark 188: the silent start-up check is running — its result is shown as for this press
            self._manual_waiting = self._manual_waiting or manual
            return
        self.checking = True
        cur = self.app.VERSION_STR
        self._run(lambda: U.check_latest(cur, self.api_url, self.fetcher),
                  lambda res, exc: self._checked(res if exc is None else U.CheckResult("offline"), manual))

    def _checked(self, res: U.CheckResult, manual: bool):
        self.checking = False
        manual = manual or self._manual_waiting
        self._manual_waiting = False
        app = self.app
        if res.status != "offline":
            app.settings.set("last_update_check", U.now_iso())
        if manual:
            sp = app.settings_page
            note = ""
            if res.status == "latest":
                note = app.t("settings.update.latest", version=app.VERSION_STR)
            elif res.status == "offline":
                note = app.t("settings.update.offline")
            if sp is not None:
                sp.set_update_note(note)
            if res.status == "new":
                self.show(res.release)
            return
        if res.status == "new":          # silent: dialog 32 only on screen 1
            self.pending = res.release
            self._offer_when_home()

    def _home(self) -> bool:
        a = self.app
        return (a.page == "import" and not a.settings_open and not a.help_open and not a.saving
                and Popup.current is None)

    def _offer_when_home(self):
        if self.pending is None:
            return
        if self._home():
            rel, self.pending = self.pending, None
            self.show(rel)
        else:
            self.app.root.after(1000, self._offer_when_home)

    # ------------------------------------------------------------------ dialog 32 + download
    def show(self, rel: U.Release):
        self.release = rel
        app = self.app
        # remark 124: what changed (UI language) and the release page; unreadable notes → only the link
        self.dialog = UpdateDialog(app, rel.version, self._download, self._later, self._cancel_download,
                                   current=app.VERSION_STR, notes=RN.changes(rel.notes, app.i18n.lang),
                                   page_url=rel.page, on_link=app.open_url)
        return self.dialog

    def _later(self):
        """«Позже»: nothing until the next day (the silent check is once a day)."""
        self.app.settings.set("last_update_check", U.now_iso())

    def _cancel_download(self):
        if self._cancel is not None:
            self._cancel.set()

    def _download(self):
        rel = self.release
        cancel = threading.Event()
        self._cancel = cancel
        dlg = self.dialog

        def progress(done, total):
            self._q.put((lambda _r, _e: dlg.set_progress(done, total), None, None))

        def work():
            path = U.download(rel, self.dest_dir, progress, cancel, self.opener)
            ok = U.verify(path, U.expected_sha256(rel, self.fetcher))
            sig = U.check_signature(rel, path, self.fetcher, self.signing_key) if ok else None   # remark 129
            return path, ok, sig
        self._run(work, self._downloaded)

    def _downloaded(self, res, exc):
        app = self.app
        t = app.t
        dlg = self.dialog
        if isinstance(exc, U.DownloadCancelled) or (self._cancel is not None and self._cancel.is_set()):
            return
        if dlg is not None and not dlg.closed:
            dlg.close()
        if exc is not None:
            log.warning("update download failed: %s", exc)
            ContentDialog(app, t("update.download_failed"), "", [(t("common.ok"), "primary", None)], width=420)
            return
        path, ok, sig = res
        if not ok:
            ContentDialog(app, t("update.damaged"), "", [(t("common.ok"), "primary", None)], width=420)
            return
        if sig not in U.SIG_INSTALL:          # remarks 129, 140: not signed with the app's key — never started
            ContentDialog(app, t("update.not_genuine.title"), t("update.not_genuine.body"),
                          [(t("common.ok"), "primary", None)], width=440)
            return
        # remark 127: unsaved processed signatures → «Закрыть без сохранения?» before the installer starts
        self.app.confirm_close(lambda: self._install(path))

    def _install(self, path):
        t = self.app.t
        if self.others_running():
            # remark 176: another window would stop the silent installer at «close the program» — ask first;
            # «Повторить» checks again and starts the update (the downloaded file is kept and was verified)
            log.info("update: another window of the app is open; asking to close it")
            ContentDialog(self.app, t("update.other_window.title"), t("update.other_window.body"),
                          [(t("errors.retry"), "primary", lambda: self._install(path)),
                           (t("common.cancel"), "secondary", None)], width=440, esc_index=1)
            return
        if self.launcher(path):
            self.quit()
        else:
            ContentDialog(self.app, t("update.download_failed"), "", [(t("common.ok"), "primary", None)], width=420)
