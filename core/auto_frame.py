"""The automatic crop frame (remark 136, from core/processing.py): ink groups, table cells and long lines,
flourishes and crossed strokes kept with the signature (remarks 53, 57, 59, 67, 73)."""
from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING, Optional, Tuple

import numpy as np


try:
    import cv2
except ImportError:  # pragma: no cover - cv2 is a hard requirement of the app
    logging.getLogger(__name__).debug("module: ImportError caught", exc_info=True)   # remark 81
    cv2 = None

if TYPE_CHECKING:
    pass


def _components(mask: np.ndarray):
    return cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)


def auto_frame_for(mask: np.ndarray, work_dpi: float, lines: Optional[np.ndarray] = None,
                   find_lines: bool = True, cells: Optional[np.ndarray] = None) -> Tuple[int, int, int, int]:
    """Frame around the signature: the best cluster of ink after merging nearby strokes
    (strokes closer than ~4 mm belong together), plus
    * remark 67: long straight lines (table borders, ruling > 15 mm) do not join strokes into one cluster,
    * remark 59: a cluster of many small pieces (a handwritten name or date) loses to a signature,
    * remark 53: a long separate flourish next to it (an underline more than 4 mm away), and
    * remark 57: every stroke the frame crosses, whole (a separate stroke used to lose its tip)."""
    h, w = mask.shape
    if not mask.any():
        return 0, 0, w, h
    ppm = work_dpi / 25.4
    if lines is None and find_lines:
        lines = long_lines(mask, ppm)
    group_mask = mask & ~lines if lines is not None else mask
    if not group_mask.any():
        group_mask = mask
    merge = max(3, int(round(ppm * 4.0)))
    merged = cv2.dilate(group_mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (merge, merge)))
    n, labels, stats, _ = _components(merged)
    if n <= 1:
        return 0, 0, w, h
    if cells is not None:
        lab2, st2, n = merge_by_cells(labels, group_mask, cells, n)
        if st2 is not None:
            labels, stats = lab2, st2
    ink_per = np.bincount(labels[group_mask], minlength=n)
    ink_per[0] = 0
    best = _best_group(group_mask, labels, ink_per, n)
    ys, xs = np.nonzero((labels == best) & group_mask)
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    # table borders (remark 67) are neither flourishes nor crossed strokes
    x0, y0, x1, y1 = _add_flourishes(group_mask, labels, stats, ink_per, best, (x0, y0, x1, y1), ppm)
    pad = max(4, int(round(ppm * 1.5)))
    px0, py0, px1, py1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
    cx0, cy0, cx1, cy1 = _add_crossed_strokes(group_mask, (px0, py0, px1, py1))
    # a side that grew to take a crossed stroke whole gets the usual padding again
    x0 = px0 if cx0 == px0 else max(0, cx0 - pad)
    y0 = py0 if cy0 == py0 else max(0, cy0 - pad)
    x1 = px1 if cx1 == px1 else min(w, cx1 + pad)
    y1 = py1 if cy1 == py1 else min(h, cy1 + pad)
    return x0, y0, x1 - x0, y1 - y0


CELL_MAJORITY = 0.6        # remark 73: a group belongs to a table cell holding ≥ 60 % of its ink


def table_cells(grid: Optional[np.ndarray], ppm: float) -> Optional[np.ndarray]:
    """Remark 73: closed cells of a table grid (label map, 0 = no cell).  Cells touching the photo
    edge or bigger than a quarter of it are not cells."""
    if grid is None or not grid.any():
        return None
    h, w = grid.shape
    wall = cv2.dilate(grid.astype(np.uint8), np.ones((5, 5), np.uint8))
    n, lab, st, _ = _components(wall == 0)
    keep = np.zeros(n, dtype=bool)
    for i in range(1, n):
        x, y, cw, ch, area = st[i]
        if x == 0 or y == 0 or x + cw >= w or y + ch >= h or area > 0.25 * w * h or area < 25 * ppm * ppm:
            continue
        keep[i] = True
    if not keep.any():
        return None
    return np.where(keep[lab], lab, 0).astype(np.int32)


def _same_column_only(per, gl, ink, inside, cells):
    """Remark 73, criterion 7 in a table: only groups in the column of the chosen signature count
    (a date or a name in another column is a field of the form, not a second signature)."""
    def cell_of(sel):
        c = cells[sel]; c = c[c > 0]
        return int(np.bincount(c).argmax()) if c.size and np.bincount(c).max() >= CELL_MAJORITY * int(sel.sum()) else 0
    me = cell_of(ink & inside)
    if not me:
        return per * 0
    xs = np.nonzero(cells == me)[1]; mx0, mx1 = xs.min(), xs.max()
    out = per.copy()
    for i in np.flatnonzero(per):
        c = cell_of(ink & (gl == i))
        if not c:
            out[i] = 0; continue
        cx = np.nonzero(cells == c)[1]; ov = min(mx1, cx.max()) - max(mx0, cx.min())
        if ov < 0.5 * min(mx1 - mx0, cx.max() - cx.min()):
            out[i] = 0
    return out


