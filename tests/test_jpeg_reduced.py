"""Remark 132: a big JPEG is decoded reduced (DCT scaling) to the working size instead of in full.
The working copy keeps the same size, scale and DPI; EXIF orientation, frame / eraser coordinates and the
exported file stay the same as with a full decode."""
import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from core import export as ex
from core import processing as P

W, H = 6800, 5000          # longer side // 2 = 3400 >= 3200 → decoded at 1/2


def _photo(path, orientation=1, size=(W, H)):
    w, h = size
    yy, xx = np.mgrid[0:h:8, 0:w:8]
    paper = (226 + 14 * np.sin(xx / 900.0) * np.cos(yy / 700.0)).astype(np.uint8)   # uneven light
    small = Image.fromarray(np.dstack([paper, paper - 4, paper - 12]).astype(np.uint8), "RGB")
    im = small.resize((w, h), Image.Resampling.BILINEAR)
    d = ImageDraw.Draw(im)
    for k in range(3):
        pts = [(1400 + 260 * i, 1800 + 900 * k + (300 if i % 2 else -300)) for i in range(14)]
        d.line(pts, fill=(28, 46, 150), width=22, joint="curve")
    d.ellipse((4800, 3700, 5100, 4000), outline=(28, 46, 150), width=18)
    exif = Image.Exif()
    exif[0x0112] = orientation
    im.save(path, quality=92, dpi=(300, 300), exif=exif)
    return path


@pytest.fixture(scope="module", params=[1, 6, 3, 8])
def pair(request, tmp_path_factory):
    p = _photo(tmp_path_factory.mktemp("r132") / f"big_{request.param}.jpg", request.param)
    full_img, full_dpi = P.load_image(p)
    red_img, red_dpi = P.load_image(p, P.WORK_MAX_SIDE)
    return request.param, full_img, full_dpi, red_img, red_dpi


def test_decoded_reduced_but_reports_the_stored_size(pair):
    orientation, full_img, _, red_img, _ = pair
    assert max(full_img.size) == W and P.source_size(full_img) == full_img.size
    assert max(red_img.size) == W // 2                                      # half the pixels per side
    assert P.source_size(red_img) == full_img.size                          # upright stored size
    if orientation in (6, 8):
        assert full_img.size == (H, W)                                      # EXIF turn applied once


def test_working_copy_same_size_scale_dpi(pair):
    _, full_img, full_dpi, red_img, red_dpi = pair
    a = P.prepare_photo(full_img, full_dpi, "big.jpg")
    b = P.prepare_photo(red_img, red_dpi, "big.jpg")
    assert (a.size, a.scale, a.dpi, a.work_dpi) == (b.size, b.scale, b.dpi, b.work_dpi)
    assert max(a.size) == P.WORK_MAX_SIDE and a.dpi == 300
    diff = np.abs(a.rgb.astype(np.int16) - b.rgb.astype(np.int16))
    psnr = 10 * np.log10(255.0 ** 2 / max(float((diff.astype(np.float64) ** 2).mean()), 1e-9))
    assert psnr > 40 and diff.mean() < 1.0, psnr          # only stroke edges differ by a few levels
    # the same picture, not a turned one: the strokes are in the same place
    assert np.corrcoef(a.lab[:, :, 0].ravel()[::7], b.lab[:, :, 0].ravel()[::7])[0, 1] > 0.995


def _iou(m1, m2):
    return np.logical_and(m1, m2).sum() / max(1, np.logical_or(m1, m2).sum())


def test_result_frame_eraser_and_export_unchanged(pair):
    _, full_img, full_dpi, red_img, red_dpi = pair
    a = P.prepare_photo(full_img, full_dpi, "big.jpg")
    b = P.prepare_photo(red_img, red_dpi, "big.jpg")
    ra, rb = P.process(a, P.ProcessParams()), P.process(b, P.ProcessParams())
    assert ra.frame == rb.frame and ra.stroke_count == rb.stroke_count
    assert _iou(ra.mask, rb.mask) > 0.97
    x, y, fw, fh = ra.frame
    frame = (x + 10, y + 10, fw - 20, fh - 20)
    cx, cy = x + fw // 2, y + fh // 2
    eraser = (P.EraserStroke(((cx - 80.0, cy), (cx + 80.0, cy)), 30.0),)
    ra = P.process(a, P.ProcessParams(), frame, eraser)
    rb = P.process(b, P.ProcessParams(), frame, eraser)
    assert ra.frame == rb.frame == frame                     # working px mean the same place
    er = P.eraser_mask(ra.mask.shape, eraser) > 0
    assert er.sum() > 1000 and np.mean(ra.mask[er] == rb.mask[er]) > 0.97     # erased in the same place
    assert _iou(ra.mask, rb.mask) > 0.97
    assert all(abs(u - v) < 0.15 for u, v in zip(ra.size_mm, rb.size_mm, strict=True))
    for key in (ex.SIZE_ORIGINAL, ex.SIZE_15X5):
        size = ex.size_choice_for_key(key, [])
        pa, pb = (Image.open(io.BytesIO(ex.build_outputs(
            ex.ExportJob(ex.source_from_result(r), size, 0.5, (0, 0, 0), 600, ("PNG",)))["PNG"])) for r in (ra, rb))
        assert pa.size == pb.size and pa.info.get("dpi") == pb.info.get("dpi")
        aa, ab = np.asarray(pa.getchannel("A")) > 127, np.asarray(pb.getchannel("A")) > 127
        assert _iou(aa, ab) > 0.95


def test_jpeg_that_cant_be_dct_reduced_is_reduced_after_decoding(tmp_path):
    p = _photo(tmp_path / "small.jpg", 6, size=(4000, 3000))       # 4000 // 2 < 3200 → full decode
    img, _ = P.load_image(p, P.WORK_MAX_SIDE)
    assert img.size == (2400, 3200) and P.source_size(img) == (3000, 4000)      # remark 143
    full, _ = P.load_image(p)
    assert full.size == (3000, 4000) and P.SOURCE_SIZE_KEY not in full.info
    a, b = P.prepare_photo(full, 300, "s.jpg"), P.prepare_photo(img, 300, "s.jpg")
    assert (a.size, a.scale) == (b.size, b.scale)
    assert np.abs(a.rgb.astype(np.int16) - b.rgb.astype(np.int16)).mean() < 1.0
    small = tmp_path / "fits.jpg"
    Image.new("RGB", (3200, 100), (240, 240, 240)).save(small)
    assert P.SOURCE_SIZE_KEY not in P.load_image(small, P.WORK_MAX_SIDE)[0].info   # already the working size


@pytest.mark.parametrize("size, f", [((3200, 10), 1), ((6399, 10), 1), ((6400, 10), 2), ((12800, 9600), 4),
                                     ((8000, 6000), 2), ((30000, 20000), 8), ((5000, 100), 1)])
def test_reduction(size, f):
    assert P.jpeg_reduction(size, P.WORK_MAX_SIDE) == f
    assert P.jpeg_reduction(size, None) == 1
