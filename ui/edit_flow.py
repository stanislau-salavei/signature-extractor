"""Editing one photo on screen 2 (frame, eraser, filters, rotation, undo / redo) and going to screen 3 and
back; mixed into ``ui.app.App`` (remark 136)."""
from __future__ import annotations

import logging
from dataclasses import replace

from core import processing as P
from core import rotation as R

log = logging.getLogger("ui.app")   # the log lines keep the name they had before remark 136


class EditFlowMixin:
    # ------------------------------------------------------------------ editing (screen 2)
    def edit(self, **changes):
        """Apply a change to the current photo, push it to the history and reprocess."""
        if not self.job:
            return
        st = self.job.state
        params = st.params
        pchanges = {k: v for k, v in changes.items() if k in P.ProcessParams.__dataclass_fields__}
        if pchanges:
            params = replace(params, **pchanges)
        new = replace(st, params=params, frame=changes.get("frame", st.frame), eraser=changes.get("eraser", st.eraser),
                      rotation=R.norm_angle(changes.get("rotation", st.rotation)))
        self.job.push(new)
        if self.batch is not None:
            self.batch.saved = False
        self._follow_rotation()
        self.reprocess()

    def _follow_rotation(self):
        """Remark 123: after a turn, undo or redo the preview shows the turned photo at once, fitted."""
        if self.job is not None and self.job.sync_orientation() and self.process_page is not None:
            self.process_page.preview.fit()

    def rotate(self, step: int):
        """Remark 123: turn the current photo by 90° (``step`` = +1 clockwise, -1 counter-clockwise).  The
        crop frame and the eraser strokes turn with it; one undo step; only this photo."""
        job = self.job
        if self.page != "process" or job is None or job.photo is None or self.saving or self.overlay_open():
            return
        st = job.state
        turns = 1 if step > 0 else 3
        size = R.turned_size(job.photo.upright.size, R.quarter_turns(st.rotation))
        self.edit(rotation=st.rotation + 90 * (1 if step > 0 else -1), frame=R.turn_frame(st.frame, size, turns),
                  eraser=R.turn_strokes(st.eraser, size, turns))
        self.process_page.sync_controls()

    def reset_auto(self):
        """«Сбросить к авто»: the automatic frame and, since remark 123, the photo at 0° (the eraser strokes
        follow the photo back)."""
        job = self.job
        if self.page != "process" or job is None:
            return
        st = job.state
        if st.frame is None and R.norm_angle(st.rotation) == 0:
            return
        eraser = st.eraser
        if job.photo is not None and st.rotation:
            turns = R.quarter_turns(st.rotation)
            size = R.turned_size(job.photo.upright.size, turns)
            eraser = R.turn_strokes(st.eraser, size, 4 - turns)
        self.edit(frame=None, rotation=0, eraser=eraser)
        self.process_page.sync_controls()

    def reprocess(self):
        if self.job:
            self.process_job(self.job)

    def undo(self):
        if self.page != "process" or not self.job:
            return
        st = self.job.history.undo()
        if st is not None:
            self.job.set_state(st)
            self._follow_rotation()
            self.reprocess()
            self.process_page.sync_controls()

    def redo(self):
        if self.page != "process" or not self.job:
            return
        st = self.job.history.redo()
        if st is not None:
            self.job.set_state(st)
            self._follow_rotation()
            self.reprocess()
            self.process_page.sync_controls()

    def go_export(self):
        if self.overlay_open() or self.saving:
            return
        if self.page == "process" and self.can_export():
            self.show_page("export")

    def back_to_process(self):
        if self.page == "export" and not self.saving:
            self.show_page("process")

    def done_after_save(self):
        """«Готово»: clean screen 1 (55); export settings are remembered by the export page."""
        self.reset_batch()
        self.job = None
        self.show_page("import")
