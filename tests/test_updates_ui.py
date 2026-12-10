"""ui/updates.py and ui/dialogs/update.py: the update window, download and install."""
from __future__ import annotations

import hashlib
import http.server
import io
import json
import logging
import threading
import time
from pathlib import Path

import pytest

from core import release_notes as RN
from core import signing
from core import updater as U
from core.version import VERSION


ROOT = Path(__file__).resolve().parents[1]


FIX = Path(__file__).parent / "fixtures" / "release_notes"


MARKED = """<!-- lang:ru -->
## Извлечение подписи 1.0.2

Вступление.

**Что изменилось**
- Кнопки поворота фото на 90° (`Ctrl+R`, `Ctrl+Shift+R`).
- В справке — новый раздел **«Поворот фото»**, см. [справку](https://example.com/help).
* Длинный пункт,
  который продолжается на следующей строке.

**Установка**
- Скачайте `SignatureExtractor-1.0.2-setup.exe` ниже.

---

<!-- lang:en -->
## Signature Extractor 1.0.2

**What's changed**
- Rotate buttons (_Ctrl+R_ keeps underscores: setup_file_name).
- *Italic* and __bold__ text.

**Installation**
- Download it.

SHA-256 (SignatureExtractor-1.0.2-setup.exe): `""" + "ab" * 32 + "`\n"


LONG = MARKED.replace("* Длинный пункт,", "\n".join(f"- Пункт номер {i} с текстом средней длины." for i in range(8))
                      + "\n* Длинный пункт,")


def _show(app, body, page="https://github.com/x/y/releases/tag/v1.0.2"):
    from ui.widgets.overlay import Popup
    Popup.close_current()
    rel = U.Release("1.0.2", "https://x/i.exe", "SignatureExtractor-1.0.2-setup.exe", None, body, page)
    up = app.updates
    opened = []
    app_open = app.open_url
    app.open_url = opened.append
    try:
        dlg = up.show(rel)
    finally:
        app.open_url = app_open
    dlg.on_link = opened.append
    pump(app, 40)
    return dlg, opened


def _texts(box):
    return [box.itemcget(i, "text") for i in box.find_all() if box.type(i) == "text"]


def test_dialog_normal_state(app):
    from ui.dialogs.update import NOTES_MAX_H, WIDTH
    from ui.widgets.controls import Button
    dlg, opened = _show(app, MARKED)
    assert dlg.pw == WIDTH == 480
    assert [b[0] for b in dlg.buttons_spec] == ["Скачать", "Позже"]
    assert [w.kind for w in dlg.widgets if isinstance(w, Button)] == ["primary", "secondary"]
    runs = [r for ln in dlg.lines for r in ln]
    assert runs[0][1] == "normal" and "Версия 1.0.2 готова к установке" in runs[0][0]
    assert runs[-1] == (" (у вас 1.0.1)".replace("1.0.1", app.VERSION_STR), "muted")
    body = dlg.widgets[0]
    assert "Что изменилось" in _texts(body)
    nb = dlg.notes_box
    assert nb is not None and not dlg.notes_scroll and nb.lh == dlg.notes_content_h < NOTES_MAX_H
    assert dlg.notes == RN.changes(MARKED, "ru")
    # spec: list 8 px under the heading, link 14 px under the list, body padding 20 → footer
    assert abs((nb.ly - dlg.py) - 130.5) < 0.6
    assert abs((dlg.link.ly - (nb.ly + nb.lh)) - 14) < 0.1
    assert abs((dlg.py + 1 + dlg._body_h()) - (dlg.link.ly + dlg.link.lh + 20)) < 0.1
    # the link opens the release page, the dialog stays open
    dlg.link.command()
    assert opened == ["https://github.com/x/y/releases/tag/v1.0.2"] and not dlg.closed
    dlg.escape()                                     # Esc = «Позже»
    assert dlg.closed


