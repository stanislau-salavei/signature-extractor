"""Remark 123 (2026-12-03): rotate buttons on screen 2 — 90° turns on top of the EXIF orientation, the crop
frame and the eraser turn with the photo, one undo step, «Сбросить к авто» back to 0°, per photo only
(«Применить настройки ко всем» does not copy it), export of the turned photo, Ctrl+R / Ctrl+Shift+R."""
import csv
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from core import batch as B
from core import processing as P
from core import rotation as R
from tests.test_remarks8 import app, pump, close_all      # noqa: F401  (shared UI fixture)

ROOT = Path(__file__).resolve().parents[1]
PAPER, BLUE = (236, 232, 222), (30, 50, 150)


def rows():
    with open(ROOT / "i18n" / "strings_ru_en.csv", encoding="utf-8-sig", newline="") as f:
        return {r[0]: r for r in csv.reader(f)}


def _sheet(size=(900, 600)):
    """A wide synthetic signature in the upper left part (asymmetric, so every turn is visible)."""
    im = Image.new("RGB", size, PAPER)
    d = ImageDraw.Draw(im)
    pts = [(120 + 50 * k, 200 + (45 if k % 2 else -45)) for k in range(8)]
    d.line(pts, fill=BLUE, width=8, joint="curve")
    d.line([(110, 290), (520, 280)], fill=BLUE, width=6)
    return im


def _photo(size=(900, 600)):
    return P.prepare_photo(_sheet(size), 300.0, "sheet.png")


def _iou(a, b):
    a, b = a.astype(bool), b.astype(bool)
    return np.count_nonzero(a & b) / max(1, np.count_nonzero(a | b))


# ------------------------------------------------------------------ geometry
@pytest.mark.parametrize("turns", [1, 2, 3, -1, 4])
def test_turn_frame_matches_np_rot90(turns):
    w, h = 37, 23
    a = np.zeros((h, w), dtype=np.uint8)
    fr = (5, 3, 11, 7)
    x, y, fw, fh = fr
    a[y:y + fh, x:x + fw] = 1
    t = R.turn_frame(fr, (w, h), turns)
    b = np.zeros_like(np.rot90(a, -turns))
    tx, ty, tw, th = t
    b[ty:ty + th, tx:tx + tw] = 1
    assert np.array_equal(b, np.rot90(a, -turns))
    assert R.turn_frame(None, (w, h), turns) is None          # automatic frame stays automatic


@pytest.mark.parametrize("turns", [1, 2, 3])
def test_turn_strokes_match_the_turned_eraser_mask(turns):
    w, h = 120, 80
    strokes = (P.EraserStroke(((10.0, 12.0), (60.0, 30.0), (90.0, 70.0)), 4.0), P.EraserStroke(((30.0, 50.0),), 6.0))
    m = P.eraser_mask((h, w), strokes)
    turned = R.turn_strokes(strokes, (w, h), turns)
    tw, th = R.turned_size((w, h), turns)
    mt = P.eraser_mask((th, tw), turned)
    r = np.rot90(m, -turns) > 127
    # cv2 anti-aliasing is not exactly symmetric under a transpose: a few edge pixels may differ
    assert np.count_nonzero((mt > 127) != r) <= 0.01 * np.count_nonzero(r)
    assert all(s.radius == o.radius for s, o in zip(turned, strokes, strict=False))
    back = R.turn_strokes(turned, (tw, th), 4 - turns)
    assert all(np.allclose(s.points, o.points) for s, o in zip(back, strokes, strict=False))


def test_angles_and_sizes():
    assert [R.norm_angle(a) for a in (0, 90, 180, 270, 360, -90, 450)] == [0, 90, 180, 270, 0, 270, 90]
    assert R.turned_size((30, 20), 1) == (20, 30) and R.turned_size((30, 20), 2) == (30, 20)


def test_oriented_photo_on_top_of_upright_copy():
    ph = _photo()
    r90 = R.oriented_photo(ph, 90)
    assert r90.size == (600, 900) and r90.rotation == 90 and r90.upright is ph
    assert np.array_equal(r90.rgb, np.rot90(ph.rgb, -1)) and np.array_equal(np.asarray(r90.image), r90.rgb)
    assert r90.rgb.flags["C_CONTIGUOUS"] and r90.lab.flags["C_CONTIGUOUS"]
    assert R.oriented_photo(r90, 0) is ph                      # back to the upright copy, no new arrays
    assert R.oriented_photo(r90, 90) is r90
    r270 = R.oriented_photo(r90, -90)
    assert r270.rotation == 270 and np.array_equal(r270.rgb, np.rot90(ph.rgb, 1))
    assert r90.dpi == ph.dpi and r90.scale == ph.scale and r90.name == ph.name


