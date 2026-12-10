"""Centreline («скелет») of a stroke bitmap for the DXF export (remark 9, 2026-11-17).

The DXF holds one open polyline along the middle of every stroke instead of a filled outline:
Zhang–Suen thinning → pixel graph (end points / junction clusters) → short spurs pruned →
chains joined through junctions left with two branches → smoothed and simplified polylines.
Pure numpy (+ cv2 for the distance transform and Douglas–Peucker); no UI imports.
"""
from __future__ import annotations

import bisect
import heapq
import logging
import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from core.worker import raise_if_cancelled as _check   # remark 181

log = logging.getLogger(__name__)

try:
    import cv2
except ImportError:  # pragma: no cover
    logging.getLogger(__name__).debug("module: ImportError caught", exc_info=True)   # remark 81
    cv2 = None

Pixel = Tuple[int, int]          # (row, col)
Path = Tuple[List[Tuple[float, float]], bool]   # (points (x, y) in pixels, closed)

# 8 neighbours in circular order N, NE, E, SE, S, SW, W, NW (dy, dx)
_RING = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))
_FOUR = {(-1, 0), (0, 1), (1, 0), (0, -1)}


# --------------------------------------------------------------------------- thinning
def zhang_suen(bm: np.ndarray) -> np.ndarray:
    """Classic Zhang–Suen thinning, vectorised; returns a one-pixel 8-connected skeleton."""
    img = np.pad(bm.astype(np.uint8), 1)
    while True:
        _check()   # remark 181: cancel point
        changed = False
        for step in (0, 1):
            p2, p3, p4 = img[:-2, 1:-1], img[:-2, 2:], img[1:-1, 2:]
            p5, p6, p7 = img[2:, 2:], img[2:, 1:-1], img[2:, :-2]
            p8, p9 = img[1:-1, :-2], img[:-2, :-2]
            ring = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
            b = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            a = sum(((ring[i] == 0) & (ring[i + 1] == 1)).astype(np.uint8) for i in range(8))
            if step == 0:
                c1 = (p2 * p4 * p6) == 0
                c2 = (p4 * p6 * p8) == 0
            else:
                c1 = (p2 * p4 * p8) == 0
                c2 = (p2 * p6 * p8) == 0
            core = img[1:-1, 1:-1]
            rm = (core == 1) & (b >= 2) & (b <= 6) & (a == 1) & c1 & c2
            if rm.any():
                core[rm] = 0
                changed = True
        if not changed:
            break
    sk = img[1:-1, 1:-1].astype(bool)
    return _remove_staircase(sk)


