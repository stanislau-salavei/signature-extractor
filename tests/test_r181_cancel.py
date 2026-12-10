"""Remark 181: a cancelled or superseded worker task stops at once (cooperative cancel points), the next task
runs without waiting.  Synthetic images only."""
from __future__ import annotations

import threading
import time

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from core import centerline as C  # noqa: E402
from core import worker as W  # noqa: E402


def _drain(w, until, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        w.poll()
        if until():
            return True
        time.sleep(0.01)
    return False


def _mesh(w=1500, h=1000, lines=40):
    m = np.zeros((h, w), np.uint8)
    rng = np.random.default_rng(1)
    for _ in range(lines):
        cv2.polylines(m, [rng.integers(0, [w, h], size=(6, 2)).astype(np.int32)], False, 1, 1)
    return m > 0


def test_r181_cancel_point_is_a_no_op_outside_the_worker():
    W.raise_if_cancelled()                       # UI thread / plain call: nothing happens
    assert C.centerline_paths(np.zeros((5, 5), bool)) == []


def test_r181_cancel_stops_a_running_task_and_drops_it():
    w = W.BackgroundWorker()
    started, done, errors, loops = threading.Event(), [], [], []

    def long_task():
        started.set()
        while True:                              # stops only through the cancel point
            loops.append(1)
            W.raise_if_cancelled()
            time.sleep(0.001)
    w.submit("trace", long_task, done.append, errors.append)
    assert started.wait(5)
    w.cancel("trace")
    w.submit("save", lambda: "saved", done.append, errors.append)
    assert _drain(w, lambda: done == ["saved"], 5)
    assert errors == [] and not w.busy()


def test_r181_a_newer_task_of_the_channel_stops_the_running_one():
    w = W.BackgroundWorker()
    started, done = threading.Event(), []

    def old():
        started.set()
        for _ in range(100_000):
            W.raise_if_cancelled()
            time.sleep(0.001)
        return "old"
    w.submit("preview_trace", old, done.append)
    assert started.wait(5)
    t = time.time()
    w.submit("preview_trace", lambda: "new", done.append)
    assert _drain(w, lambda: done == ["new"], 5)
    assert time.time() - t < 2.0


def test_r181_centreline_trace_of_a_dense_mesh_stops_at_once():
    """The 1500 × 1000 mesh takes ~7 s to trace here; cancelled after 0.5 s the worker is free within ~1 s."""
    bm = _mesh()
    w = W.BackgroundWorker()
    done, errors = [], []
    w.submit("preview_trace", lambda: C.centerline_paths(bm), done.append, errors.append)
    time.sleep(0.5)
    t = time.time()
    w.cancel("preview_trace")
    w.submit("save", lambda: "saved", done.append, errors.append)
    assert _drain(w, lambda: done == ["saved"], 30)
    assert time.time() - t < 3.0 and errors == []