def test_exif_orientation_comes_first(tmp_path):
    """A photo stored sideways with EXIF orientation 6 opens upright; a manual turn is added on top."""
    up = _sheet()
    stored = up.transpose(Image.Transpose.ROTATE_90)             # the camera stored it turned left
    exif = Image.Exif()
    exif[0x0112] = 6                                              # «turn right to show»
    p = tmp_path / "exif6.jpg"
    stored.save(p, exif=exif, quality=95)
    img, dpi = P.load_image(p)
    assert img.size == up.size
    ph = P.prepare_photo(img, dpi, p.name)
    assert R.oriented_photo(ph, 90).size == (up.size[1], up.size[0])


# ------------------------------------------------------------------ processing / export of the turned photo
def test_processing_and_export_follow_the_rotation():
    ph = _photo()
    job = B.Job(path=None, name="sheet.png")
    st0 = B.EditState(P.ProcessParams(), None, ())
    _, r0, _ = B.process_job(job, st0, ph)
    p90, r90, thumb = B.process_job(job, B.EditState(P.ProcessParams(), None, (), 90), ph)
    assert p90.rotation == 90 and r90.alpha.shape == (900, 600)
    assert _iou(r90.mask, np.rot90(r0.mask, -1)) > 0.95
    s0, s90 = B.ex.source_from_result(r0), B.ex.source_from_result(r90)
    assert abs(s90.size_px[0] - s0.size_px[1]) <= 2 and abs(s90.size_px[1] - s0.size_px[0]) <= 2
    assert abs(r90.size_mm[0] - r0.size_mm[1]) < 0.5 and abs(r90.size_mm[1] - r0.size_mm[0]) < 0.5
    # an already turned photo passed back to the worker is turned from its upright copy, not twice
    p180, r180, _ = B.process_job(job, B.EditState(P.ProcessParams(), None, (), 180), p90)
    assert p180.rotation == 180 and np.array_equal(p180.rgb, np.rot90(ph.rgb, 2))


def test_turn_result_is_the_rotated_last_result():
    ph = _photo()
    res = P.process(ph, P.ProcessParams())
    t = R.turn_result(res, ph.size, 1)
    assert np.array_equal(t.mask, np.rot90(res.mask, -1)) and np.array_equal(t.alpha, np.rot90(res.alpha, -1))
    assert t.frame == R.turn_frame(res.frame, ph.size, 1) and t.size_mm == res.size_mm[::-1]
    assert R.turn_result(res, ph.size, 4) is res


def test_job_sync_orientation_turns_photo_result_and_source():
    ph = _photo()
    job = B.Job(photo=ph, name="sheet.png")
    job.apply_result(ph, P.process(ph, P.ProcessParams()), job.version)
    w0, h0 = job.source.size_px
    job.push(B.EditState(P.ProcessParams(), None, (), 90))
    assert job.sync_orientation() is True
    assert job.photo.size == (600, 900) and job.result.mask.shape == (900, 600)
    assert job.source.size_px == (h0, w0)                      # Ctrl+S before the new result exports it turned
    assert job.busy and job.sync_orientation() is False         # the reprocessing is still due


# ------------------------------------------------------------------ batch: per photo only
def test_apply_to_all_keeps_each_photos_rotation():
    bt = B.Batch([Path("a.png"), Path("b.png")])
    a, b = bt.items
    a.push(B.EditState(P.ProcessParams(), (1, 2, 30, 40), (), 270))
    changed = bt.apply_params_to_all(P.ProcessParams(sensitivity=80), source=a)
    assert changed == [b]
    assert b.state.rotation == 0 and b.state.params.sensitivity == 80
    assert a.state.rotation == 270 and a.state.frame == (1, 2, 30, 40)
    b.push(B.EditState(P.ProcessParams(), None, (), 90))
    bt.apply_params_to_all(P.ProcessParams(denoise=10), source=a)
    assert b.state.rotation == 90 and b.state.params.denoise == 10


# ------------------------------------------------------------------ i18n and help
def test_texts_ru_en():
    r = rows()
    assert r["process.tool.rotate_left"][2:4] == ["Повернуть против часовой стрелки (Ctrl+Shift+R)",
                                                 "Rotate counterclockwise (Ctrl+Shift+R)"]
    assert r["process.tool.rotate_right"][2:4] == ["Повернуть по часовой стрелке (Ctrl+R)", "Rotate clockwise (Ctrl+R)"]
    assert r["help.process.rotate_title"][2:4] == ["Поворот фото", "Rotate photo"]
    assert "Ctrl+Shift+R (против часовой стрелки) и Ctrl+R (по часовой стрелке)" in r["help.process.rotate"][2]
    assert "файлы сохраняются уже повёрнутыми" in r["help.process.rotate"][2]
    assert "(EXIF)" in r["help.process.rotate_exif"][2] and "(EXIF)" in r["help.process.rotate_exif"][3]
    assert "Ctrl+Z" in r["help.process.rotate_undo"][2] and "«Сбросить к авто»" in r["help.process.rotate_undo"][2]
    assert r["help.process.frame3"][2].endswith("и исходное положение фото.")
    assert "Рамка обрезки, ластик и поворот не меняются." in r["help.batch.all_text"][2]
    assert "rotate the photo" in r["help.start.how2"][3]
    for f, s in (("README.md", "rotate the photo"), ("README.ru.md", "поверните фото")):
        assert s in (ROOT / f).read_text(encoding="utf-8")