def _remove_staircase(sk: np.ndarray) -> np.ndarray:
    """Drop redundant corner pixels of 4-connected staircases so lines are strictly 8-thin."""
    img = np.pad(sk.astype(np.uint8), 1)
    for pat in (((-1, 0), (0, 1)), ((0, 1), (1, 0)), ((1, 0), (0, -1)), ((0, -1), (-1, 0))):
        (ay, ax), (by, bx) = pat
        h, w = sk.shape
        core = img[1:-1, 1:-1]
        na = img[1 + ay:1 + ay + h, 1 + ax:1 + ax + w]
        nb = img[1 + by:1 + by + h, 1 + bx:1 + bx + w]
        # opposite diagonal must be empty, otherwise the pixel is part of a junction
        oy, ox = -(ay + by), -(ax + bx)
        no = img[1 + oy:1 + oy + h, 1 + ox:1 + ox + w]
        cnt = sum(img[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy, dx in _RING)
        rm = (core == 1) & (na == 1) & (nb == 1) & (no == 0) & (cnt == 2)
        core[rm] = 0
    return img[1:-1, 1:-1].astype(bool)


# --------------------------------------------------------------------------- graph
def _neighbours(sk: np.ndarray, p: Pixel) -> List[Pixel]:
    y, x = p
    h, w = sk.shape
    out = []
    for dy, dx in _RING:
        yy, xx = y + dy, x + dx
        if 0 <= yy < h and 0 <= xx < w and sk[yy, xx]:
            out.append((yy, xx))
    return out


def _crossings(sk: np.ndarray, p: Pixel) -> int:
    y, x = p
    h, w = sk.shape
    vals = []
    for dy, dx in _RING:
        yy, xx = y + dy, x + dx
        vals.append(bool(0 <= yy < h and 0 <= xx < w and sk[yy, xx]))
    return sum(1 for i in range(8) if not vals[i] and vals[(i + 1) % 8])


def skeleton_graph(sk: np.ndarray):
    """Return (nodes, edges).  nodes: id → (kind, [pixels]); edges: [start_id, end_id, [pixels]].

    End points have one crossing, junctions three or more (adjacent junction pixels form one node).
    Closed loops without nodes get ``None`` for both ends.
    """
    pix = [tuple(map(int, p)) for p in np.argwhere(sk)]
    kind: Dict[Pixel, str] = {}
    for p in pix:
        n = len(_neighbours(sk, p))
        c = _crossings(sk, p)
        if n == 0:
            kind[p] = "dot"
        elif c == 1 or n == 1:
            kind[p] = "end"
        elif c >= 3:
            kind[p] = "junc"
    node_of: Dict[Pixel, int] = {}
    nodes: Dict[int, Tuple[str, List[Pixel]]] = {}
    nid = 0
    for p, k in kind.items():
        if p in node_of:
            continue
        if k == "junc":
            stack, cluster = [p], []
            node_of[p] = nid
            while stack:
                q = stack.pop()
                cluster.append(q)
                for r in _neighbours(sk, q):
                    if kind.get(r) == "junc" and r not in node_of:
                        node_of[r] = nid
                        stack.append(r)
            nodes[nid] = ("junc", cluster)
        else:
            node_of[p] = nid
            nodes[nid] = (k, [p])
        nid += 1

    visited = set()
    seen_pairs = set()
    edges: List[list] = []

    def walk(start_node: Optional[int], first: Pixel, prev: Pixel) -> Tuple[Optional[int], List[Pixel]]:
        path = [first]
        visited.add(first)
        cur, before = first, prev
        while True:
            _check()   # remark 181: cancel point
            nb = [q for q in _neighbours(sk, cur) if q != before and q not in path[-3:]]
            hit = [q for q in nb if q in node_of and not (node_of[q] == start_node and len(path) < 2)]
            if hit:
                hit.sort(key=lambda q: (q[0] - cur[0], q[1] - cur[1]) not in _FOUR)
                path.append(hit[0])
                return node_of[hit[0]], path
            free = [q for q in nb if q not in node_of and q not in visited]
            if not free:
                return None, path
            free.sort(key=lambda q: (q[0] - cur[0], q[1] - cur[1]) not in _FOUR)
            before, cur = cur, free[0]
            path.append(cur)
            visited.add(cur)

    for n, (_k, cluster) in nodes.items():
        for p in cluster:
            for q in _neighbours(sk, p):
                if q in node_of:
                    m = node_of[q]
                    if m != n:
                        key = (min(n, m), max(n, m), min(p, q), max(p, q))
                        if key not in seen_pairs and (max(n, m), min(n, m)) not in seen_pairs:
                            seen_pairs.add(key)
                            seen_pairs.add((max(n, m), min(n, m)))
                            edges.append([n, m, [p, q]])
                    continue
                if q in visited:
                    continue
                end, path = walk(n, q, p)
                edges.append([n, end, [p] + path])
    # closed loops (no nodes on them)
    for p in pix:
        if p in node_of or p in visited:
            continue
        nb = _neighbours(sk, p)
        end, path = walk(None, p, nb[0] if nb else p)
        closed = len(path) > 2 and max(abs(path[-1][0] - p[0]), abs(path[-1][1] - p[1])) <= 1
        edges.append([None, None, path + ([p] if closed else [])])
    return nodes, edges


# --------------------------------------------------------------------------- working paths
# An edge / working path is a mutable list ``[start_node, end_node, points]``; ``e`` names one of
# its ends (0 = start, 1 = end).  A ``None`` node is a loose end (or both ends of a closed loop).

def _from_end(pth, e):
    """Points of ``pth`` running away from its end ``e``."""
    return pth[2] if e == 0 else pth[2][::-1]


def _to_end(pth, e):
    """Points of ``pth`` running towards its end ``e``."""
    return pth[2] if e == 1 else pth[2][::-1]


def _far_node(pth, e):
    """Node at the other end of ``pth``, seen from its end ``e``."""
    return pth[1] if e == 0 else pth[0]


def _centre(cluster) -> Tuple[float, float]:
    """Mean (row, col) of a node's pixel cluster."""
    return (sum(p[0] for p in cluster) / len(cluster), sum(p[1] for p in cluster) / len(cluster))


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1]


def _incidence(paths) -> Dict[int, List[Tuple[int, int]]]:
    """node → [(path index, end)] for every end of a live path that lies on a node (path order)."""
    inc: Dict[int, List[Tuple[int, int]]] = {}
    for i, pth in enumerate(paths):
        if pth is None:
            continue
        if pth[0] is not None:
            inc.setdefault(pth[0], []).append((i, 0))
        if pth[1] is not None:
            inc.setdefault(pth[1], []).append((i, 1))
    return inc



class _Incidence:
    """Remark 171: :func:`_incidence` kept up to date in place.  Every node's list stays sorted by
    (path index, end) — the order ``_incidence`` builds — and a node's first entry is the position at which
    ``_incidence``'s dict would list it, so «the first node in dict order» is «the node with the smallest
    first entry».  ``on_change(node)`` is called for every node whose list changed."""

    def __init__(self, paths, on_change=None):
        self.map: Dict[int, List[Tuple[int, int]]] = _incidence(paths)
        self.on_change = on_change

    def get(self, n) -> List[Tuple[int, int]]:
        return self.map.get(n, [])

    def remove_path(self, i: int, pth) -> None:
        for e in (0, 1):
            n = pth[e]
            if n is None:
                continue
            lst = self.map[n]
            lst.remove((i, e))
            if not lst:
                del self.map[n]
            if self.on_change is not None:
                self.on_change(n)

    def add_path(self, i: int, pth) -> None:
        for e in (0, 1):
            n = pth[e]
            if n is None:
                continue
            bisect.insort(self.map.setdefault(n, []), (i, e))
            if self.on_change is not None:
                self.on_change(n)