def merge_by_cells(labels, group_mask, cells, n):
    """Groups whose ink lies mostly in the same table cell are one group (a signature in its cell)."""
    parent = np.arange(n)
    owner = {}
    gl = labels[group_mask].astype(np.int64); cl = cells[group_mask].astype(np.int64)
    tot = np.bincount(gl, minlength=n)
    sel = cl > 0
    if sel.any():
        key = gl[sel] * (int(cl.max()) + 1) + cl[sel]
        uk, cnt = np.unique(key, return_counts=True)
        g_, c_ = uk // (int(cl.max()) + 1), uk % (int(cl.max()) + 1)
        best = {}
        for g, c, k in zip(g_.tolist(), c_.tolist(), cnt.tolist(), strict=True):     # first max wins, like argmax
            if g not in best or k > best[g][1]:
                best[g] = (c, k)
        for i in range(1, n):
            if i not in best or tot[i] == 0:
                continue
            j, k = best[i]
            if k >= CELL_MAJORITY * tot[i]:
                if j in owner:
                    parent[i] = owner[j]
                else:
                    owner[j] = i
    if not owner:
        return labels, None, n
    lab2 = parent[labels]
    st = np.zeros((n, 5), np.int32)
    ys, xs = np.nonzero(lab2)
    if ys.size:
        l = lab2[ys, xs]; o = np.argsort(l, kind="stable"); l, ys, xs = l[o], ys[o], xs[o]
        u, start, cnt = np.unique(l, return_index=True, return_counts=True)
        x0 = np.minimum.reduceat(xs, start); x1 = np.maximum.reduceat(xs, start)
        y0 = np.minimum.reduceat(ys, start); y1 = np.maximum.reduceat(ys, start)
        st[u] = np.stack([x0, y0, x1 - x0 + 1, y1 - y0 + 1, cnt], 1)
    return lab2, st, n


LINE_MIN_MM = 15.0          # remark 67: straight lines longer than this are table borders / ruling
LINE_ANGLES = (-3.0, -1.5, 0.0, 1.5, 3.0)   # degrees around horizontal and vertical (a photo is never level)
TEXT_TOP3 = 0.8             # remark 59: a signature keeps ≥ 80 % of its ink in its 3 biggest pieces …
TEXT_MIN_FACTOR = 0.25      # … a cluster of many letters is scored down to (share / 0.8)², at least 0.25²


