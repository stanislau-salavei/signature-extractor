"""Remark 184: an unloaded batch photo keeps its export source packed; reading it back gives identical arrays and
identical files.  Synthetic images only."""
from __future__ import annotations

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from core import export as ex  # noqa: E402
from core import processing as P  # noqa: E402
from core.batch import Job  # noqa: E402


def _source(seed=0, alpha=True):
    rng = np.random.default_rng(seed)
    m8 = np.zeros((157, 403), np.uint8)
    for _ in range(6):
        cv2.polylines(m8, [rng.integers(0, [403, 157], size=(5, 2)).astype(np.int32)], False, 255, 5, cv2.LINE_AA)
    a = cv2.GaussianBlur(m8, (0, 0), 1.2) if alpha else None
    return ex.ExportSource(m8 > 127, 300.0, True, (20, 40, 160), "sig.png", a)


@pytest.mark.parametrize("seed,alpha", [(0, True), (1, True), (2, False)])
def test_r184_pack_roundtrip_is_exact(seed, alpha):
    src = _source(seed, alpha)
    packed = ex.pack_source(src)
    back = packed.unpack()
    assert back.mask.dtype == bool and np.array_equal(back.mask, src.mask)
    if alpha:
        assert back.alpha.dtype == np.uint8 and np.array_equal(back.alpha, src.alpha)
        assert 0 < (src.alpha % 255 != 0).sum()        # the case has soft edges
    else:
        assert back.alpha is None
    assert (back.dpi, back.has_dpi, back.ink_rgb, back.name) == (src.dpi, src.has_dpi, src.ink_rgb, src.name)
    full = src.mask.nbytes + (src.alpha.nbytes if alpha else 0)
    assert packed.nbytes < full / 4


def test_r184_unloaded_job_keeps_the_source_packed_and_exports_the_same():
    src = _source(3)
    job = Job(name="sig.png")
    job.photo = object()                                 # «loaded»
    job.source = src
    assert job.source is src
    job.unload()
    assert isinstance(job._source, ex.PackedSource)
    a, b = job.source, job.source                        # unloaded: unpacked on each read, not kept
    assert a is not b and isinstance(job._source, ex.PackedSource)
    size = ex.size_choice_for_key(ex.SIZE_15X5, [])
    for fmt in ("PNG", "SVG"):                           # (a DXF carries its creation time)
        before = ex.build_outputs(ex.ExportJob(src, size, 0.1, (20, 40, 160), 300, (fmt,)))
        after = ex.build_outputs(ex.ExportJob(a, size, 0.1, (20, 40, 160), 300, (fmt,)))
        assert before == after
    geom = ex.compute_geometry(*src.size_px, src.dpi, size, 0.1)
    assert repr(ex.trace_centerline(src, geom).paths) == repr(ex.trace_centerline(a, geom).paths)   # DXF lines
    job.photo = object()                                 # loaded again: the unpacked source is kept
    c = job.source
    assert c is job.source and isinstance(job._source, ex.ExportSource)


def test_r184_processed_photo_source_roundtrip():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (700, 450), (236, 232, 222))
    ImageDraw.Draw(im).line([(90 + 50 * k, 220 + (50 if k % 2 else -50)) for k in range(10)], fill=(30, 50, 150), width=7)
    photo = P.prepare_photo(im, 300.0, "s.png")
    src = ex.source_from_result(P.process(photo, P.ProcessParams()))
    back = ex.pack_source(src).unpack()
    assert np.array_equal(back.mask, src.mask) and np.array_equal(back.alpha, src.alpha)
