"""Remarks 171 / 172: the centreline of a dense mesh (a hatched or noisy image) must not take minutes.

171 — the junction joining keeps its incidence lists, path lengths and a point grid up to date
instead of rebuilding them per merge (same result, bit for bit); 172 — above
``MAX_SMOOTH_JUNCTIONS`` junction clusters smoothing is skipped and the chains are joined plainly.
Only synthetic images are used."""
from __future__ import annotations

import copy
import logging
import math
import time

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from core import centerline as C  # noqa: E402


def _mesh(w: int, h: int, lines: int, width: int, seed: int = 1) -> np.ndarray:
    """Random 6-point polylines crossing each other many times."""
    m = np.zeros((h, w), np.uint8)
    rng = np.random.default_rng(seed)
    for _ in range(lines):
        cv2.polylines(m, [rng.integers(0, [w, h], size=(6, 2)).astype(np.int32)], False, 1, width)
    return m > 0


def _signature(seed: int = 3) -> np.ndarray:
    """A few looping 3 px strokes and an underline — handwriting-like, a few dozen junctions."""
    w, h = 600, 300
    m = np.zeros((h, w), np.uint8)
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 1, 1500)
    for k in range(3):
        a = rng.uniform(2, 5, 3)
        ph = rng.uniform(0, 6.28, 3)
        x = 0.08 * w + 0.84 * w * t + 0.10 * w * np.sin(2 * math.pi * a[0] * t + ph[0])
        y = (h / 2 + 0.30 * h * np.sin(2 * math.pi * a[1] * t + ph[1]) * np.cos(2 * math.pi * a[2] * t + ph[2])
             + (k - 1) * 0.08 * h)
        cv2.polylines(m, [np.stack([x, y], 1).astype(np.int32)], False, 1, 3)
    cv2.line(m, (60, 255), (540, 210), 1, 3)
    return m > 0


def _graph(bm: np.ndarray, width: float):
    nodes, edges = C.skeleton_graph(C.zhang_suen(bm))
    edges = C.prune_spurs(nodes, C.stitch_edges(edges, nodes, max(3.0, width)), max(3.0, 1.2 * width))
    return nodes, edges


def _junctions(nodes) -> int:
    return sum(1 for kind, _ in nodes.values() if kind == "junc")


def test_r171_dense_mesh_below_the_guard_is_fast():
    """~950 junctions (smoothing still on): 0.7 s here, the per-merge rebuilds took ~22 s."""
    bm = _mesh(500, 400, 15, 2)
    nodes, _ = C.skeleton_graph(C.zhang_suen(bm))
    assert 500 < _junctions(nodes) <= C.MAX_SMOOTH_JUNCTIONS
    t = time.perf_counter()
    paths = C.centerline_paths(bm)
    assert time.perf_counter() - t < 10.0           # generous: CI machines are slower
    assert len(paths) > 100


def test_r172_mesh_above_the_guard_is_joined_plainly_and_logged_once(monkeypatch, caplog):
    """~2350 junctions: plain joins, about a second (before remark 171 the smooth joins took ~11 minutes)."""
    monkeypatch.setattr(C, "_dense_logged", False)
    bm = _mesh(800, 600, 25, 2)
    nodes, edges = _graph(bm, 2.0)
    assert _junctions(nodes) > C.MAX_SMOOTH_JUNCTIONS
    with caplog.at_level(logging.INFO, logger="core.centerline"):
        t = time.perf_counter()
        smooth = C.join_chains(copy.deepcopy(nodes), copy.deepcopy(edges), 2.0)
        assert time.perf_counter() - t < 20.0
        C.join_chains(copy.deepcopy(nodes), copy.deepcopy(edges), 2.0)
    assert repr(smooth) == repr(C.join_chains(copy.deepcopy(nodes), copy.deepcopy(edges), 0.0))
    dense = [r for r in caplog.records if "dense mesh" in r.getMessage()]
    assert len(dense) == 1


def test_r172_handwriting_keeps_smoothing(monkeypatch):
    """The guard is far above handwriting; forcing it lower switches to the plain joins."""
    nodes, edges = _graph(_signature(), 3.0)
    assert 3 <= _junctions(nodes) < C.MAX_SMOOTH_JUNCTIONS / 5
    plain = repr(C.join_chains(copy.deepcopy(nodes), copy.deepcopy(edges), 0.0))
    assert repr(C.join_chains(copy.deepcopy(nodes), copy.deepcopy(edges), 3.0)) != plain
    monkeypatch.setattr(C, "MAX_SMOOTH_JUNCTIONS", 2)
    monkeypatch.setattr(C, "_dense_logged", True)
    assert repr(C.join_chains(copy.deepcopy(nodes), copy.deepcopy(edges), 3.0)) == plain


@pytest.mark.parametrize("seed", range(6))
def test_r171_grid_reattach_matches_the_full_scan(seed):
    """The point grid finds exactly the nearest stroke point the scan over every path found."""
    bm = _mesh(220, 160, 6, 3, seed)
    width = 3.0
    nodes, edges = _graph(bm, width)
    paths = C.resolve_bridges(nodes, C._initial_paths(nodes, edges), width)
    smooth = C._join_through_nodes(nodes, paths, width)
    assert smooth
    trim, reach = 1.2 * width, max(6.0, 2.0 * width)
    full, fast = copy.deepcopy(paths), copy.deepcopy(paths)
    grid, inc = C._PointGrid(fast, 2.0 * trim), C._incidence(fast)
    for n in smooth:
        c = C._centre(nodes[n][1])
        C._reattach(full, n, trim, reach, c)
        C._reattach(fast, n, trim, reach, c, ends=inc.get(n, ()), grid=grid)
    assert repr(fast) == repr(full)
