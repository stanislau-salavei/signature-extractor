"""Stage 5: core/updater (no Tk, no real network)."""
import datetime as dt
import hashlib
import http.server
import io
import json
import logging
import threading
import time

import pytest

from core import updater as U


def test_versions():
    assert U.parse_version("v1.10") == (1, 10)
    assert U.parse_version("1.0.0") == (1,) == U.parse_version("1")
    assert U.parse_version("beta") == ()
    assert U.is_newer("v1.1", "1.0") and U.is_newer("1.10", "1.9")
    assert not U.is_newer("v1.0", "1.0") and not U.is_newer("0.9", "1.0") and not U.is_newer("junk", "1.0")


def _release_json(tag="v1.2", sha=True):
    assets = [{"name": f"SignatureExtractor-{tag.lstrip('v')}-setup.exe", "browser_download_url": "https://x/inst.exe"}]
    if sha:
        assets.append({"name": f"SignatureExtractor-{tag.lstrip('v')}-setup.exe.sha256",
                       "browser_download_url": "https://x/inst.sha256"})
    assets.append({"name": "Source.zip", "browser_download_url": "https://x/src.zip"})
    return {"tag_name": tag, "body": "Notes", "assets": assets}


def test_parse_release_and_check():
    rel = U.parse_release(_release_json())
    assert rel.version == "1.2" and rel.installer_url == "https://x/inst.exe" and rel.sha_url == "https://x/inst.sha256"
    new = U.check_latest("1.0", "api", lambda u: json.dumps(_release_json()).encode())
    assert new.status == "new" and new.release.version == "1.2"
    assert U.check_latest("1.2", "api", lambda u: json.dumps(_release_json()).encode()).status == "latest"

    def boom(u):
        raise OSError("no network")
    assert U.check_latest("1.0", "api", boom).status == "offline"
    assert U.check_latest("1.0", "api", lambda u: b"<html>").status == "offline"


def test_expected_sha_from_asset_or_notes():
    h = "a" * 64
    rel = U.parse_release(_release_json())
    assert U.expected_sha256(rel, lambda u: f"{h}  SignatureExtractor-1.2-setup.exe\n".encode()) == h
    rel2 = U.parse_release(dict(_release_json(sha=False), body=f"SHA-256: {h.upper()}"))
    assert U.expected_sha256(rel2, lambda u: b"") == h
    rel3 = U.parse_release(dict(_release_json(sha=False), body="nothing"))
    assert U.expected_sha256(rel3, lambda u: b"") is None


class _Resp(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(length if length is not None else len(data))}


def test_download_progress_verify_ok(tmp_path):
    data = b"MZ" + b"x" * 200_000
    rel = U.parse_release(_release_json())
    seen = []
    p = U.download(rel, tmp_path, lambda d, t: seen.append((d, t)), None, lambda u: _Resp(data))
    assert p.name == "SignatureExtractor-1.2-setup.exe" and p.read_bytes() == data
    assert seen[-1] == (len(data), len(data)) and len(seen) > 1
    assert U.verify(p, hashlib.sha256(data).hexdigest()) and p.exists()


def test_verify_mismatch_deletes(tmp_path):
    p = tmp_path / "f.exe"
    p.write_bytes(b"abc")
    assert not U.verify(p, "0" * 64) and not p.exists()
    p.write_bytes(b"abc")
    assert not U.verify(p, None) and not p.exists()


def test_download_short_read_and_cancel_remove_part(tmp_path):
    rel = U.parse_release(_release_json())
    with pytest.raises(U.DownloadFailed):
        U.download(rel, tmp_path, None, None, lambda u: _Resp(b"abc", length=1000))
    assert list(tmp_path.iterdir()) == []
    ev = threading.Event()
    ev.set()
    with pytest.raises(U.DownloadCancelled):
        U.download(rel, tmp_path, None, ev, lambda u: _Resp(b"abc"))
    assert list(tmp_path.iterdir()) == []

    def broken(u):
        raise OSError("reset")
    with pytest.raises(U.DownloadFailed):
        U.download(rel, tmp_path, None, None, broken)


def test_due_once_a_day():
    now = dt.datetime(2026, 11, 18, 12, 0)
    assert U.due(None, now) and U.due("garbage", now)
    assert not U.due("2026-11-18T01:00:00", now)
    assert U.due("2026-11-17T11:59:00", now)


TEST_API = "https://api.github.com/repos/someone/se-update-test/releases/latest"


# ================================================================== api_url()
@pytest.mark.parametrize("raw", [
    TEST_API, f"  {TEST_API}  ", f'"{TEST_API}"', f"'{TEST_API}'", f"\u201c{TEST_API}\u201d",
    f"\u00ab{TEST_API}\u00bb", f"\ufeff{TEST_API}", f"\u200b{TEST_API}\u200b", f"\u00a0{TEST_API}\r\n",
    f'"{TEST_API}" ',
])
def test_api_url_trims_quotes_and_invisible(monkeypatch, raw):
    monkeypatch.setenv(U.API_ENV, raw)
    assert U.api_url() == TEST_API


def test_api_url_unset_or_blank_is_project_without_warning(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="core.updater")
    monkeypatch.delenv(U.API_ENV, raising=False)
    assert U.api_url() == U.API_LATEST
    monkeypatch.setenv(U.API_ENV, '  ""  ')
    assert U.api_url() == U.API_LATEST
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize("raw", ["api.github.com/repos/x/y/releases/latest", "file:///etc/passwd",
                                 "https://api.github.com/repos/x y/releases/latest", "ftp://x",
                                 "http://api.github.com/repos/x/y/releases/latest",      # remark 150: https only
                                 "http://evil.example/releases/latest", "http://127.0.0.1.evil.example/x"])