# --------------------------------------------------------------------------- stitching
def stitch_edges(edges, nodes=None, attach_px: float = 0.0):
    """Two walks can meet in the middle of one stroke and both stop there with a ``None`` end:
    join such halves back into one edge (their loose end pixels touch).  A loose end left over
    that lies within ``attach_px`` of a junction is attached to it (the walk stopped on a pixel
    of a neighbouring edge, just next to the junction)."""
    edges = [list(e) for e in edges]
    while True:
        _check()   # remark 181: cancel point
        pair = _touching_loose_ends(edges)
        if pair is None:
            break
        edges = _join_halves(edges, *pair)
    if nodes and attach_px > 0:
        _attach_to_junctions(edges, nodes, attach_px)
    return edges


def _touching_loose_ends(edges):
    """The first two loose ends of different edges whose pixels touch: ((i, end), (j, end)) or None.
    Edges with no node at all (closed loops) are skipped."""
    loose = []
    for i, (a, b, px) in enumerate(edges):
        if a is None and b is None:
            continue
        if a is None:
            loose.append((i, 0, px[0]))
        if b is None:
            loose.append((i, 1, px[-1]))
    for u in range(len(loose)):
        i, ei, p = loose[u]
        for v in range(u + 1, len(loose)):
            j, ej, q = loose[v]
            if i != j and max(abs(p[0] - q[0]), abs(p[1] - q[1])) <= 1:
                return (i, ei), (j, ej)
    return None


def _join_halves(edges, end_i, end_j):
    """Edges i and j joined at their touching loose ends; the merged edge goes to the end of the list."""
    (i, ei), (j, ej) = end_i, end_j
    pi = _to_end(edges[i], ei)            # ... → loose end
    pj = _from_end(edges[j], ej)          # loose end → ...
    if pi[-1] == pj[0]:
        pj = pj[1:]
    merged = [_far_node(edges[i], ei), _far_node(edges[j], ej), pi + pj]
    return [e for k, e in enumerate(edges) if k not in (i, j)] + [merged]


def _attach_to_junctions(edges, nodes, attach_px: float):
    """An edge with one loose end within ``attach_px`` of a junction (other than the node at its
    other end) gets that end attached to the nearest pixel of the nearest such junction (in place)."""
    juncs = [(n, cl) for n, (k, cl) in nodes.items() if k == "junc"]
    for e in edges:
        if (e[0] is None) == (e[1] is None):
            continue
        ei = 0 if e[0] is None else 1
        p = e[2][0] if ei == 0 else e[2][-1]
        best = None
        for n, cl in juncs:
            if n == e[1 - ei]:
                continue
            q = min(cl, key=lambda c: (c[0] - p[0]) ** 2 + (c[1] - p[1]) ** 2)
            d = math.hypot(q[0] - p[0], q[1] - p[1])
            if d <= attach_px and (best is None or d < best[0]):
                best = (d, n, q)
        if best is not None:
            _, n, q = best
            e[ei] = n
            e[2] = [q] + e[2] if ei == 0 else e[2] + [q]


def _degrees(edges) -> Dict[int, int]:
    deg: Dict[int, int] = {}
    for a, b, _ in edges:
        for n in (a, b):
            if n is not None:
                deg[n] = deg.get(n, 0) + 1
    return deg


def _length(path: Sequence[Pixel]) -> float:
    return sum(math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1]) for i in range(len(path) - 1))


def prune_spurs(nodes, edges, spur_px: float, rounds: int = 3):
    """Remove short branches that end in an end point and hang off a junction."""
    for _ in range(rounds):
        _check()   # remark 181: cancel point
        deg = _degrees(edges)
        keep, removed = [], False
        for e in edges:
            a, b, path = e
            ends = [n for n in (a, b) if n is not None]
            leaf = [n for n in ends if nodes[n][0] == "end" and deg.get(n, 0) == 1]
            hub = [n for n in ends if deg.get(n, 0) >= 3]
            dangling = (a is None) != (b is None)          # walk stopped on a visited pixel
            tiny_loop = a is not None and a == b             # ring inside a junction cluster
            if (leaf or dangling or tiny_loop) and (hub or tiny_loop) and _length(path) < spur_px:
                removed = True
                continue
            keep.append(e)
        edges = keep
        if not removed:
            break
    return edges


def _unit(dy, dx):
    n = math.hypot(dy, dx) or 1.0
    return dy / n, dx / n


def _outward(pts, reach: float):
    """Unit direction (dy, dx) from pts[0] to the first point at least ``reach`` away (or the last)."""
    y0, x0 = pts[0]
    y, x = pts[-1]
    for yy, xx in pts[1:]:
        if math.hypot(yy - y0, xx - x0) >= reach:
            y, x = yy, xx
            break
    return _unit(y - y0, x - x0)


