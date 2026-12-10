"""Several photos on screen 2: switching, removing, adding, «Применить ко всем» (stage 4); mixed into
``ui.app.App`` (remark 136)."""
from __future__ import annotations

import logging
from pathlib import Path
from tkinter import filedialog
from typing import List

from core import processing as P
from core.batch import Batch, Job

from ui.dialogs.content import ContentDialog

log = logging.getLogger("ui.app")   # the log lines keep the name they had before remark 136


class BatchFlowMixin:
    # ------------------------------------------------------------------ batch (stage 4)
    def reset_batch(self):
        for j in self.state.clear_batch():
            self.worker.cancel(f"job:{j.id}")
        # remark 181: a preview trace / PNG of the photos being left stops at once
        for ch in ("preview_trace", "preview_png", "preview_png_file", "scan"):
            self.worker.cancel(ch)

    def start_batch(self, batch: Batch):
        """Screen 03 while the first photo is processed, then screen 2; the rest runs in the background."""
        self.reset_batch()
        self.batch = batch
        self.job = None
        self.show_page("busy")
        self._start_first()

    def _start_first(self):
        b = self.batch
        if b is None:
            return
        if not b.items:
            self.go_home()
            return
        first = b.items[0]
        b.index = 0
        self.process_job(first, on_first=True)

    def _touch(self, job: Job):
        for old in self.state.touch(job):
            old.unload()

    def step_photo(self, d: int):
        if self.batch is not None:
            self.select_photo(self.batch.index + d)

    def select_photo(self, i: int):
        b = self.batch
        if b is None or self.saving or not b.items:
            return
        i = max(0, min(i, len(b.items) - 1))
        if i == b.index and self.job is b.current:
            return
        b.select(i)
        self._switch_to(b.current)

    def _switch_to(self, job: Job):
        self.job = job
        self._touch(job)
        if not job.loaded or job.busy:
            self.process_job(job)
        if self.page == "process" and self.process_page:
            self.process_page.on_switch()
        elif self.page == "export" and self.export_page:
            self.export_page.on_switch()
        self.update_header()

    def on_batch_changed(self, result_for_current=False, coalesce=False):
        if coalesce:
            # background results arrive in bursts: one relayout per ~60 ms is enough for the strip and bars
            if getattr(self, "_bc_after", None) is None:
                self._bc_after = self.root.after(60, self._batch_changed_now)
            return
        if self.page == "process" and self.process_page:
            if result_for_current:
                self.process_page.on_result()
            else:
                self.process_page.on_batch_changed()
        elif self.page == "export" and self.export_page:
            self.export_page.on_batch_changed()
        self.update_header()

    def _batch_changed_now(self):
        self._bc_after = None
        if self.batch is not None:
            self.on_batch_changed()

    def dismiss_doubts(self):
        """Remark 198: «Всё в порядке» — the selected photo's doubts no longer count (batch or one photo)."""
        job = self.job
        if job is None or self.saving or not job.dismiss_doubts():
            return
        log.info("doubts dismissed for %s: %s", job.name, ", ".join(job.doubts))
        if self.batch is not None:
            self.batch.note_attention()
            self.on_batch_changed()
        elif self.page == "process" and self.process_page:
            self.process_page.on_batch_changed()
        self.kbd_focus_after_dismiss()

    def kbd_focus_after_dismiss(self):
        """Remark 198: the focused «Всё в порядке» disappears — keyboard focus goes to «Следующий файл» if it
        is still shown (more photos to look at), else nowhere (as after a screen change)."""
        pp = self.process_page
        km = getattr(self, "kbd_focus", None)
        if pp is None or km is None or km.current is None or km.current[0] is not pp.warn_bar.dismiss:
            return
        nxt = pp.warn_bar.action
        if pp.warn_bar.visible and nxt is not None and nxt.visible and nxt.focus_parts():
            km.focus((nxt, nxt.focus_parts()[0]), ring=km.visible)
        else:
            km.reset()

    def show_next_attention(self):
        if self.batch is not None:
            i = self.batch.next_attention()
            if i is not None:
                self.select_photo(i)

    def ask_remove_photo(self):
        """«Убрать» → dialog 15."""
        if self.batch is None or self.job is None or self.saving:
            return
        job = self.job
        ContentDialog(self, self.t("batch.remove_title"), self.t("batch.remove_body", file=job.name),
                      [(self.t("common.remove"), "primary", lambda: self.remove_photo(job)),
                       (self.t("common.cancel"), "secondary", None)], width=420)

    def remove_photo(self, job: Job):
        b = self.batch
        if b is None:
            return
        self.worker.cancel(f"job:{job.id}")
        self.state.forget(job)
        nxt = b.remove(job)
        job.unload()
        if nxt is None:            # decision 9: the last photo removed → clean screen 1
            self.go_home()
            return
        self._switch_to(nxt)
        self.on_batch_changed()

    def add_photos_dialog(self):
        """«Добавить» (screen 2 of a batch): multi-file picker, photos join the current batch."""
        if self.batch is None or self.saving:
            return
        exts = " ".join("*" + e for e in sorted(P.SUPPORTED_EXT))
        names = filedialog.askopenfilenames(parent=self.root, title=self.t("common.add"),
                                            filetypes=[(self.t("menu.open_file"), exts)])
        if isinstance(names, str):
            names = self.root.tk.splitlist(names)
        if names:
            self.add_photos([Path(n) for n in names])

    def add_photos(self, paths: List[Path]):
        b = self.batch
        if b is None:
            return
        scan = P.scan_inputs(paths)
        added = b.add(scan.photos)
        b.add_skipped(scan.too_large)
        for j in added:
            self.process_job(j, background=True)
        self.on_batch_changed()
        if scan.skipped_other:
            ContentDialog(self, self.t("import.skipped_title"),
                          self.tn("import.skipped_body", len(scan.skipped_other), photos=len(added)),
                          [(self.t("common.got_it"), "primary", None)], width=440)

    def apply_to_all(self):
        """«Применить настройки ко всем» (remark 38): asks first (dialog like «О программе», blue «Применить» +
        «Отмена», Esc = «Отмена»), then the current photo's right-panel settings go to every other photo."""
        b, job = self.batch, self.job
        if b is None or job is None or self.saving:
            return
        others = len(b) - 1
        ContentDialog(self, self.t("dialog.apply_all.title"), self.tn("dialog.apply_all.body", others),
                      [(self.t("dialog.apply_all.ok"), "primary", self._apply_to_all_now),
                       (self.t("common.cancel"), "secondary", None)], width=440, esc_index=1)

    def _apply_to_all_now(self):
        b, job = self.batch, self.job
        if b is None or job is None or self.saving:
            return
        for j in b.apply_params_to_all(job.state.params, source=job):
            self.process_job(j, background=True)
        self.on_batch_changed()

    def close_skipped_bar(self):
        if self.batch is not None:
            self.batch.skipped_closed = True
            self.on_batch_changed()

    def show_skipped_list(self):
        """«Подробнее» → 47."""
        if self.batch is None:
            return
        files = self.batch.skipped_large
        rows = []
        for f in files:
            try:
                size = self.t("batch.file_size", size=self.fmt_num(P.file_size_mb(f), 0))
            except OSError:
                log.debug("App.show_skipped_list: OSError caught", exc_info=True)   # remark 81
                size = ""
            rows.append((f.name, size))
        ContentDialog(self, self.tn("batch.skipped_large_title", len(files)), self.t("batch.skipped_large_body"),
                      [(self.t("common.close"), "primary", None)], width=440, rows=rows)

    def can_export(self) -> bool:
        return self.state.can_export()
