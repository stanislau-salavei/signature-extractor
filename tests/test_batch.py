"""core/batch.py: batches, jobs, statuses, names when saving several photos."""
from pathlib import Path

import pytest
from PIL import Image
from PIL import ImageDraw

from core import batch as B
from core import processing as P


"""Remarks 46–58 (2026-11-18, «Вноси правки»): update «Отмена» width (46), Settings colour card (47),
«Требует внимания» for doubts (48), help texts (49), «Толщина DXF» (50), Export card order (51), blue ink
over a stamp (52), a separate flourish (53), DPI 72 (54), print / stamp next to blue ink (55, 56),
crossed strokes in the auto frame (57), swatches wrap + «Удалить цвет» on screen 3 (58)."""


# ================================================================== synthetic photos
PAPER = (239, 236, 227)


BLUE = (30, 45, 140)


def _signature(d, ox=0, oy=0, color=BLUE, width=8):
    pts = [(150 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


def _photo(size=(1000, 640)):
    return Image.new("RGB", size, PAPER)


def _process(img, dpi=300.0, frame=None, **kw):
    ph = P.prepare_photo(img, dpi, "t.png")
    return ph, P.process(ph, P.ProcessParams(**kw), frame=frame)


def test_r48_job_status_doubt_does_not_block_export():
    bt = B.Batch()
    bt.items = [B.Job(path=Path(f"/x/{i}.jpg")) for i in range(3)]
    for j in bt.items:
        j.done_version, j.stroke_count = j.version, 3
    bt.items[1].doubts = ("pale",)
    bt.note_attention()
    assert [j.status for j in bt.items] == ["ready", "doubt", "ready"]
    assert bt.bar_state() == "warn" and len(bt.attention()) == 1 and bt.blocking() == []
    assert bt.ready_for_export()                 # doubts never block
    assert bt.next_attention() == 1
    bt.items[2].stroke_count = 0                 # not found → blocks, as before
    assert not bt.ready_for_export() and len(bt.attention()) == 2


def test_r48_apply_result_copies_doubts(tmp_path):
    im = _photo((1800, 640))
    d = ImageDraw.Draw(im)
    _signature(d)
    _signature(d, ox=900)
    ph, r = _process(im)
    j = B.Job(path=tmp_path / "a.jpg")
    j.apply_result(ph, r, j.version)
    assert j.status == "doubt" and "several" in j.doubts


# ------------------------------------------------------------------ test photos
def _photo_s4(path: Path, ink=True, dpi=True, seed=0):
    im = Image.new("RGB", (900, 560), (239, 236, 227))
    if ink:
        d = ImageDraw.Draw(im)
        pts = [(150 + 60 * k + 7 * seed, 300 + (60 if k % 2 else -60)) for k in range(10)]
        d.line(pts, fill=(30, 45, 140), width=9, joint="curve")
        d.line([(140, 360), (780, 330)], fill=(30, 45, 140), width=7)
    im.save(path, quality=92, **({"dpi": (300, 300)} if dpi else {}))
    return path


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "photos"
    d.mkdir()
    for i in range(6):
        _photo_s4(d / f"IMG_{100 + i}.jpg", ink=i != 3, dpi=i != 4, seed=i)
    return d


def _jobs(n):
    return [B.Job(path=Path(f"/x/IMG_{i}.jpg")) for i in range(n)]


def _done(job, strokes=3, dpi=True):
    """Mark a job processed without running the pipeline."""
    job.done_version = job.version
    job.stroke_count = strokes
    job.has_dpi = dpi


# ================================================================== Batch model
def test_batch_add_skips_same_file_and_keeps_order(tmp_path):
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    bt = B.Batch([a, b, a])
    assert [j.name for j in bt.items] == ["a.jpg", "b.jpg"]
    assert bt.add([b, tmp_path / "c.jpg"])[0].name == "c.jpg"
    assert len(bt) == 3


def test_batch_remove_moves_selection():
    bt = B.Batch()
    bt.items = _jobs(4)
    bt.select(2)
    assert bt.remove(bt.items[0]) is bt.items[1] and bt.index == 1     # earlier photo removed
    cur = bt.current
    nxt = bt.remove(cur)                                                # current removed → next one
    assert nxt is bt.items[1] and cur not in bt.items
    bt.select(len(bt.items) - 1)
    last = bt.current
    assert bt.remove(last) is bt.items[-1]                              # last removed → new last
    assert len(bt.items) == 1
    assert bt.remove(bt.items[0]) is None and bt.current is None        # decision 9: empty


def test_attention_bar_states_and_export_lock():
    bt = B.Batch()
    bt.items = _jobs(5)
    assert bt.bar_state() is None and not bt.ready_for_export()        # still processing
    for j in bt.items:
        _done(j)
    _done(bt.items[1], strokes=0)
    _done(bt.items[3], strokes=0)
    bt.note_attention()
    assert bt.bar_state() == "warn" and not bt.ready_for_export()
    assert [j.status for j in bt.items].count("attention") == 2
    bt.select(1)
    assert bt.next_attention() == 3
    bt.select(3)
    assert bt.next_attention() == 1                                     # cyclic
    _done(bt.items[1], strokes=4)                                       # decision 3: found after edit
    bt.remove(bt.items[3])
    assert bt.bar_state() == "ok" and bt.ready_for_export()             # 42 only after problems
    bt.items[0].push(B.EditState(P.ProcessParams(flatten=False), None, ()))
    assert bt.bar_state() is None and not bt.ready_for_export()         # busy again


def test_status_only_not_found_needs_attention():
    j = B.Job(path=Path("x.jpg"))
    assert j.status == "pending"
    _done(j, strokes=1)
    assert j.status == "ready"
    _done(j, strokes=0)
    assert j.status == "attention"


def test_apply_to_all_copies_panel_settings_one_step_per_photo():
    bt = B.Batch()
    bt.items = _jobs(3)
    src = bt.items[0]
    other = bt.items[1]
    other.push(B.EditState(other.state.params, (1, 2, 30, 40), (("stroke",),)))
    params = P.ProcessParams(flatten=False, ink_mode="manual", ink_rgb=(10, 20, 30), denoise=40, sensitivity=70)
    src.push(B.EditState(params, None, ()))
    changed = bt.apply_params_to_all(params, source=src)
    assert changed == bt.items[1:]
    for j in changed:
        assert j.state.params == params
    assert other.state.frame == (1, 2, 30, 40) and other.state.eraser == (("stroke",),)   # per photo
    assert other.history.can_undo()
    before = other.history.undo()
    assert before.params != params and before.frame == (1, 2, 30, 40)    # one undo step back
    other.set_state(before)
    assert bt.apply_params_to_all(params, source=src) == [other]        # only the photo rolled back


def test_thumbnail_is_square(folder):
    img, dpi = P.load_image(folder / "IMG_100.jpg")
    photo = P.prepare_photo(img, dpi, "IMG_100.jpg")
    res = P.process(photo, P.ProcessParams())
    th = B.make_thumbnail(photo, res)
    assert th.size == (B.THUMB_PX, B.THUMB_PX)


def test_process_job_loads_unloaded_photo(folder):
    j = B.Job(path=folder / "IMG_104.jpg")
    photo, res, thumb = B.process_job(j, j.state, None)
    j.apply_result(photo, res, j.version, thumb)
    assert j.status == "ready" and not j.has_dpi and j.source is not None
    j.unload()
    assert j.photo is None and j.result is None and j.source is not None and j.thumb is not None
    blank = B.Job(path=folder / "IMG_103.jpg")
    p2, r2, _ = B.process_job(blank, blank.state, None)
    blank.apply_result(p2, r2, blank.version)
    assert blank.status == "attention" and blank.source is None


# ================================================================== SaveSession
def _jobs_named(*stems):
    return [B.Job(path=Path(f"/x/{s}.jpg")) for s in stems]


def test_save_names_inside_batch_get_numbers(tmp_path):
    s = B.SaveSession(tmp_path, ("PNG", "DXF"), "add_number", "подпись_{имя}", 3)
    a, b, c = _jobs_named("IMG_1", "IMG_1", "IMG_2")   # same stem from two folders
    assert s.resolve(s.plan(a)) == [("PNG", "подпись_IMG_1"), ("DXF", "подпись_IMG_1")]
    p = s.plan(b)
    assert p.forced_number
    assert s.resolve(p) == [("PNG", "подпись_IMG_1 (2)"), ("DXF", "подпись_IMG_1 (2)")]
    assert s.resolve(s.plan(c))[0][1] == "подпись_IMG_2"
    assert s.total == 6


def test_save_existing_files_modes(tmp_path):
    (tmp_path / "s_A.png").write_bytes(b"x")
    job = _jobs_named("A")[0]
    s = B.SaveSession(tmp_path, ("PNG", "DXF"), "add_number", "s_{name}", 1)
    plan = s.plan(job)
    assert plan.conflicts and not s.needs_question(plan)
    assert s.resolve(plan)[0][1] == "s_A (2)"
    s = B.SaveSession(tmp_path, ("PNG", "DXF"), "replace", "s_{name}", 1)
    assert s.resolve(s.plan(job))[0][1] == "s_A"
    s = B.SaveSession(tmp_path, ("PNG", "DXF"), "ask", "s_{name}", 2)
    plan = s.plan(job)
    assert s.needs_question(plan)
    pairs = s.resolve(plan, "skip", apply_all=True)          # 44 «Отмена» + «Применить ко всем»
    assert pairs == [("DXF", "s_A")] and s.done == 1
    assert not s.needs_question(s.plan(job))                   # the answer is remembered


def test_save_write_counts_files(tmp_path):
    s = B.SaveSession(tmp_path, ("PNG",), "add_number", "{name}", 2)
    for job in _jobs_named("a", "b"):
        for fmt, base in s.resolve(s.plan(job)):
            s.write(fmt, base, b"data")
    assert s.finished and s.saved == 2 and sorted(p.name for p in tmp_path.iterdir()) == ["a.png", "b.png"]