def _trim_start(pts, d: float):
    """Drop points from the start of ``pts`` until ``d`` px of length are gone (keeps ≥ 2 points)."""
    acc = 0.0
    k = 0
    while k < len(pts) - 2:
        step = math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
        if acc + step > d:
            break
        acc += step
        k += 1
    return pts[k:]


def hermite_join(p_in, p_out, trim: float, reach: float, trim_out: float = None):
    """Join ``p_in`` (ends at a junction) and ``p_out`` (starts at a junction, maybe another one).

    Inside the merged ink blob the skeleton follows the middle of the blob, not the strokes, so
    the last ``trim`` px of both branches are dropped and replaced with a cubic Hermite curve that
    keeps the branch tangents — the stroke goes smoothly through the junction (remark 11)."""
    trim_out = trim if trim_out is None else trim_out
    li, lo = _length(p_in), _length(p_out)
    a = _trim_start(p_in[::-1], min(trim, li / 3.0))[::-1]
    b = _trim_start(p_out, min(trim_out, lo / 3.0))
    t0 = _outward(a[::-1], reach)
    t0 = (-t0[0], -t0[1])                     # arriving direction
    t1 = _outward(b, reach)
    if not _tangents_agree(a[-1], t0, b[0], t1):
        return p_in + p_out[1:]                # odd geometry: keep the skeleton as it is
    curve = _hermite(a[-1], t0, b[0], t1)
    return a + curve + b


def _tangents_agree(p0, t0, p1, t1, min_dot: float = 0.35) -> bool:
    """Both tangents point roughly along the chord p0 → p1 (else a Hermite curve would loop)."""
    c = _unit(p1[0] - p0[0], p1[1] - p0[1])
    return t0[0] * c[0] + t0[1] * c[1] >= min_dot and t1[0] * c[0] + t1[1] * c[1] >= min_dot


class _PointGrid:
    """Remark 171: the points of every live path in square cells of ``cell`` px, so the nearest stroke
    point within ``cell`` px of a junction is found without scanning every path.  Entries are
    (path index, point index); :meth:`replace` re-indexes a path whose points changed."""

    def __init__(self, paths, cell: float):
        self.cell = float(cell)
        self.cells: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
        self.keys: Dict[int, set] = {}
        for qi, pth in enumerate(paths):
            if pth is not None:
                self._add(qi, pth[2])

    def _key(self, y: float, x: float) -> Tuple[int, int]:
        return math.floor(y / self.cell), math.floor(x / self.cell)

    def _add(self, qi: int, pts) -> None:
        ks = self.keys.setdefault(qi, set())
        for k, (y, x) in enumerate(pts):
            key = self._key(y, x)
            self.cells.setdefault(key, []).append((qi, k))
            ks.add(key)

    def replace(self, qi: int, pts) -> None:
        for key in self.keys.pop(qi, ()):
            self.cells[key] = [t for t in self.cells[key] if t[0] != qi]
        self._add(qi, pts)

    def near(self, c) -> List[Tuple[int, int]]:
        """Entries of the cells around ``c`` — a superset of the points within ``cell`` px of it."""
        cy, cx = self._key(c[0], c[1])
        out = []
        for gy in range(cy - 2, cy + 3):
            for gx in range(cx - 2, cx + 3):
                out.extend(self.cells.get((gy, gx), ()))
        return out


def _reattach(paths, node, trim: float, reach: float, c, ends=None, grid: Optional[_PointGrid] = None):
    """Branches still ending at ``node`` (where another stroke now runs smoothly through the
    junction) lose their last ``trim`` px inside the blob and merge into the nearest stroke ``trim``
    px past the junction centre ``c``, on the side that keeps the branch direction — a teardrop
    loop flows into the stem instead of ending with a stub or a cross-bar.

    Remark 171: ``ends`` = the (path, end) pairs that may lie on ``node`` (path order) and ``grid`` = a
    :class:`_PointGrid` of the paths with cell ``2 × trim``; together they give exactly the result of
    scanning every path and every point (the same nearest point, ties to the lowest path / point index)."""
    limit = (2 * trim) ** 2
    if ends is None:
        ends = [(pi, e) for pi, pth in enumerate(paths) if pth is not None for e in (0, 1)]
    for pi, e in ends:
        pth = paths[pi]
        if pth is None or pth[e] != node:
            continue
        best_k = None
        if grid is None:
            for qi, other in enumerate(paths):
                if other is None or qi == pi or len(other[2]) < 3:
                    continue
                for k, (y, x) in enumerate(other[2]):
                    d2 = (y - c[0]) ** 2 + (x - c[1]) ** 2
                    if best_k is None or d2 < best_k[0]:
                        best_k = (d2, qi, k)
        else:
            for qi, k in grid.near(c):
                other = paths[qi]
                if other is None or qi == pi or len(other[2]) < 3:
                    continue
                y, x = other[2][k]
                d2 = (y - c[0]) ** 2 + (x - c[1]) ** 2
                if best_k is None or (d2, qi, k) < best_k:
                    best_k = (d2, qi, k)
        if best_k is None or best_k[0] > limit:
            continue
        stroke, k = paths[best_k[1]][2], best_k[2]
        pts = pth[2] if e == 0 else pth[2][::-1]
        pts = _trim_start(pts, min(trim, _length(pts) / 3.0))
        d = _outward(pts, reach)
        t_arr = (-d[0], -d[1])
        best = None
        for seg in (stroke[k:], stroke[:k + 1][::-1]):
            if len(seg) < 2:
                continue
            seg = _trim_start(seg, min(trim, _length(seg) / 2.0))
            t = _outward(seg, reach)
            score = t[0] * t_arr[0] + t[1] * t_arr[1]
            if best is None or score > best[0]:
                best = (score, seg[0], t)
        if best is None or best[0] < 0.7:
            continue                        # the branch leaves at a clear angle: keep its end
        _, q, tq = best
        if not _tangents_agree(pts[0], t_arr, q, tq):
            continue
        pts = [q] + _hermite(pts[0], t_arr, q, tq)[::-1] + pts
        pth[2] = pts if e == 0 else pts[::-1]
        pth[e] = None                       # now a free end lying on the stroke
        if grid is not None:
            grid.replace(pi, pth[2])