def test_dialog_long_list_scrolls(app):
    from ui.dialogs.update import NOTES_MAX_H
    dlg, _ = _show(app, LONG)
    nb = dlg.notes_box
    assert dlg.notes_scroll and nb.lh == NOTES_MAX_H and dlg.notes_content_h > NOTES_MAX_H
    assert nb.scroll == 0
    nb.wheel_handler(-120)
    assert nb.scroll == 48
    nb.wheel_handler(-120 * 100)
    assert nb.scroll == pytest.approx(dlg.notes_content_h - NOTES_MAX_H)
    nb.wheel_handler(120 * 100)
    assert nb.scroll == 0
    # the wheel reaches the list through the global dispatcher while the dialog is open
    from ui.widgets.scroll import ScrollArea
    assert str(app.root) in ScrollArea._global_bound
    dlg.close()


def test_dialog_fallback_link_only(app):
    for body in ("", "garbage", (FIX / "v1.0_published.md").read_text(encoding="utf-8")):
        dlg, opened = _show(app, body)
        assert dlg.notes_box is None and dlg.link is not None
        assert "Что изменилось" not in _texts(dlg.widgets[0])
        assert abs((dlg.link.ly - dlg.py) - 100.3) < 0.6        # 14 px under the version line
        dlg.link.command()
        assert opened and not dlg.closed
        dlg.close()


def test_dialog_downloading_hides_notes_and_link(app):
    dlg, _ = _show(app, MARKED)
    dlg.on_download = lambda: None                   # no network
    dlg._activate(0)
    pump(app, 30)
    assert dlg.downloading and dlg.notes_box is None and dlg.link is None
    assert "Что изменилось" not in _texts(dlg.widgets[0])
    assert [b[0] for b in dlg.buttons_spec] == ["Отмена"]
    dlg.set_progress(42, 100)
    assert "Скачивание… 42 %" in "".join(s for ln in dlg.lines for s, _ in ln)
    dlg.close()


def test_dialog_english(app):
    from core.i18n import I18n
    old = app.i18n
    app.i18n = I18n(ROOT / "i18n" / "strings_ru_en.csv", "en")
    try:
        dlg, _ = _show(app, MARKED)
        assert dlg.notes == RN.changes(MARKED, "en")
        assert "What's changed" in _texts(dlg.widgets[0])
        assert dlg.lines[-1][-1] == (f" (you have {app.VERSION_STR})", "muted")
        dlg.close()
    finally:
        app.i18n = old


def pump(app, ms=50, until=None, timeout=10.0):
    end = time.time() + (timeout if until else ms / 1000)
    while time.time() < end:
        app.root.update()
        if until is not None and until():
            break
        time.sleep(0.01)


# ================================================================== real HTTP answers
class _H(http.server.BaseHTTPRequestHandler):
    routes = {}

    def do_GET(self):
        code, headers, body = self.routes.get(self.path, (404, {}, b'{"message":"Not Found"}'))
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


# ================================================================== UI: address at start-up, 404 → «latest» note
def test_controller_logs_address_and_404_shows_latest(server, caplog, monkeypatch):
    """UpdateController without Tk (a stand-in app): address in the log, 404 → «Установлена последняя версия»."""
    from ui.updates import UpdateController

    class FakeApp:
        VERSION_STR = "1.0"

        def __init__(self):
            self.notes = []
            self.settings = type("S", (), {"data": {}, "get": lambda s, k, d=None: s.data.get(k, d),
                                           "set": lambda s, k, v: s.data.__setitem__(k, v)})()
            self.settings_page = type("P", (), {"set_update_note": lambda s, n: self.notes.append(n)})()
            self.quit = lambda: None

        def t(self, key, **kw):
            return key + ("" if not kw else ":" + ",".join(f"{k}={v}" for k, v in kw.items()))

    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv(U.API_ENV, f'"{server}/repos/o/r/releases/latest"')
    a = FakeApp()
    uc = UpdateController(a)
    assert uc.api_url == f"{server}/repos/o/r/releases/latest"
    info = [r.getMessage() for r in caplog.records if r.name == "ui.updates" and r.levelno == logging.INFO]
    assert info == [f"update check address: {uc.api_url} ({U.API_ENV})"]
    uc._checked(U.check_latest("1.0", uc.api_url), manual=True)
    assert a.notes == ["settings.update.latest:version=1.0"]           # not «settings.update.offline»
    assert a.settings.data.get("last_update_check")


