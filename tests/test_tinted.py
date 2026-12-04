"""core/tinted.py: tinted paper (remarks 73, 102)."""

import cv2
import numpy as np
import pytest
from PIL import Image
from PIL import ImageDraw

from core import processing as P
from core import tinted as T
from tests.i18n_prompt_diff import R48


PAPER = (246, 245, 241)


BLUE = (30, 45, 140)


ZIP4 = R48 / "zip4"


PPM = 300 / 25.4


def _sig(d, ox=0, oy=0, color=BLUE, width=8):
    pts = [(400 + ox + 55 * k, 300 + oy + (55 if k % 2 else -55)) for k in range(9)]
    d.line(pts, fill=color, width=width, joint="curve")


# ------------------------------------------------------------------ 73
def test_r73_paper_tint_white_none_yellow_found():
    white = cv2.cvtColor(np.full((200, 200, 3), PAPER, np.uint8), cv2.COLOR_RGB2LAB)
    yellow = cv2.cvtColor(np.full((200, 200, 3), (236, 220, 140), np.uint8), cv2.COLOR_RGB2LAB)
    core = np.zeros((200, 200), bool)
    assert T.paper_tint(white, core) is None
    t = T.paper_tint(yellow, core)
    assert t is not None and t[2] >= T.PAPER_TINT_C and t[1] > 0.8      # tint direction ≈ +b (yellow)


def test_r73_tinted_path_not_used_on_white_paper():
    im = Image.new("RGB", (1200, 640), PAPER)
    _sig(ImageDraw.Draw(im))
    rgb = np.asarray(im)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    core = np.zeros(rgb.shape[:2], bool)
    core[180:420, 380:900] = True
    assert T.tinted_ink(rgb, lab, core, PPM) is None


def test_r73_group_percentile_matches_numpy():
    rng = np.random.default_rng(5)
    g = rng.integers(0, 7, 3000)
    x = rng.normal(size=3000)
    for q in (0, 10, 30, 50, 90, 100):
        got = T._gperc(g, x, q, 8)
        for k in range(7):
            assert got[k] == pytest.approx(np.percentile(x[g == k], q))
        assert np.isnan(got[7])


def _tick_case():
    H, W = 600, 1200
    line = np.zeros((H, W), bool)
    line[298:303, 50:1150] = True                       # removed table line
    st = np.zeros((H, W), np.uint8)
    cv2.line(st, (560, 150), (640, 450), 1, 8)
    mask = (st > 0) & ~line                             # stroke cut by the line removal
    tick = np.zeros((H, W), bool)
    tick[298:303, 575:600] = True
    tick[298:303, 615:640] = True                       # line leftovers beside the stroke
    mask |= tick
    alpha = mask.astype(np.float32)
    alpha_raw = (mask | line).astype(np.float32)
    return mask, alpha, alpha_raw, line, (st > 0)


def test_r73_ticks_go_gap_filled_stroke_kept():
    mask, alpha, alpha_raw, line, st = _tick_case()
    m2, _ = T.clean(mask.copy(), alpha.copy(), alpha_raw, line, PPM)
    assert m2[298:303, 575:590].sum() == 0 and m2[298:303, 625:640].sum() == 0     # ticks
    assert m2[298:303, 592:612].sum() > 0                                           # crossing bridged
    assert cv2.connectedComponents(m2.astype(np.uint8))[0] - 1 == 1
    kept = mask & ~line
    assert (kept & ~m2).sum() <= 0.005 * kept.sum()                                 # the stroke stays (a dust pixel may go)


def test_r73_line_crop_equals_whole_photo():
    """The line part runs on a crop around the lines; a crop shorter than the morphology kernel must give the
    same result as the whole photo (the crop edge is not ink)."""
    mask, alpha, alpha_raw, line, _ = _tick_case()
    full, _ = T._on_lines(mask.copy(), alpha.copy(), alpha_raw, line, PPM, None)
    ys, xs = np.nonzero(line)
    mg = int(round(3 * PPM)) + 2
    c = (slice(ys.min() - mg, ys.max() + mg + 1), slice(xs.min() - mg, xs.max() + mg + 1))
    part, _ = T._on_lines(mask[c].copy(), alpha[c].copy(), alpha_raw[c], line[c], PPM, None)
    out = mask.copy()
    out[c] = part
    assert np.array_equal(out, full)


YELLOW = {   # local photos with personal data (not in the repository); values = the approved prototype
    "IMG_20261118_194507.jpg": (5, (634, 1238, 1109, 669), (67, 71, 103)),
    "IMG_20261118_194526.jpg": (9, (664, 1232, 980, 511), (120, 124, 153)),
    "IMG_20261118_194536.jpg": (8, (648, 1096, 1039, 612), (90, 91, 121)),
}


@pytest.mark.parametrize("name", sorted(YELLOW))
def test_r73_yellow_forms_match_the_prototype(name):
    f = ZIP4 / name
    if not f.exists():
        pytest.skip("local photo not available")
    img, dpi = P.load_image(f)
    ph = P.prepare_photo(img, dpi, name)
    r = P.process(ph, P.ProcessParams())
    n, frame, rgb = YELLOW[name]
    assert r.stroke_count == n and tuple(r.frame) == frame and tuple(r.ink_rgb) == rgb
    assert r.ink_state == "found" and not r.doubts


# ================================================================== 102: paper tint, C9: lazy imports
def test_r102_paper_tint_samples_first():
    import cv2
    from core import tinted as T
    rgb = np.full((300, 400, 3), (245, 232, 160), np.uint8)
    rgb[100:140, 50:350] = (30, 40, 120)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    core = np.zeros((300, 400), bool)
    core[100:140, 50:350] = True
    ua, ub, c = T.paper_tint(lab, core)
    px = lab.reshape(-1, 3)[~core.ravel()][::7].astype(np.float32)      # the 1.0 formula
    a, b = float(np.median(px[:, 1])) - 128.0, float(np.median(px[:, 2])) - 128.0
    assert abs(c - float(np.hypot(a, b))) < 0.5 and c >= T.PAPER_TINT_C