def _hermite(p0, t0, p1, t1):
    """Inner points of a cubic Hermite curve p0 → p1 with unit tangents t0, t1 (scaled by the chord)."""
    (y0, x0), (y1, x1) = p0, p1
    D = math.hypot(y1 - y0, x1 - x0)
    if D < 1e-6:
        return []
    n = max(3, int(D))
    out = []
    for k in range(1, n):
        s = k / n
        h00, h10 = 2 * s ** 3 - 3 * s ** 2 + 1, s ** 3 - 2 * s ** 2 + s
        h01, h11 = -2 * s ** 3 + 3 * s ** 2, s ** 3 - s ** 2
        out.append((h00 * y0 + h10 * t0[0] * D + h01 * y1 + h11 * t1[0] * D,
                    h00 * x0 + h10 * t0[1] * D + h01 * x1 + h11 * t1[1] * D))
    return out


def resolve_bridges(nodes, paths, width_px: float):
    """Remark 11: short junction-to-junction edges («bridges»).

    Where two strokes cross at a shallow angle or run together for a while, the skeleton has two
    3-way junctions joined by a bridge — and the old chain joining produced a short spurious
    segment there.  For each bridge (shorter than ``8 × stroke width``) whose two branches on
    one side come in along the bridge and whose two branches on the other side leave along it
    (each within 60°),
    the strokes are continued through the bridge: each incoming branch is joined with the
    outgoing branch that keeps its direction best (the shared part is used by both strokes).
    Very short bridges that do not fit this pattern are collapsed into one junction.

    ``nodes`` and ``paths`` are changed in place; one bridge is handled per pass, then the scan
    starts again, until no bridge changes anything.

    Remark 171: the result is exactly that of rescanning all paths from the first one after every
    change, but a path found unchangeable is looked at again only after something changed at one of
    its junctions (the branches there, their points or the junction centre), and the incidence lists
    and path lengths are kept up to date instead of being rebuilt on every pass.
    """
    centres = _Centres(nodes)
    inc = _Incidence(paths)
    lengths: Dict[int, float] = {}
    heap = list(range(len(paths)))           # paths still to look at, lowest index first
    queued = set(heap)
    rejected_at: Dict[int, set] = {}         # node → paths found unchangeable while it looked so
    while heap:
        _check()   # remark 181: cancel point
        bi = heapq.heappop(heap)
        queued.discard(bi)
        n_before = len(paths)
        dirty = _try_bridge(nodes, paths, centres, inc, lengths, bi, width_px)
        if dirty is None:                    # unchangeable as long as its junctions stay as they are
            br = paths[bi]
            if br is not None:
                for n in (br[0], br[1]):
                    if n is not None:
                        rejected_at.setdefault(n, set()).add(bi)
            continue
        again = list(range(n_before, len(paths)))
        for n in dirty:
            again.extend(rejected_at.pop(n, ()))
        for i in again:
            if i not in queued and paths[i] is not None:
                heapq.heappush(heap, i)
                queued.add(i)
    return [p for p in paths if p is not None]


class _Centres(dict):
    """Junction centres, computed on first use; a collapsed junction keeps the weighted centre
    of both clusters (set by ``_collapse``)."""

    def __init__(self, nodes):
        super().__init__()
        self.nodes = nodes

    def __missing__(self, n):
        c = self[n] = _centre(self.nodes[n][1])
        return c


