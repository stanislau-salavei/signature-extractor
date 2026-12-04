"""Stage 1–2 core: input scanning, loading, processing, frame, eraser, ink states, history."""
import base64
import glob
import hashlib
import io
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image
from PIL import ImageDraw

from core import processing as P
from core.history import HistoryStack
from tests.i18n_prompt_diff import R48


def make_photo(ink=(30, 50, 150), size=(1200, 800), dpi=300, lines=True):
    img = Image.new("RGB", size, (246, 244, 238))
    d = ImageDraw.Draw(img)
    if lines:
        for y in range(60, size[1], 60):
            d.line((0, y, size[0], y), fill=(200, 205, 215), width=1)
    pts = [(300 + i * 12, 400 + int(60 * np.sin(i / 3))) for i in range(50)]
    d.line(pts, fill=ink, width=6)
    d.line((320, 470, 900, 440), fill=ink, width=5)
    buf = io.BytesIO()
    img.save(buf, "PNG", dpi=(dpi, dpi))
    return buf.getvalue()


@pytest.fixture
def photo_file(tmp_path):
    p = tmp_path / "IMG_4821.png"
    p.write_bytes(make_photo())
    return p


def load(p):
    img, dpi = P.load_image(p)
    return P.prepare_photo(img, dpi, p.name)


def test_scan_inputs_sorts_files(tmp_path, photo_file):
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / ".hidden.png").write_bytes(b"x")
    big = tmp_path / "big.jpg"
    with big.open("wb") as f:
        f.truncate(P.MAX_FILE_BYTES + 1)
    res = P.scan_inputs([tmp_path])
    assert [p.name for p in res.photos] == ["IMG_4821.png"]
    assert [p.name for p in res.skipped_other] == ["notes.txt"]
    assert [p.name for p in res.too_large] == ["big.jpg"]


def test_supported_extensions():
    for ext in (".jpg", ".JPEG", ".png", ".heic", ".tif", ".webp", ".bmp"):
        assert P.is_supported_image(Path("a" + ext))
    assert not P.is_supported_image(Path("a.pdf"))


def test_load_reads_dpi(photo_file):
    img, dpi = P.load_image(photo_file)
    assert img.size == (1200, 800)
    assert dpi == pytest.approx(300, abs=1)


def test_damaged_file_raises(tmp_path):
    bad = tmp_path / "scan.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(P.ImageLoadError):
        P.load_image(bad)


def test_large_photo_downscaled():
    img = Image.new("RGB", (6400, 1000), "white")
    ph = P.prepare_photo(img, 600, "x.png")
    assert max(ph.size) == P.WORK_MAX_SIDE
    assert ph.work_dpi == pytest.approx(300)


def test_process_finds_signature_and_removes_lines(photo_file):
    ph = load(photo_file)
    res = P.process(ph, P.ProcessParams())
    assert not res.empty
    x, y, w, h = res.frame
    assert 250 <= x <= 330 and 300 <= y <= 360 and w > 550
    # ruled line far from the signature is removed
    assert not res.mask[60, 50:250].any()
    assert res.ink_state in ("found", "same")


def test_ink_found_close_to_real_colour(photo_file):
    res = P.process(load(photo_file), P.ProcessParams())
    if res.ink_state == "found":
        assert np.abs(np.array(res.ink_rgb) - np.array((30, 50, 150))).max() < 60


def test_ink_filter_off_state(photo_file):
    res = P.process(load(photo_file), P.ProcessParams(ink_filter=False))
    assert res.ink_state == "off"


def test_manual_ink(photo_file):
    ph = load(photo_file)
    rgb = P.sample_color(ph, 300, 400 + int(60 * np.sin(0)))
    res = P.process(ph, P.ProcessParams(ink_mode="manual", ink_rgb=rgb))
    assert res.ink_state == "manual" and not res.empty