def popups():
    from ui.widgets.overlay import Popup
    return Popup


def close_all():
    P = popups()
    while P.current is not None:
        P.close_current()


def settings(app):
    close_all()
    if not app.settings_open:
        app.open_settings()
    pump(app, 60)
    sp = app.settings_page
    sp.c_sizes.is_open = True
    sp.sync()
    pump(app, 30)
    return sp


# ------------------------------------------------------------------ 4. updates
def _rel_json(ver="1.2"):
    return {"tag_name": f"v{ver}", "body": "", "assets": [
        {"name": f"SignatureExtractor-{ver}-setup.exe", "browser_download_url": "https://x/i.exe"},
        {"name": f"SignatureExtractor-{ver}-setup.exe.sha256", "browser_download_url": "https://x/i.sha256"},
        {"name": f"SignatureExtractor-{ver}-setup.exe.sig", "browser_download_url": "https://x/i.sig"}]}


_TEST_SEED = b"\4" * 32        # a test signing key (remark 140: every update must carry a valid .sig)


class _Resp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def _controller(app, tmp_path, data=b"MZ" + b"y" * 300_000, sha=None, latest="1.2", offline=False, opener=None):
    up = app.updates
    sha = sha or hashlib.sha256(data).hexdigest()

    def fetcher(url):
        if offline:
            raise OSError("offline")
        if url.endswith(".sha256"):
            return f"{sha}  SignatureExtractor-{latest}-setup.exe".encode()
        if url.endswith(".sig"):
            return signing.sig_text(latest, signing.sign(_TEST_SEED, signing.UpdatePayload(latest, data))).encode()
        return json.dumps(_rel_json(latest)).encode()
    up.fetcher = fetcher
    up.signing_key = signing.public_key(_TEST_SEED)
    up.opener = opener or (lambda u: _Resp(data))
    up.dest_dir = tmp_path
    calls = {"launch": [], "quit": 0}
    up.launcher = lambda p: calls["launch"].append(p) or True
    up.others_running = lambda: False

    def q():
        calls["quit"] += 1
    up.quit = q
    return up, calls


def test_manual_check_latest_and_offline_notes(app, tmp_path):
    sp = settings(app)
    up, _ = _controller(app, tmp_path, latest=VERSION)
    sp._check_now()
    pump(app, until=lambda: not up.checking)
    pump(app, 30)
    assert sp.update_note == f"Установлена последняя версия ({VERSION})"
    assert sp.c_upd.desc_lines() == [f"Установлена последняя версия ({VERSION})"]
    up, _ = _controller(app, tmp_path, offline=True)
    sp._check_now()
    pump(app, until=lambda: not up.checking)
    assert sp.update_note == "Не удалось проверить обновления, нет подключения"
    app.close_settings()
    pump(app, 30)
    assert sp.update_note == ""                       # the line lasts until Settings close


def test_new_version_download_verify_launch_quit(app, tmp_path):
    settings(app)
    up, calls = _controller(app, tmp_path)
    app.check_for_updates(manual=True)
    pump(app, until=lambda: popups().current is not None and hasattr(popups().current, "downloading"))
    dlg = popups().current
    assert dlg.title == "Доступна новая версия" and [b[0] for b in dlg.buttons_spec] == ["Скачать", "Позже"]
    dlg._activate(0)
    assert dlg.downloading and [b[0] for b in dlg.buttons_spec] == ["Отмена"]
    assert "Скачивание" in "".join(s for ln in dlg.lines for s, _ in ln)
    pump(app, until=lambda: calls["quit"])
    assert len(calls["launch"]) == 1 and calls["launch"][0].name == "SignatureExtractor-1.2-setup.exe"
    assert calls["launch"][0].exists() and calls["quit"] == 1
    close_all()
    app.close_settings()