def _try_bridge(nodes, paths, centres, inc: _Incidence, lengths: Dict[int, float], bi: int,
                width_px: float):
    """Handle path ``bi`` if it is a bridge that can be changed: returns the nodes whose branches
    changed (``None`` if nothing was done)."""
    bridge_max = 8.0 * width_px
    collapse_max = 1.5 * width_px
    trim = 1.2 * width_px
    reach = max(6.0, 2.0 * width_px)
    br = paths[bi]
    if br is None:
        return None
    a, b, bpts = br
    if a is None or b is None or a == b or nodes[a][0] != "junc" or nodes[b][0] != "junc":
        return None
    length = lengths.get(bi)
    if length is None:
        length = lengths[bi] = _length(bpts)
    if length > bridge_max:
        return None
    ea = [(i, e) for i, e in inc.get(a) if i != bi]      # other branches at each end
    eb = [(i, e) for i, e in inc.get(b) if i != bi]
    if len(ea) != 2 or len(eb) != 2 or len({i for i, _ in ea + eb}) != 4:   # loops: leave to join_chains
        if length <= collapse_max and len(ea) + len(eb) >= 2:
            return _collapse(nodes, paths, centres, bi, a, b, inc, lengths)
        return None
    ay, ax = centres[a]
    by, bx = centres[b]
    u = _unit(by - ay, bx - ax)                              # along the bridge, a → b
    da = [_outward(_from_end(paths[i], e), reach) for i, e in ea]
    db = [_outward(_from_end(paths[i], e), reach) for i, e in eb]
    if _is_rung(da, db, u):
        # each junction's own two branches form one stroke; the bridge is dropped
        return _replace_bridge(paths, bi, ea, eb, [(ea[0], ea[1]), (eb[0], eb[1])], trim, reach, inc)
    if not _runs_along(da, db, u):
        if length <= collapse_max:
            return _collapse(nodes, paths, centres, bi, a, b, inc, lengths)
        return None
    # continue each incoming branch with the outgoing branch that keeps its direction best
    pairs = [(0, 1), (1, 0)] if _crossed(da, db) else [(0, 0), (1, 1)]
    return _replace_bridge(paths, bi, ea, eb, [(ea[ia], eb[ib]) for ia, ib in pairs], trim, reach, inc)

def _crossed(da, db) -> bool:
    """True if branch 0 at junction a continues best into branch 1 at b (and 1 into 0)."""
    def straight(ia, ib):   # arriving direction of branch ia vs leaving direction of ib
        return -_dot(da[ia], db[ib])
    return not straight(0, 0) + straight(1, 1) >= straight(0, 1) + straight(1, 0)


def _runs_along(da, db, u) -> bool:
    """Crossing / merge at a shallow angle: both strokes arrive along the bridge (< 60°) and leave
    along it — an «H» cross-bar or a «Ж» does not match.  ``da`` / ``db``: directions from each
    junction into its branches, ``u``: bridge direction."""
    return all(-_dot(d, u) > 0.5 for d in da) and all(_dot(d, u) > 0.5 for d in db)


def _is_rung(da, db, u) -> bool:
    """«Rung»: two strokes merge at a shallow angle and the skeleton puts a short cross-bar between
    them — each junction's own two branches form a straight stroke (straighter than they follow
    the bridge)."""
    rung = -_dot(da[0], da[1]), -_dot(db[0], db[1])
    along = sum((-_dot(d, u)) for d in da) / 2 + sum(_dot(d, u) for d in db) / 2
    return min(rung) >= 0.5 and sum(rung) / 2 > along / 2


def _replace_bridge(paths, bi, ea, eb, pairs, trim: float, reach: float, inc: _Incidence) -> set:
    """Each pair ((i, ei), (j, ej)) of branch ends becomes one path: branch i runs into its node,
    a Hermite curve, branch j runs out.  The bridge and the four branches are removed.  Returns the
    nodes whose branches changed."""
    new = []
    for (i, ei), (j, ej) in pairs:
        pts = hermite_join(_to_end(paths[i], ei), _from_end(paths[j], ej), trim, reach)
        new.append([_far_node(paths[i], ei), _far_node(paths[j], ej), pts])
    dirty = set()
    for i in sorted({bi, ea[0][0], ea[1][0], eb[0][0], eb[1][0]}):
        dirty.update((paths[i][0], paths[i][1]))
        inc.remove_path(i, paths[i])
        paths[i] = None
    for pth in new:
        paths.append(pth)
        inc.add_path(len(paths) - 1, pth)
        dirty.update((pth[0], pth[1]))
    dirty.discard(None)
    return dirty


def _collapse(nodes, paths, centres, bi, a, b, inc: _Incidence, lengths: Dict[int, float]) -> set:
    """Merge junction b into a (the bridge between them is dropped).  Returns the nodes whose
    branches changed: a, b and the far ends of every branch moved to the merged centre."""
    ca, cb = centres[a], centres[b]
    na, nb = len(nodes[a][1]), len(nodes[b][1])
    nodes[a] = ("junc", nodes[a][1] + nodes[b][1])
    centres[a] = ((ca[0] * na + cb[0] * nb) / (na + nb), (ca[1] * na + cb[1] * nb) / (na + nb))
    inc.remove_path(bi, paths[bi])
    paths[bi] = None
    dirty = {a, b}
    for i in sorted({i for i, _ in inc.get(a)} | {i for i, _ in inc.get(b)}):
        pth = paths[i]
        inc.remove_path(i, pth)
        if pth[0] in (a, b):
            pth[0] = a
            pth[2][0] = centres[a]
        if pth[1] in (a, b):
            pth[1] = a
            pth[2][-1] = centres[a]
        inc.add_path(i, pth)
        lengths.pop(i, None)                 # an end point moved
        dirty.update((pth[0], pth[1]))
    dirty.discard(None)
    return dirty

