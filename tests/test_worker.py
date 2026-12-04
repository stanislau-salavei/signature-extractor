"""Tests of worker."""
import threading
import time


from core.worker import BackgroundWorker


def _drain(w, done, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end and not done():
        w.poll()
        time.sleep(0.01)
    time.sleep(0.1)
    w.poll()


def test_stale_results_are_dropped_and_errors_delivered():
    w = BackgroundWorker()
    gate = threading.Event()
    got = []
    w.submit("blocker", lambda: (gate.wait(2), "b")[1], got.append)
    w.submit("preview", lambda: "old", got.append)
    w.submit("preview", lambda: "new", got.append)
    errs = []
    w.submit("save", lambda: 1 / 0, got.append, errs.append)
    gate.set()
    _drain(w, lambda: errs and len(got) >= 2)
    assert "new" in got and "old" not in got and "b" in got
    assert len(errs) == 1 and isinstance(errs[0], ZeroDivisionError)


# ================================================================== worker priority
def test_worker_runs_user_requests_before_background():
    from core.worker import BackgroundWorker
    w = BackgroundWorker()
    gate = threading.Event()
    order = []
    w.submit("block", lambda: gate.wait(2), lambda r: None)
    time.sleep(0.05)
    for i in range(5):
        w.submit(f"bg{i}", lambda i=i: order.append(f"bg{i}"), lambda r: None, priority=10)
    w.submit("user", lambda: order.append("user"), lambda r: None, priority=0)
    gate.set()
    end = time.time() + 3
    while time.time() < end and len(order) < 6:
        w.poll()
        time.sleep(0.01)
    assert order[0] == "user" and len(order) == 6


# ================================================================== 118: B14 worker polling, C7 theme
def test_b14_worker_busy_and_on_submit():
    import threading
    from core.worker import BackgroundWorker
    w = BackgroundWorker()
    calls, got = [], []
    w.on_submit = lambda: calls.append(1)
    assert not w.busy()
    ev = threading.Event()
    w.submit("a", lambda: ev.wait(5) or 1, got.append, None)
    assert calls == [1] and w.busy()
    ev.set()
    import time
    for _ in range(200):
        w.poll()
        if got:
            break
        time.sleep(0.01)
    assert got == [1] and not w.busy()
    w.submit("b", lambda: 2, got.append, None)
    w.cancel("b")
    for _ in range(200):
        w.poll()
        if not w.busy():
            break
        time.sleep(0.01)
    assert not w.busy() and got == [1]