def long_lines(mask: np.ndarray, ppm: float) -> Optional[np.ndarray]:
    """Remark 67: pixels of table borders — straight lines longer than 15 mm (opening with thin line kernels
    at a few angles near horizontal / vertical) that meet a line of the other direction (a table is a grid;
    a long straight pen stroke or an underline alone is not removed).  Slightly grown so the line goes whole.
    None when there are none."""
    L = int(round(LINE_MIN_MM * ppm))
    if L < 15 or min(mask.shape) < 3:
        return None
    m8 = mask.astype(np.uint8)
    found = []
    for vertical in (False, True):
        acc = np.zeros(mask.shape, dtype=np.uint8)
        for ang in LINE_ANGLES:
            r = math.radians(ang)
            dx, dy = math.cos(r) * (L - 1) / 2.0, math.sin(r) * (L - 1) / 2.0
            if vertical:
                dx, dy = dy, dx
            kw, kh = int(abs(dx)) * 2 + 1, int(abs(dy)) * 2 + 1
            k = np.zeros((kh, kw), dtype=np.uint8)
            cx, cy = kw // 2, kh // 2
            cv2.line(k, (int(round(cx - dx)), int(round(cy - dy))), (int(round(cx + dx)), int(round(cy + dy))), 1, 1)
            acc |= cv2.morphologyEx(m8, cv2.MORPH_OPEN, k)
        found.append(acc)
    hor, ver = found
    if not hor.any() or not ver.any():
        return None
    touch = max(3, int(round(ppm * 1.0)))
    kern = np.ones((touch, touch), np.uint8)
    keep = np.zeros(mask.shape, dtype=bool)
    for a_, b_ in ((hor, ver), (ver, hor)):
        n, lab, _st, _ = _components(a_)
        hit = np.unique(lab[(cv2.dilate(b_, kern) > 0) & (a_ > 0)])
        hit = hit[hit != 0]
        if hit.size:
            keep |= np.isin(lab, hit)
    if not keep.any():
        return None
    grown = cv2.dilate(keep.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return grown & mask


def _best_group(group_mask, labels, ink_per, n_groups):
    """Remark 59: the biggest cluster, but a cluster of many small pieces (handwritten text: a name, a date)
    counts less — its ink × (share of the 3 biggest pieces / 0.8)²."""
    cand = [i for i in range(1, n_groups) if ink_per[i] > 0]
    if not cand:
        return int(np.argmax(ink_per))
    top = max(ink_per[i] for i in cand)
    cand = [i for i in cand if ink_per[i] >= 0.25 * top]
    if len(cand) == 1:
        return cand[0]
    pn, pl, _ps, _ = _components(group_mask)
    best, best_score = cand[0], -1.0
    for i in cand:
        pieces = np.bincount(pl[(labels == i) & group_mask], minlength=1)[1:]
        tot = float(pieces.sum())
        share = float(np.sort(pieces)[::-1][:3].sum()) / tot if tot else 1.0
        f = max(TEXT_MIN_FACTOR, min(1.0, share / TEXT_TOP3)) ** 2
        score = float(ink_per[i]) * f
        if score > best_score:
            best, best_score = i, score
    return best


def _add_flourishes(mask, labels, stats, ink_per, best, box, ppm):
    """Remark 53: a long thin stroke group (long side ≥ 4 × short side) that runs along the signature —
    overlapping it by ≥ 25 % of its own length, no farther than the signature height (at least 12 mm),
    not longer than 2 × the signature nor 90 % of the page (ruling runs across the sheet), not a speck (≥ 2 % of its ink) and one
    stroke (at most 3 pieces, the biggest ≥ 80 % of the ink — a printed text line is many letters)."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    main_ink = float(ink_per[best])
    for i in range(1, len(ink_per)):
        if i == best or ink_per[i] < 0.02 * main_ink:
            continue
        gx, gy, gw, gh = (int(v) for v in stats[i, :4])
        horiz = gw >= gh
        long_side, short_side = (gw, gh) if horiz else (gh, gw)
        if long_side < 4 * max(1, short_side):
            continue
        if horiz:
            overlap = min(x1, gx + gw) - max(x0, gx)
            gap = max(0, gy - y1, y0 - (gy + gh))
            ref_len, ref_thick = bw, bh
        else:
            overlap = min(y1, gy + gh) - max(y0, gy)
            gap = max(0, gx - x1, x0 - (gx + gw))
            ref_len, ref_thick = bh, bw
        page_len = mask.shape[1] if horiz else mask.shape[0]
        if overlap < 0.25 * long_side or gap > max(ref_thick, 12 * ppm) or long_side > 2.0 * ref_len \
                or long_side > 0.9 * page_len:
            continue
        grp = (labels == i) & mask
        # a pen flourish is one stroke (a printed line of text is many letters)
        cn, _cl, cst, _ = _components(grp[gy:gy + gh, gx:gx + gw])
        if cn - 1 > 3 or cst[1:, cv2.CC_STAT_AREA].max() < 0.8 * ink_per[i]:
            continue
        ys, xs = np.nonzero(grp)
        x0, y0 = min(x0, int(xs.min())), min(y0, int(ys.min()))
        x1, y1 = max(x1, int(xs.max()) + 1), max(y1, int(ys.max()) + 1)
    return x0, y0, x1, y1


def _add_crossed_strokes(mask, box, rounds: int = 3):
    """Remark 57: strokes (connected components) cut by the frame are taken whole, as long as that does
    not grow a side by more than a quarter of the frame (a ruling line or the sheet edge stays cut)."""
    x0, y0, x1, y1 = box
    n, labels, stats, _ = _components(mask)
    for _ in range(rounds):
        fw, fh = x1 - x0, y1 - y0
        inside = np.unique(labels[y0:y1, x0:x1])
        nx0, ny0, nx1, ny1 = x0, y0, x1, y1
        for i in inside:
            if i == 0:
                continue
            cx, cy, cw, ch = (int(v) for v in stats[i, :4])
            if cx >= x0 and cy >= y0 and cx + cw <= x1 and cy + ch <= y1:
                continue
            ux0, uy0, ux1, uy1 = min(nx0, cx), min(ny0, cy), max(nx1, cx + cw), max(ny1, cy + ch)
            if (x0 - ux0) > 0.25 * fw or (ux1 - x1) > 0.25 * fw or (y0 - uy0) > 0.25 * fh or (uy1 - y1) > 0.25 * fh:
                continue
            nx0, ny0, nx1, ny1 = ux0, uy0, ux1, uy1
        if (nx0, ny0, nx1, ny1) == (x0, y0, x1, y1):
            break
        x0, y0, x1, y1 = nx0, ny0, nx1, ny1
    return x0, y0, x1, y1


def clamp_frame(frame: Tuple[int, int, int, int], w: int, h: int) -> Tuple[int, int, int, int]:
    x, y, fw, fh = (int(round(v)) for v in frame)
    x = max(0, min(x, w - 1))
    y = max(0, min(y, h - 1))
    fw = max(1, min(fw, w - x))
    fh = max(1, min(fh, h - y))
    return x, y, fw, fh