def join_chains(nodes, edges, width_px: float = 0.0, label: str = "") -> List[Path]:
    """Merge edges through nodes of degree 2; junction ends snap to the cluster centre.

    With a stroke width (``width_px > 0``) bridges are resolved first, the straightest pair of
    branches is continued smoothly through each junction and the branches left there are
    re-attached.  Returns (points (x, y), closed) per stroke.  ``label`` (the photo name) only goes
    into the log line of the remark-172 guard."""
    nodes = dict(nodes)
    if width_px > 0:
        n_junc = sum(1 for kind, _ in nodes.values() if kind == "junc")
        if n_junc > MAX_SMOOTH_JUNCTIONS:
            # remark 172: a dense mesh (a hatched / noisy image, not handwriting) — plain joins
            log.info("centerline %s: %d junctions > %d — dense mesh, smoothing skipped (plain joins)",
                     label or "?", n_junc, MAX_SMOOTH_JUNCTIONS)   # remark 182: every time
            width_px = 0.0
    paths = _initial_paths(nodes, edges)
    if width_px > 0:
        paths = resolve_bridges(nodes, paths, width_px)
    smooth_nodes = _join_through_nodes(nodes, paths, width_px)
    if width_px > 0 and smooth_nodes:
        trim = 1.2 * width_px
        grid = _PointGrid(paths, 2.0 * trim)          # remark 171: nearest points via a grid
        inc = _incidence(paths)                       # ends only leave nodes from here on
        for n in smooth_nodes:
            _check()   # remark 181: cancel point
            _reattach(paths, n, trim, max(6.0, 2.0 * width_px), _centre(nodes[n][1]),
                      ends=inc.get(n, ()), grid=grid)
    return _finish_paths(paths)


# Remark 172: above this many junction clusters the skeleton is a mesh, not handwriting (real
# signature photos ≤ 75, synthetic signatures ≤ 204): bridges, smooth joins and re-attaching are skipped
# there and the chains are joined plainly.  Remark 182: since remark 171 the smooth joins are fast, so this
# is only a safety net (a 40-line random mesh with 5800–7700 junctions keeps its smooth joins).
MAX_SMOOTH_JUNCTIONS = 10_000


def _initial_paths(nodes, edges):
    """Edges as float working paths [(row, col)]; ends at a junction move to its centre."""
    paths = []
    for a, b, px in edges:
        pts = [(float(y), float(x)) for y, x in px]
        if a is not None and nodes[a][0] == "junc":
            pts[0] = _centre(nodes[a][1])
        if b is not None and nodes[b][0] == "junc":
            pts[-1] = _centre(nodes[b][1])
        paths.append([a, b, pts])
    return paths


def _join_through_nodes(nodes, paths, width_px: float) -> set:
    """Merge paths (in place) through every node with exactly two branches, then through junctions
    along their straightest pair of branches (no notch at the joint, an «X» crossing becomes two
    long strokes).  Returns the junctions joined with a smooth curve.

    Remark 171: the node picked each time is the first one :func:`_incidence` would list — the one
    with the smallest first (path, end) entry — found from two heaps kept up to date with the
    incidence lists (lazy entries, checked when they reach the top) instead of a full rebuild per merge."""
    reach = max(6.0, 2.0 * width_px)
    done: set = set()            # junctions without a straight pair
    smooth_nodes: set = set()
    two: list = []               # (first entry, node) of nodes that may have two branches
    many: list = []              # … that may have three or more
    inc = _Incidence(paths)

    def push(n):
        lst = inc.map.get(n)
        if not lst:
            return
        if len(lst) == 2:
            if lst[0][0] != lst[1][0]:
                heapq.heappush(two, (lst[0], n))
        elif len(lst) >= 3 and n not in done:
            heapq.heappush(many, (lst[0], n))

    for n in inc.map:
        push(n)
    inc.on_change = push
    while True:
        _check()   # remark 181: cancel point
        target = None
        while two:
            key, n = two[0]
            lst = inc.map.get(n)
            if lst and lst[0] == key and len(lst) == 2 and lst[0][0] != lst[1][0]:
                target = n
                (i, ei), (j, ej) = lst
                break
            heapq.heappop(two)
        if target is None:
            while many:
                key, n = many[0]
                lst = inc.map.get(n)
                if n in done or not lst or lst[0] != key or len(lst) < 3:
                    heapq.heappop(many)
                    continue
                pair = _straightest_pair(paths, lst, reach)
                if pair is None:
                    done.add(n)
                    heapq.heappop(many)
                    continue
                target, (i, ei), (j, ej) = n, pair[0], pair[1]
                break
            if target is None:
                break
        inc.remove_path(i, paths[i])
        inc.remove_path(j, paths[j])
        if _merge_paths(paths, i, ei, j, ej, nodes, target, width_px):
            smooth_nodes.add(target)
        inc.add_path(len(paths) - 1, paths[-1])
    return smooth_nodes