def test_custom_frame_limits_mask(photo_file):
    ph = load(photo_file)
    res = P.process(ph, P.ProcessParams(), frame=(280, 300, 200, 200))
    ys, xs = np.nonzero(res.mask)
    assert xs.min() >= 280 and xs.max() < 480
    assert res.frame == (280, 300, 200, 200)


def test_frame_clamped():
    assert P.clamp_frame((-10, -10, 50, 50), 100, 100)[:2] == (0, 0)
    x, y, w, h = P.clamp_frame((90, 90, 50, 50), 100, 100)
    assert x + w <= 100 and y + h <= 100


def test_eraser_removes_ink(photo_file):
    ph = load(photo_file)
    base = P.process(ph, P.ProcessParams())
    stroke = P.EraserStroke(points=tuple((float(x), 440.0) for x in range(320, 900, 10)), radius=40)
    er = P.process(ph, P.ProcessParams(), frame=base.frame, eraser=[stroke])
    assert er.mask.sum() < base.mask.sum()
    assert not er.mask[430:450, 400:800].any()


def test_empty_photo_reports_no_signature():
    ph = P.prepare_photo(Image.new("RGB", (800, 600), (250, 250, 250)), None, "blank.png")
    res = P.process(ph, P.ProcessParams())
    assert res.empty


def test_result_rgba_colour(photo_file):
    res = P.process(load(photo_file), P.ProcessParams())
    im = P.result_rgba(res, (0, 0, 0))
    assert im.mode == "RGBA" and im.size == res.mask.shape[::-1]


def test_fine_tune_thickness_changes_mask(photo_file):
    ph = load(photo_file)
    thin = P.process(ph, P.ProcessParams(thickness=-2)).mask.sum()
    thick = P.process(ph, P.ProcessParams(thickness=2)).mask.sum()
    assert thick > thin


def test_history_undo_redo():
    h = HistoryStack()
    for s in (1, 2, 3):
        h.push(s)
    assert h.can_undo()
    assert h.undo() == 2
    assert h.undo() == 1
    assert h.redo() == 2
    h.push(9)
    assert not h.can_redo()


"""Remarks 46–58 (2026-11-18, «Вноси правки»): update «Отмена» width (46), Settings colour card (47),
«Требует внимания» for doubts (48), help texts (49), «Толщина DXF» (50), Export card order (51), blue ink
over a stamp (52), a separate flourish (53), DPI 72 (54), print / stamp next to blue ink (55, 56),
crossed strokes in the auto frame (57), swatches wrap + «Удалить цвет» on screen 3 (58)."""


# ================================================================== synthetic photos
PAPER = (239, 236, 227)


BLUE = (30, 45, 140)


RED = (200, 40, 40)