def test_damaged_and_failed_downloads(app, tmp_path):
    settings(app)
    up, calls = _controller(app, tmp_path, sha="0" * 64)
    up.show(U.parse_release(_rel_json()))._activate(0)
    pump(app, until=lambda: popups().current is not None and not hasattr(popups().current, "downloading"))
    assert popups().current.title == "Файл обновления повреждён, попробуйте ещё раз"
    assert calls["launch"] == [] and not list(tmp_path.iterdir())     # wrong file deleted
    close_all()

    def broken(u):
        raise OSError("reset by peer")
    up, calls = _controller(app, tmp_path, opener=broken)
    up.show(U.parse_release(_rel_json()))._activate(0)
    pump(app, until=lambda: popups().current is not None and not hasattr(popups().current, "downloading"))
    assert popups().current.title == "Не удалось скачать обновление" and calls["launch"] == []
    close_all()
    app.close_settings()


def test_cancel_download_removes_file(app, tmp_path):
    class Slow(_Resp):
        def read(self, n=-1):
            time.sleep(0.02)
            return super().read(4096)
    up, calls = _controller(app, tmp_path, opener=lambda u: Slow(b"z" * 400_000))
    dlg = up.show(U.parse_release(_rel_json()))
    dlg._activate(0)
    pump(app, until=lambda: dlg.fraction > 0)
    assert 0 < dlg.fraction < 1
    dlg.escape()                                      # Esc = «Отмена»
    assert dlg.closed
    pump(app, 400)
    assert popups().current is None and calls["launch"] == [] and not list(tmp_path.glob("*"))


def test_later_and_silent_check_only_on_screen_1(app, tmp_path, monkeypatch):
    close_all()
    up, _ = _controller(app, tmp_path)
    monkeypatch.delenv("SE_NO_UPDATE_CHECK", raising=False)
    app.settings.set("check_updates", True)
    app.settings.set("last_update_check", "2026-01-01T00:00:00")
    app.open_settings()                               # not on screen 1 → waits
    pump(app, 30)
    up.startup()
    pump(app, until=lambda: up.pending is not None)
    pump(app, 200)
    assert popups().current is None and up.pending is not None
    assert not U.due(app.settings.get("last_update_check"))   # contacted → once a day
    app.close_settings()
    pump(app, until=lambda: popups().current is not None, timeout=3)
    dlg = popups().current
    assert dlg.title == "Доступна новая версия"
    dlg.escape()                                      # Esc = «Позже»
    pump(app, 30)
    assert popups().current is None and not U.due(app.settings.get("last_update_check"))
    up.startup()                                      # same day: no request at all
    assert not up.checking
    # switched off: nothing
    app.settings.set("last_update_check", None)
    app.settings.set("check_updates", False)
    up.startup()
    assert not up.checking
    # offline: silent, retried next start
    app.settings.set("check_updates", True)
    up, _ = _controller(app, tmp_path, offline=True)
    up.startup()
    pump(app, until=lambda: not up.checking)
    pump(app, 30)
    assert popups().current is None and app.settings.get("last_update_check") is None
    app.settings.set("check_updates", False)