def _straightest_pair(paths, lst, reach: float):
    """The two branch ends of a junction (``lst`` = its (path, end) list) of different paths leaving
    in the most nearly opposite directions with cos < −0.6, or ``None``."""
    dirs = [_outward(_from_end(paths[i], e), reach) for i, e in lst]
    cand = None
    for u in range(len(lst)):
        for v in range(u + 1, len(lst)):
            if lst[u][0] == lst[v][0]:
                continue
            dot = _dot(dirs[u], dirs[v])
            if dot < -0.6 and (cand is None or dot < cand[0]):
                cand = (dot, u, v)
    if cand is None:
        return None
    return lst[cand[1]], lst[cand[2]]

def _merge_paths(paths, i, ei, j, ej, nodes, node, width_px: float) -> bool:
    """Replace paths i and j (meeting at ``node`` with ends ei, ej) by one appended path.  At a
    junction with a stroke width the joint is a Hermite curve; returns True in that case."""
    a_pts, a_start = _to_end(paths[i], ei), _far_node(paths[i], ei)
    b_pts, b_end = _from_end(paths[j], ej), _far_node(paths[j], ej)
    paths[i] = None
    paths[j] = None
    smooth = width_px > 0 and nodes[node][0] == "junc"
    if smooth:
        pts = hermite_join(a_pts, b_pts, 1.2 * width_px, max(6.0, 2.0 * width_px))
    else:
        pts = a_pts + b_pts[1:]
    paths.append([a_start, b_end, pts])
    return smooth


def _finish_paths(paths) -> List[Path]:
    """Live working paths → (points (x, y), closed); a closed path does not repeat its first point."""
    out = []
    for a, b, pts in (p for p in paths if p is not None):
        closed = (a is None and b is None and len(pts) > 2 and pts[0] == pts[-1]) or (a is not None and a == b)
        if closed and pts[0] == pts[-1]:
            pts = pts[:-1]
        out.append(([(x, y) for y, x in pts], closed))
    return out


# --------------------------------------------------------------------------- smoothing
def smooth_path(pts: List[Tuple[float, float]], closed: bool, radius: int = 2) -> List[Tuple[float, float]]:
    """Moving average over ±radius points (end points of open paths stay where they are)."""
    n = len(pts)
    if n < 3 or radius <= 0:
        return list(pts)
    arr = np.asarray(pts, dtype=float)
    out = arr.copy()
    for i in range(n):
        if not closed and (i == 0 or i == n - 1):
            continue
        r = radius if closed else min(radius, i, n - 1 - i)
        idx = [(i + k) % n for k in range(-r, r + 1)]
        out[i] = arr[idx].mean(axis=0)
    return [tuple(p) for p in out]


def simplify_path(pts: List[Tuple[float, float]], closed: bool, tol: float) -> List[Tuple[float, float]]:
    if len(pts) < 3 or cv2 is None:
        return list(pts)
    a = np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2)
    s = cv2.approxPolyDP(a, float(tol), bool(closed)).reshape(-1, 2)
    return [(float(x), float(y)) for x, y in s]


# --------------------------------------------------------------------------- main entry
def centerline_paths(bm: np.ndarray, spur_px: Optional[float] = None, label: str = "") -> List[Path]:
    """Bitmap (bool, True = ink) → list of (points in pixel coordinates (x, y), closed).  ``label``: the photo
    name for the log."""
    if not bm.any():
        return []
    sk = zhang_suen(bm)
    width_px = 3.0
    if cv2 is not None:
        dist = cv2.distanceTransform(bm.astype(np.uint8), cv2.DIST_L2, 3)
        vals = dist[sk]
        if vals.size:
            width_px = max(2.0, 2.0 * float(np.median(vals)))      # typical stroke width
    if spur_px is None:
        spur_px = max(3.0, 1.2 * width_px)
    nodes, edges = skeleton_graph(sk)
    edges = prune_spurs(nodes, stitch_edges(edges, nodes, max(3.0, width_px)), spur_px)
    out = []
    for pts, closed in join_chains(nodes, edges, width_px, label):
        _check()   # remark 181: cancel point
        # pixel centres
        pts = [(x + 0.5, y + 0.5) for x, y in pts]
        if len(pts) == 1:
            x, y = pts[0]
            pts = [(x - 0.5, y), (x + 0.5, y)]   # a dot (e.g. over «i») stays visible as a tiny dash
        pts = smooth_path(pts, closed, 3)
        pts = smooth_path(pts, closed, 3)
        pts = simplify_path(pts, closed, 0.25)
        if len(pts) >= 2:
            out.append((pts, closed))
    return out