def _signature(d, ox=0, oy=0, color=BLUE, width=8):
    pts = [(150 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


def _photo(size=(1000, 640)):
    return Image.new("RGB", size, PAPER)


def _process(img, dpi=300.0, frame=None, **kw):
    ph = P.prepare_photo(img, dpi, "t.png")
    return ph, P.process(ph, P.ProcessParams(**kw), frame=frame)


# ------------------------------------------------------------------ 54
def test_r54_dpi_72_and_absurd_values_count_as_missing():
    for v, exp in ((72, None), (72.0, None), (50, None), (96, 96.0), (300, 300.0), (299.9994, 299.9994),
                   (10000, None), ((72, 72), None), ((600, 600), 600.0)):
        im = Image.new("RGB", (10, 10))
        im.info["dpi"] = v
        assert P.read_dpi(im) == exp, v
    buf = io.BytesIO()
    _photo((200, 100)).save(buf, "JPEG", dpi=(72, 72))
    img, dpi = P.load_image_bytes(buf.getvalue())
    assert dpi is None


# ------------------------------------------------------------------ 52 / 56
def _stamped(blue_share=True):
    im = _photo()
    d = ImageDraw.Draw(im)
    for r in (230, 200, 140):          # a big red stamp …
        d.ellipse((260 - r, 330 - r, 260 + r, 330 + r), outline=RED, width=10)
    d.polygon([(260, 220), (300, 380), (170, 290), (350, 290), (220, 380)], outline=RED, width=8)
    _signature(d, ox=40, oy=10)          # … with a blue signature over it
    return im


def test_r52_blue_ink_is_preferred_over_a_red_stamp():
    ph, r = _process(_stamped())
    assert r.ink_state == "found"
    hue, chroma = P.lab_hue_chroma(r.ink_rgb)
    assert P.BLUE_HUE[0] <= hue < P.BLUE_HUE[1], r.ink_rgb
    # remark 56: the stamp rings are not in the result
    rgb = ph.rgb[r.mask].astype(int)
    reddish = (rgb[:, 0] - rgb[:, 2] > 40).mean()
    assert reddish < 0.02, reddish


def test_r52_red_ink_alone_is_still_found():
    im = _photo()
    _signature(ImageDraw.Draw(im), color=RED)
    _ph, r = _process(im)
    assert r.ink_state == "found" and r.stroke_count >= 1
    assert "stamp_ink" in r.doubts              # 48, criterion 6: the ink has a stamp colour


# ------------------------------------------------------------------ 55
def test_r55_print_next_to_blue_ink_is_dropped():
    im = _photo()
    d = ImageDraw.Draw(im)
    _signature(d)
    for y in (380, 410):                 # dark grey «printed» lines crossing the signature area
        for x in range(120, 700, 18):
            d.rectangle((x, y, x + 10, y + 12), fill=(40, 40, 44))
    ph, r = _process(im)
    rgb = ph.rgb[r.mask].astype(int)
    grey = (np.abs(rgb[:, 2] - rgb[:, 0]) < 15).mean()
    assert grey < 0.03, grey


# ------------------------------------------------------------------ 53 / 57
def test_r53_separate_flourish_is_inside_the_auto_frame():
    im = _photo((1200, 700))
    d = ImageDraw.Draw(im)
    _signature(d, ox=100, oy=-40)
    # underline ~10 mm below the signature, a hand-drawn arc (remark 72: a ruler-straight line that runs
    # past the signature on both ends is ruling and goes, see tests/test_ruling.py)
    arc = [(180 + 720 * k / 40, 470 - 20 * k / 40 + 60 * (k / 40) * (1 - k / 40)) for k in range(41)]
    d.line(arc, fill=BLUE, width=7, joint="curve")
    ph, r = _process(im)
    fx, fy, fw, fh = r.frame
    assert fy + fh > 470 and fx < 180 and fx + fw > 900, r.frame
    assert r.stroke_count == 2


def test_r53_printed_text_line_is_not_a_flourish():
    im = _photo((1200, 700))
    d = ImageDraw.Draw(im)
    _signature(d, ox=100, oy=-40)
    for x in range(200, 860, 22):        # a line of «letters» under the signature
        d.rectangle((x, 455, x + 12, 470), fill=BLUE)
    _ph, r = _process(im)
    fx, fy, fw, fh = r.frame
    assert fy + fh < 455, r.frame


def test_r57_auto_frame_takes_crossed_strokes_whole():
    m = np.zeros((400, 600), bool)
    m[100:300, 200:400] = False
    yy, xx = np.ogrid[:400, :600]
    m |= (np.abs(yy - 200) < 4) & (xx > 220) & (xx < 420)       # main stroke
    m |= (np.abs(yy - 170) < 4) & (xx > 150) & (xx < 260)       # separate stroke reaching 15 px left of the box
    m |= (np.abs(yy - 230) < 4) & (xx > 240) & (xx < 400)
    x, y, w, h = P.auto_frame_for(m, 300.0)
    assert x <= 150 - 4, (x, y, w, h)


def test_r57_tight_crop_png_is_not_cut():
    im = Image.new("RGBA", (500, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.line([(0, 250), (499, 40)], fill=(30, 50, 255, 255), width=6)    # touches both edges
    d.line([(40, 60), (120, 200), (200, 60)], fill=(30, 50, 255, 255), width=6)
    ph, r = _process(im, dpi=None)
    full = P.process(ph, P.ProcessParams(), frame=(0, 0, 500, 300)).mask
    assert int(full.sum()) - int(r.mask.sum()) <= 2
    assert r.doubts == ()                        # 48: the photo edge does not count as a cut


# ------------------------------------------------------------------ 48: criteria
def test_r48_clean_signature_has_no_doubts():
    im = _photo()
    _signature(ImageDraw.Draw(im))
    _ph, r = _process(im)
    assert r.stroke_count >= 1 and r.doubts == ()


def test_r48_pale_signature():
    im = _photo()
    _signature(ImageDraw.Draw(im), color=(188, 191, 217))     # darkness ≈ 42 of 255
    _ph, r = _process(im, sensitivity=100)
    assert r.stroke_count >= 1 and "pale" in r.doubts


def test_r48_busy_background():
    im = _photo()
    d = ImageDraw.Draw(im)
    _signature(d)
    for x in range(160, 640, 40):           # remark 68: only fragments > 1 mm² count (15 px ≈ 1.4 mm²)
        for y in range(385, 545, 40):
            d.ellipse((x, y, x + 15, y + 15), fill=BLUE)
    _ph, r = _process(im, denoise=0)
    assert "busy" in r.doubts


def test_r48_cut_by_user_frame_is_not_reported_but_auto_cut_is():
    im = _photo()
    _signature(ImageDraw.Draw(im))
    ph, r = _process(im, frame=(300, 200, 120, 200))
    assert "cut" not in r.doubts and "several" not in r.doubts       # the user drew this frame
    dark = P._darkness(ph, True)
    mask = r.mask
    pre = P.process(ph, P.ProcessParams(), frame=(0, 0, 1000, 640)).mask
    assert "cut" in P.assess_doubts(ph, dark, mask, (300, 200, 120, 200), pre, None, auto_frame=True)


def test_r48_too_few_and_dense():
    im = _photo((2000, 1400))
    ImageDraw.Draw(im).ellipse((990, 690, 1000, 700), fill=BLUE)
    _ph, r = _process(im, denoise=0)
    assert r.stroke_count >= 1 and "few" in r.doubts
    im = _photo()
    d = ImageDraw.Draw(im)
    for k in range(0, 160, 7):            # dense hatching: strokes cover most of the frame
        d.line([(300, 200 + k), (520, 200 + k)], fill=BLUE, width=5)
    _ph, r = _process(im)
    assert "dense" in r.doubts


def test_r48_several_signatures():
    im = _photo((1800, 640))
    d = ImageDraw.Draw(im)
    _signature(d)
    _signature(d, ox=900)
    _ph, r = _process(im)
    assert "several" in r.doubts


def test_r48_stamp_under_signature_is_a_doubt():
    _ph, r = _process(_stamped())
    assert "stamp_ink" in r.doubts


# ------------------------------------------------------------------ regression on the user's photos (if present)
@pytest.mark.skipif(not (R48 / "zip3").exists(), reason="user test photos not on this machine")
def test_r48_clean_photoshop_pngs_pass_and_photos_with_stamps_are_marked():
    files = sorted(glob.glob(str(R48 / "zip3" / "*" / "*.png")))
    assert len(files) == 59
    marked = {}
    for f in files:
        img, dpi = P.load_image(Path(f))
        ph = P.prepare_photo(img, dpi, Path(f).name)
        r = P.process(ph, P.ProcessParams())
        assert r.stroke_count > 0, f
        if r.doubts:
            marked[Path(f).name] = r.doubts
        if hashlib.md5(Path(f).name.encode()).hexdigest() == "3982a02b317e8a239158fbb80cf8c68a":   # local photo 4          # 57: the tip of «Л» is no longer cut
            H, W = r.mask.shape
            full = P.process(ph, P.ProcessParams(), frame=(0, 0, W, H)).mask
            assert int(full.sum()) == int(r.mask.sum())
    assert marked == {}
    for name in ("p3.jpg", "p4.jpg"):
        img, dpi = P.load_image(R48 / name)
        assert dpi is None                                # 54: the files say 72 DPI
        r = P.process(P.prepare_photo(img, dpi, name), P.ProcessParams())
        assert r.doubts, name
        if name == "p3.jpg":                              # 52 / 53: the blue pen, with the underline
            hue, _c = P.lab_hue_chroma(r.ink_rgb)
            assert P.BLUE_HUE[0] <= hue < P.BLUE_HUE[1] and r.stroke_count <= 3


ROOT = Path(__file__).resolve().parents[1]


CSV = ROOT / "i18n" / "strings_ru_en.csv"


PAPER_r8 = (239, 236, 227)


DARK = (38, 32, 34)


STAMP = (110, 150, 205)       # light azure stamp (L* ≈ 60)


def _photo_r8(size=(1000, 640)):
    return Image.new("RGB", size, PAPER_r8)


def _stamp(d, cx=420, cy=300, color=STAMP):
    for r, w in ((230, 16), (170, 8)):
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=color, width=w)
    for k in range(10):
        d.rectangle((cx - 140 + 28 * k, cy - 20, cx - 128 + 28 * k, cy + 20), fill=color)


def _sig_mask(img_size, **kw):
    im = Image.new("L", img_size, 0)
    _signature(ImageDraw.Draw(im), color=255, **kw)
    return np.asarray(im) > 0


# ------------------------------------------------------------------ 63, 64, 65
def test_r63_dark_signature_over_light_blue_stamp_is_the_ink():
    im = _photo_r8()
    d = ImageDraw.Draw(im)
    _stamp(d)
    _signature(d, color=DARK, width=14)
    _ph, r = _process(im)
    assert r.ink_state == "found"
    assert max(r.ink_rgb) < 90                       # the pen, not the stamp (110, 150, 205)
    sig = _sig_mask(im.size, width=14)
    assert (r.mask & sig).sum() >= 0.85 * sig.sum()
    ring = np.zeros(sig.shape, bool)
    ring[60:110, 380:460] = True                    # top of the outer ring, far from the signature
    assert (r.mask & ring).sum() == 0
    assert "ink_stamp" in r.doubts                  # remark 65: marked, export open


def test_r64_light_blue_group_is_not_preferred_over_dark_ink():
    im = _photo_r8()
    d = ImageDraw.Draw(im)
    _stamp(d)
    _signature(d, color=DARK, width=14)
    ph = P.prepare_photo(im, 300.0, "t.png")
    core = P._soft_alpha(P._darkness(ph, True), P.DEFAULT_SENSITIVITY) > 0.5
    raw, sep = P._detect_ink_raw(ph, core)
    assert P._lab_l(raw) > P.BLUE_MAX_L or raw[2] < 120     # the light blue median is not taken as «blue ink»
    rgb, sep, stamp_like = P.detect_ink_ex(ph, core)
    assert stamp_like and sep and max(rgb) < 90


def test_r65_light_blue_auto_ink_is_marked_and_clean_blue_is_not():
    im = _photo_r8()
    _signature(ImageDraw.Draw(im), color=(105, 140, 200))
    _ph, r = _process(im)
    assert "ink_stamp" in r.doubts
    im = _photo_r8()
    _signature(ImageDraw.Draw(im))
    _ph, r = _process(im)
    assert r.doubts == ()


# ------------------------------------------------------------------ 66
def test_r66_exclude_colour_removes_a_same_hue_lighter_stamp_in_manual_mode():
    im = _photo_r8()
    d = ImageDraw.Draw(im)
    _stamp(d, color=(70, 90, 175))
    _signature(d)
    ph = P.prepare_photo(im, 300.0, "t.png")
    ring = np.zeros((640, 1000), bool)
    ring[60:110, 380:460] = True
    base = P.process(ph, P.ProcessParams(ink_mode="manual", ink_rgb=BLUE))
    ex_ = P.process(ph, P.ProcessParams(ink_mode="manual", ink_rgb=BLUE, exclude_rgb=(70, 90, 175)))
    sig = _sig_mask(im.size)
    assert (ex_.mask & ring).sum() < 0.2 * max(1, (base.mask & ring).sum()) or (base.mask & ring).sum() == 0
    assert (ex_.mask & sig).sum() >= 0.7 * sig.sum()
    # auto mode ignores the excluded colour
    a1 = P.process(ph, P.ProcessParams())
    a2 = P.process(ph, P.ProcessParams(exclude_rgb=(70, 90, 175)))
    assert np.array_equal(a1.mask, a2.mask)


def test_r66_exclude_weight_is_soft_and_symmetric():
    im = _photo_r8((40, 10))
    a = np.asarray(im).copy()
    a[:, :20] = BLUE
    a[:, 20:] = (120, 150, 210)
    ph = P.prepare_photo(Image.fromarray(a), 300.0, "t.png")
    w = P.exclude_weight(ph, BLUE, (120, 150, 210))
    assert w[:, :20].min() == 1.0 and w[:, 20:].max() == 0.0


# ------------------------------------------------------------------ 67
def _table(d, x0=40, y0=60, cols=(0, 420, 900), rows_=(0, 130, 300, 470), color=DARK, width=5):
    for c in cols:
        d.line((x0 + c, y0, x0 + c, y0 + rows_[-1]), fill=color, width=width)
    for r in rows_:
        d.line((x0, y0 + r, x0 + cols[-1], y0 + r), fill=color, width=width)


def test_r67_table_borders_are_found_and_a_lone_long_stroke_is_not():
    im = Image.new("L", (1000, 640), 0)
    d = ImageDraw.Draw(im)
    _table(d, color=255)
    m = np.asarray(im) > 0
    lines = P.long_lines(m, 300 / 25.4)
    assert lines is not None and lines.sum() >= 0.9 * m.sum()
    im = Image.new("L", (1000, 640), 0)
    ImageDraw.Draw(im).line((100, 300, 900, 310), fill=255, width=6)    # an underline alone stays
    assert P.long_lines(np.asarray(im) > 0, 300 / 25.4) is None


def test_r67_auto_frame_does_not_take_the_whole_table():
    im = _photo_r8((1100, 640))
    d = ImageDraw.Draw(im)
    _table(d, color=DARK)
    # a signature in the right cell of the middle row and a printed word in the left cell
    pts = [(520 + 45 * k, 280 + (45 if k % 2 else -45)) for k in range(9)]
    d.line(pts, fill=DARK, width=7, joint="curve")
    for k in range(6):
        d.rectangle((90 + 40 * k, 250, 115 + 40 * k, 290), fill=DARK)
    _ph, r = _process(im, ink_filter=False)
    x, y, w, h = r.frame
    assert x > 430 and w < 560 and h < 300, r.frame


# ------------------------------------------------------------------ 59
def test_r59_signature_beats_a_bigger_cluster_of_handwritten_letters():
    im = _photo_r8((1900, 700))
    d = ImageDraw.Draw(im)
    _signature(d)                                        # ~ 440 × 110 px, one stroke
    for row in range(3):                                 # a name + date: many small letters, more ink
        for k in range(24):
            x, y = 1000 + 34 * k, 180 + 90 * row
            d.ellipse((x, y, x + 22, y + 36), outline=BLUE, width=6)
    ph = P.prepare_photo(im, 300.0, "t.png")
    r = P.process(ph, P.ProcessParams())
    letters = np.zeros(r.mask.shape, bool)
    letters[:, 990:] = True
    full = P.process(ph, P.ProcessParams(), frame=(0, 0, 1900, 700)).mask
    assert (full & letters).sum() > (full & ~letters).sum()     # the letters hold more ink …
    x, y, w, h = r.frame
    assert x + w < 990, r.frame                                 # … but the frame is on the signature
    assert "several" in r.doubts


# ------------------------------------------------------------------ 68
def test_r68_tiny_specks_do_not_make_a_busy_background():
    im = _photo_r8()
    d = ImageDraw.Draw(im)
    _signature(d)
    for x in range(160, 640, 12):
        for y in range(385, 545, 12):
            d.ellipse((x, y, x + 5, y + 5), fill=BLUE)          # ≈ 0.15 mm² each
    _ph, r = _process(im, denoise=0)
    n = int(r.mask[:, :].sum())
    assert n > 0 and "busy" not in r.doubts


# ------------------------------------------------------------------ 62
def test_r62_reasons_one_per_line():
    from core.i18n import I18n
    from ui.pages.process_page import doubt_text
    i = I18n(CSV, "ru")
    assert doubt_text(i.t, ("pale", "several")) == ("Подпись бледная — проверьте, все ли штрихи на месте\n"   # 89
                                                   "На фото несколько подписей — проверьте, выбрана ли нужная")
    assert doubt_text(i.t, ("ink_stamp",)) == "Цвет чернил похож на печать — проверьте подпись"
    assert doubt_text(i.t, ()) == ""


# ------------------------------------------------------------------ zip4 (user photos, local only)
@pytest.mark.skipif(not (R48 / "zip4").exists(), reason="user test photos not on this machine")
def test_r63_zip4_blue_stamp_photos_keep_the_signature():
    for name in ("IMG_20261118_194541.jpg", "IMG_20261118_194604.jpg"):
        img, dpi = P.load_image(R48 / "zip4" / name)
        ph = P.prepare_photo(img, dpi, name)
        r = P.process(ph, P.ProcessParams())
        assert max(r.ink_rgb) < 80, (name, r.ink_rgb)      # the pen, not the stamp (≈ 111, 143, 170)
        assert "ink_stamp" in r.doubts and "busy" not in r.doubts


PAPER_r9 = (246, 245, 241)


def _process_r9(img, dpi=300.0):
    ph = P.prepare_photo(img, dpi, "t.png")
    return ph, P.process(ph, P.ProcessParams())


def _sig(d, ox=0, oy=0, color=BLUE, width=8):
    pts = [(400 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


# ------------------------------------------------------------------ 76
def test_r76_ink_detection_is_repeatable_whatever_the_rng_state():
    im = Image.new("RGB", (1200, 640), PAPER_r9)
    d = ImageDraw.Draw(im)
    _sig(d)
    d.text((100, 500), "Иванов И.И. 12.03.2026", fill=(40, 40, 40))
    for k in range(12):
        d.ellipse((150 + 70 * k, 560, 170 + 70 * k, 580), fill=(150, 60, 60))
    out = []
    for seed in (1, 999, 31337):
        cv2.setRNGSeed(seed)
        _, r = _process_r9(im)
        out.append((r.ink_rgb, tuple(r.frame), int(r.mask.sum()), r.ink_state, tuple(r.doubts)))
    assert out[0] == out[1] == out[2]


def test_r99_heic_sample_decodes(tmp_path):
    from core import processing as P
    from ui import smoke
    assert P.heif_available()
    p = tmp_path / "s.HEIC"
    p.write_bytes(base64.b64decode(smoke.SMOKE_HEIC))
    img, dpi = P.load_image(p)
    assert img.size == (64, 48) and img.mode == "RGB" and dpi is None
    assert np.abs(np.asarray(img).astype(int) - 250).max() <= 2


# ================================================================== 101: PNG decoded once; B13: one orientation table
def _png_with_exif_after_idat(path, orientation):
    import io
    import struct
    import zlib
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (30, 20), (250, 250, 250)).save(buf, "PNG")
    raw = buf.getvalue()
    e = Image.Exif()
    e[0x0112] = orientation
    data = e.tobytes()
    chunk = struct.pack(">I", len(data)) + b"eXIf" + data + struct.pack(">I", zlib.crc32(b"eXIf" + data) & 0xFFFFFFFF)
    path.write_bytes(raw[:-12] + chunk + raw[-12:])          # IEND is the last 12 bytes


def test_r101_png_orientation_without_pixel_decoding(tmp_path, monkeypatch):
    from PIL import Image, PngImagePlugin
    from core import processing as P
    e = Image.Exif()
    e[0x0112] = 6
    before = tmp_path / "before.png"
    Image.new("RGB", (30, 20), (250, 250, 250)).save(before, exif=e.tobytes())
    after = tmp_path / "after.png"
    _png_with_exif_after_idat(after, 6)
    plain = tmp_path / "plain.png"
    Image.new("RGB", (30, 20), (250, 250, 250)).save(plain)
    assert not P.png_meta_after_idat(before) and not P.png_meta_after_idat(plain) and P.png_meta_after_idat(after)
    loads = []
    real = PngImagePlugin.PngImageFile.load
    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", lambda self: loads.append(1) or real(self))
    for p in (before, plain):
        loads.clear()
        img, _ = P.load_image(p)
        assert not loads, p                                          # pixels decoded once (OpenCV)
    assert P.load_image(before)[0].size == (20, 30) and P.load_image(plain)[0].size == (30, 20)
    loads.clear()
    assert P.load_image(after)[0].size == (20, 30) and loads         # rare file: the old, slow way
    (tmp_path / "cut.png").write_bytes(plain.read_bytes()[:20])
    assert P.png_meta_after_idat(tmp_path / "cut.png")


def test_b13_one_orientation_table():
    from PIL import Image, ImageOps
    from core import processing as P
    assert P.ORIENTATION_TRANSPOSE[6] is Image.Transpose.ROTATE_270 and len(P.ORIENTATION_TRANSPOSE) == 7
    im = Image.new("RGB", (5, 3))
    im.putpixel((0, 0), (255, 0, 0))
    for o in range(1, 9):
        e = Image.Exif()
        e[0x0112] = o
        im.info["exif"] = e.tobytes()
        im._exif = None
        a = P._normalize(im)
        b = ImageOps.exif_transpose(im)
        assert a.size == b.size and a.tobytes() == b.tobytes(), o


# ================================================================== 100: smaller functions
def test_r100_process_stages_and_settings_schema():
    from core import processing as P
    from core import settings as St
    for name in ("_ink_stage", "_mask_stage", "_frame_stage", "_assemble_result"):
        assert callable(getattr(P, name))
    assert set(St.SETTINGS_SCHEMA) <= set(St.DEFAULT_SETTINGS)
    ok = [("theme", "dark"), ("png_resolution", 600), ("crop_margin_mm", 0.5), ("default_formats", ["PNG"]),
          ("save_folder", None), ("settings_version", 3), ("dxf_line_mm", 0.18)]
    bad = [("theme", "blue"), ("png_resolution", True), ("crop_margin_mm", 101), ("default_formats", ["GIF"]),
           ("save_folder", 5), ("settings_version", True), ("dxf_line_mm", 0.001), ("svg_mode", "thick")]
    assert all(St._valid(k, v) for k, v in ok) and not any(St._valid(k, v) for k, v in bad)
    from ui.pages.export_page import _PreviewBox
    for name in ("_draw_png", "_draw_vector", "_draw_badge"):
        assert callable(getattr(_PreviewBox, name))