# ================================================================== remarks 185–188
def test_r185_installed_update_files_removed_at_start(tmp_path):
    for name in ("SignatureExtractor-1.0.2-setup.exe", "SignatureExtractor-1.0.2-setup.exe.sha256",
                 "SignatureExtractor-1.0.3-setup.exe.part", "SignatureExtractor-1.0.4-setup.exe",
                 "SignatureExtractor-9.0-setup.exe.sig", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    gone = U.clear_installed("1.0.3", tmp_path)
    assert sorted(p.name for p in gone) == ["SignatureExtractor-1.0.2-setup.exe", "SignatureExtractor-1.0.2-setup.exe.sha256",
                                            "SignatureExtractor-1.0.3-setup.exe.part"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["SignatureExtractor-1.0.4-setup.exe",
                                                          "SignatureExtractor-9.0-setup.exe.sig", "notes.txt"]
    assert U.clear_installed("1.0.3", tmp_path / "missing") == [] and not (tmp_path / "missing").exists()


def test_r185_startup_clears_even_with_checks_off(app, tmp_path, monkeypatch):
    up, _ = _controller(app, tmp_path)
    (tmp_path / f"SignatureExtractor-{VERSION}-setup.exe").write_bytes(b"MZ")
    monkeypatch.setenv("SE_NO_UPDATE_CHECK", "1")
    up.startup()
    assert not list(tmp_path.iterdir()) and not up.checking


def test_r186_progress_redrawn_only_on_a_new_percent(app, tmp_path):
    close_all()
    up, _ = _controller(app, tmp_path)
    dlg = up.show(U.parse_release(_rel_json()))
    dlg.on_download = lambda: None                    # no real download: progress is fed by hand
    dlg._activate(0)
    texts = []
    orig = dlg._set_text
    dlg._set_text = lambda p: (texts.append(p), orig(p))
    for done in range(0, 100_001, 64):                # 1563 chunks of a 100 KB file
        dlg.set_progress(done, 100_000)
    assert texts == list(range(1, 101))               # 0 % was drawn when the download started
    assert dlg.fraction >= 0.995                      # the bar follows the percent shown
    close_all()


def test_r187_poll_timer_stops_when_idle(app, tmp_path):
    up, _ = _controller(app, tmp_path, latest=VERSION)
    up.check(manual=False)
    assert up._polling
    pump(app, until=lambda: not up.checking)
    pump(app, until=lambda: not up._polling, timeout=3)
    assert not up._polling and up._threads == 0
    up.check(manual=False)                            # the next check starts it again
    assert up._polling
    pump(app, until=lambda: not up._polling, timeout=5)
    assert not up._polling


def test_r188_check_now_during_the_silent_check_shows_its_result(app, tmp_path):
    sp = settings(app)
    up, _ = _controller(app, tmp_path, latest=VERSION)
    gate = threading.Event()
    fetch = up.fetcher
    up.fetcher = lambda url: (gate.wait(5), fetch(url))[1]
    up.check(manual=False)                            # the silent start-up check, still running …
    sp._check_now()                                   # … when «Проверить сейчас» is pressed
    assert up.checking
    gate.set()
    pump(app, until=lambda: not up.checking)
    pump(app, 30)
    assert sp.update_note == f"Установлена последняя версия ({VERSION})"
    assert not up._manual_waiting
    app.close_settings()


# ================================================================== 176: another window open during an update
def test_r176_update_waits_while_another_window_is_open(app, tmp_path):
    settings(app)
    up, calls = _controller(app, tmp_path)
    others = [True]
    up.others_running = lambda: others[0]
    app.check_for_updates(manual=True)
    pump(app, until=lambda: popups().current is not None and hasattr(popups().current, "downloading"))
    popups().current._activate(0)                                     # «Скачать»
    pump(app, until=lambda: popups().current is not None and not hasattr(popups().current, "downloading"),
         timeout=20)
    dlg = popups().current
    assert dlg.title == "Закройте другие окна программы"
    assert "".join(s for ln in dlg.lines for s, _ in ln) == (
        "Программа открыта ещё в одном окне. Закройте его и нажмите «Повторить» — обновление установится, "
        "и программа запустится снова.")
    assert [(b[0], b[1]) for b in dlg.buttons_spec] == [("Повторить", "primary"), ("Отмена", "secondary")]
    assert calls["launch"] == [] and calls["quit"] == 0              # this window stays, nothing started
    dlg._activate(0)                                                  # still open: asked again
    pump(app, 10)
    assert popups().current is not None and popups().current.title == "Закройте другие окна программы"
    assert calls["launch"] == []
    others[0] = False                                                 # the other window was closed
    popups().current._activate(0)
    pump(app, until=lambda: calls["quit"], timeout=10)
    assert len(calls["launch"]) == 1 and calls["launch"][0].exists() and calls["quit"] == 1
    close_all()
    app.close_settings()


def test_r176_cancel_keeps_the_app_and_other_instance_check_is_safe(app, tmp_path, monkeypatch):
    from ui import platform_win
    settings(app)
    up, calls = _controller(app, tmp_path)
    up.others_running = lambda: True
    up._install(tmp_path / "x.exe")
    pump(app, 10)
    dlg = popups().current
    dlg._activate(1)                                                  # «Отмена»
    pump(app, 10)
    assert popups().current is None and calls == {"launch": [], "quit": 0}
    assert platform_win.other_instance_running() is False            # outside Windows: never blocks
    app.close_settings()