def test_help_card_and_icons():
    fh = pytest.importorskip("ui.dialogs.formats_help")
    r = rows()
    fake = SimpleNamespace(t=lambda k, **kw: r[k][2] if k in r else k)
    blocks = fh.generic_blocks(fake, "process")
    card = next(d for k, d in blocks if k == "card" and d[1] == "Поворот фото")
    assert card[0] == "hc_rotate" and len(card[2]) == 3
    for n in ("rotate_left", "rotate_right", "hc_rotate"):
        im = Image.open(ROOT / "assets" / "icons" / f"{n}.png")
        assert im.size == (96, 96) and im.mode == "RGBA" and im.getchannel("A").getbbox()


# ------------------------------------------------------------------ the window (Ctrl+R, undo, reset, toolbar)
@pytest.fixture(scope="module")
def sheet_file(tmp_path_factory):
    p = tmp_path_factory.mktemp("r123") / "sheet.png"
    _sheet().save(p, dpi=(300, 300))
    return p


def _open(app, path):
    close_all()
    app.go_home()
    app.open_paths([path])
    pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.processed and not app.job.busy,
         timeout=30)
    pump(app, 100)


def _idle(app):
    pump(app, until=lambda: not app.job.busy, timeout=30)
    pump(app, 50)


def _key(app, shift=False):
    ws = app.root.tk.call("tk", "windowingsystem")
    return app._ctrl_key(SimpleNamespace(keysym="R" if shift else "r", keycode=27, state=1 if shift else 0)) \
        if ws else None


def test_toolbar_rotate_group(app, sheet_file):
    _open(app, sheet_file)
    tb = app.process_page.toolbar
    assert tb.rot_left.lx == tb.redo.lx + 32 + 17 and tb.rot_right.lx == tb.rot_left.lx + 36
    assert tb.sep2_x == tb.redo.lx + 32 + 8
    assert (tb.rot_left.lw, tb.rot_left.lh, tb.rot_left.ly) == (32, 32, 6)
    assert tb.rot_left.tooltip() == "Повернуть против часовой стрелки (Ctrl+Shift+R)"
    assert tb.rot_right.tooltip() == "Повернуть по часовой стрелке (Ctrl+R)"
    assert tb.zoom_out.lx > tb.rot_right.lx + 32


def test_rotate_undo_redo_reset(app, sheet_file):
    _open(app, sheet_file)
    job = app.job
    w, h = job.photo.size
    app.process_page.on_frame((100, 80, 300, 200))
    app.process_page.on_erase(P.EraserStroke(((150.0, 120.0), (200.0, 130.0)), 5.0))
    _idle(app)
    app.rotate(1)
    assert job.state.rotation == 90 and job.photo.size == (h, w)          # turned at once
    assert job.result.mask.shape == (w, h)
    assert job.state.frame == R.turn_frame((100, 80, 300, 200), (w, h), 1)
    assert job.state.eraser[0].points[0] == R.turn_point(150.0, 120.0, (w, h), 1)
    assert app.process_page.preview.zoom == 1.0 and app.process_page.preview.center is None
    _idle(app)
    assert job.result.mask.shape == (w, h)
    app.undo()
    assert job.state.rotation == 0 and job.photo.size == (w, h) and job.state.frame == (100, 80, 300, 200)
    app.redo()
    assert job.state.rotation == 90 and job.photo.size == (h, w)
    _key(app, shift=True)                                                  # Ctrl+Shift+R: back left
    assert job.state.rotation == 0
    _key(app)
    _key(app)                                                              # Ctrl+R twice: 180°
    assert job.state.rotation == 180 and job.photo.size == (w, h)
    _idle(app)
    app.process_page.reset_frame()                                         # «Сбросить к авто»
    assert job.state.rotation == 0 and job.state.frame is None
    assert np.allclose(job.state.eraser[0].points, ((150.0, 120.0), (200.0, 130.0)))
    _idle(app)
    assert job.result.mask.shape == (h, w)


def test_rotate_only_on_screen_2(app, sheet_file):
    _open(app, sheet_file)
    job = app.job
    app.go_export()
    pump(app, 100)
    assert app.page == "export"
    _key(app)
    assert job.state.rotation == 0
    app.back_to_process()
    pump(app, 100)
    app.rotate(-1)
    assert job.state.rotation == 270
    _idle(app)