def test_api_url_rejected_is_warned(monkeypatch, caplog, raw):
    caplog.set_level(logging.DEBUG, logger="core.updater")
    monkeypatch.setenv(U.API_ENV, raw)
    assert U.api_url() == U.API_LATEST
    w = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(w) == 1 and U.API_ENV in w[0] and repr(raw) in w[0] and U.API_LATEST in w[0]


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


def warnings_of(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


def test_404_from_releases_latest_is_up_to_date(server, caplog):
    caplog.set_level(logging.DEBUG, logger="core.updater")
    url = server + "/repos/o/r/releases/latest"
    r = U.check_latest("1.0", url)
    assert r.status == "latest" and r.release is None
    w = warnings_of(caplog)
    assert len(w) == 1 and url in w[0] and "404" in w[0]


def test_404_elsewhere_stays_offline(server, caplog):
    caplog.set_level(logging.DEBUG, logger="core.updater")
    url = server + "/repos/o/r/releases/tags/v9.9"
    assert U.check_latest("1.0", url).status == "offline"
    w = warnings_of(caplog)
    assert len(w) == 1 and url in w[0] and "HTTPError" in w[0] and "HTTP 404" in w[0]


def test_403_rate_limit_logs_reset_time(server, caplog):
    caplog.set_level(logging.DEBUG, logger="core.updater")
    reset = int(time.time()) + 1800
    _H.routes["/rl/releases/latest"] = (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(reset)},
                                        b'{"message":"API rate limit exceeded"}')
    url = server + "/rl/releases/latest"
    assert U.check_latest("1.0", url).status == "offline"
    w = warnings_of(caplog)
    when = dt.datetime.fromtimestamp(reset).astimezone().isoformat(timespec="seconds")
    assert len(w) == 1 and url in w[0] and "HTTP 403" in w[0] and "remaining 0" in w[0] and when in w[0]


def test_500_and_bad_json_and_no_server_are_offline_with_warning(server, caplog):
    caplog.set_level(logging.DEBUG, logger="core.updater")
    _H.routes["/e500/releases/latest"] = (500, {}, b"oops")
    _H.routes["/html/releases/latest"] = (200, {}, b"<html>")
    assert U.check_latest("1.0", server + "/e500/releases/latest").status == "offline"
    assert U.check_latest("1.0", server + "/html/releases/latest").status == "offline"
    assert U.check_latest("1.0", "http://127.0.0.1:1/releases/latest").status == "offline"   # refused
    w = warnings_of(caplog)
    assert len(w) == 3
    assert "HTTP 500" in w[0] and "JSONDecodeError" in w[1] and "URLError" in w[2]
    assert all("update check http://127.0.0.1" in x for x in w)


def test_normal_answer_unchanged(server):
    rel = {"tag_name": "v1.0.2", "body": "", "assets": [
        {"name": "SignatureExtractor-1.0.2-setup.exe", "browser_download_url": "https://x/a.exe"},
        {"name": "SignatureExtractor-1.0.2-setup.exe.sha256", "browser_download_url": "https://x/a.sha"}]}
    _H.routes["/ok/releases/latest"] = (200, {"Content-Type": "application/json"}, json.dumps(rel).encode())
    url = server + "/ok/releases/latest"
    r = U.check_latest("1.0.1", url)
    assert r.status == "new" and r.release.version == "1.0.2" and r.release.sha_url == "https://x/a.sha"
    assert U.check_latest("1.0.2", url).status == "latest"


# ================================================================== update from the app
def test_update_installer_flags_d5(tmp_path):
    from ui import platform_win as PW
    cmd = PW.installer_command(tmp_path / "SignatureExtractor-1.1-setup.exe")
    assert cmd[0].endswith("SignatureExtractor-1.1-setup.exe")
    assert cmd[1:] == ["/SILENT", "/SP-", "/CLOSEAPPLICATIONS", "/NORESTARTAPPLICATIONS"]
    assert "/VERYSILENT" not in cmd


def test_update_api_env_override(monkeypatch):
    monkeypatch.delenv(U.API_ENV, raising=False)
    assert U.api_url() == U.API_LATEST == "https://api.github.com/repos/stanislau-salavei/signature-extractor/releases/latest"
    test = "https://api.github.com/repos/someone/se-update-test/releases/latest"
    monkeypatch.setenv(U.API_ENV, test)
    assert U.api_url() == test
    monkeypatch.setenv(U.API_ENV, "file:///etc/passwd")
    assert U.api_url() == U.API_LATEST
    for local in ("http://127.0.0.1:8123/repos/o/r/releases/latest", "http://localhost:9/releases/latest"):
        monkeypatch.setenv(U.API_ENV, local)                 # remark 150: a local test server only
        assert U.api_url() == local


def test_release_tag_and_asset_names_match_updater():
    data = {"tag_name": "v1.0.1", "body": "",
            "assets": [{"name": "SignatureExtractor-1.0.1-setup.exe", "browser_download_url": "https://x/a.exe"},
                       {"name": "SignatureExtractor-1.0.1-setup.exe.sha256", "browser_download_url": "https://x/a.sha"}]}
    r = U.parse_release(data)
    assert r.installer_url == "https://x/a.exe" and r.sha_url == "https://x/a.sha"
    assert U.is_newer("v1.0.1", "1.0") and U.is_newer("v1.1", "1.0.1") and not U.is_newer("v1.0", "1.0")
