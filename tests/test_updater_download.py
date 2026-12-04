"""Remark 138: the update download only talks to GitHub's download hosts, is size-limited and goes into the
app's own folder (core/updater.py)."""
import io
import urllib.error
import urllib.request

import pytest

from core import updater as U


@pytest.mark.parametrize("url, ok", [
    ("https://github.com/o/r/releases/download/v1.2/SignatureExtractor-1.2-setup.exe", True),
    ("https://objects.githubusercontent.com/github-production-release-asset/1", True),
    ("https://release-assets.githubusercontent.com/github-production-release-asset/1?sig=x", True),
    ("https://GitHub.com/o/r/a.exe", True),
    ("http://github.com/o/r/a.exe", False),               # not https
    ("https://github.com.evil.example/a.exe", False),     # look-alike host
    ("https://evil.example/github.com/a.exe", False),
    ("https://user@github.com/a.exe", False),             # user info
    ("https://github.com:8443/a.exe", False),             # other port
    ("https://api.github.com/repos/o/r/releases/latest", False),
    ("file:///C:/Windows/notepad.exe", False),
    ("", False),
    (None, False),
])
def test_asset_url_ok(url, ok):
    assert U.asset_url_ok(url) is ok


def test_redirect_only_to_allowed_hosts():
    h = U._AssetRedirects()
    req = urllib.request.Request("https://github.com/o/r/releases/download/v1/a.exe")
    good = h.redirect_request(req, None, 302, "Found", {}, "https://release-assets.githubusercontent.com/x?sig=1")
    assert good is not None and good.full_url.startswith("https://release-assets.githubusercontent.com/")
    with pytest.raises(urllib.error.URLError):
        h.redirect_request(req, None, 302, "Found", {}, "https://evil.example/a.exe")
    with pytest.raises(urllib.error.URLError):
        h.redirect_request(req, None, 302, "Found", {}, "http://objects.githubusercontent.com/a.exe")


def test_open_stream_refuses_other_hosts_before_any_network(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("must not connect")
    monkeypatch.setattr(U._ASSET_OPENER, "open", no_network)
    for url in ("https://evil.example/a.exe", "http://github.com/a.exe"):
        with pytest.raises(U.DownloadFailed):
            U.open_stream(url)


class _Resp(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if length is None else length)}

    def __exit__(self, *a):
        self.close()


def test_fetch_asset_size_limit(monkeypatch):
    monkeypatch.setattr(U._ASSET_OPENER, "open", lambda req, timeout=None: _Resp(b"a" * 100))
    assert U.fetch_asset("https://github.com/o/r/a.sha256", limit=100) == b"a" * 100
    with pytest.raises(U.DownloadFailed):
        U.fetch_asset("https://github.com/o/r/a.sha256", limit=99)


def test_expected_sha256_uses_the_checked_fetch(monkeypatch):
    rel = U.Release("1.2", "https://github.com/o/r/a.exe", "SignatureExtractor-1.2-setup.exe",
                    "https://evil.example/a.sha256", notes="")
    monkeypatch.setattr(U._ASSET_OPENER, "open", lambda *a, **k: pytest.fail("must not connect"))
    assert U.expected_sha256(rel) is None          # the asset on another host is not read


def _rel():
    return U.Release("1.2", "https://github.com/o/r/a.exe", "SignatureExtractor-1.2-setup.exe", None)


def test_download_refuses_a_declared_size_over_the_limit(tmp_path):
    with pytest.raises(U.DownloadFailed):
        U.download(_rel(), tmp_path, opener=lambda u: _Resp(b"MZ", length=U.MAX_INSTALLER_BYTES + 1))
    assert list(tmp_path.iterdir()) == []


def test_download_stops_when_the_stream_exceeds_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(U, "MAX_INSTALLER_BYTES", 100_000)
    with pytest.raises(U.DownloadFailed):
        U.download(_rel(), tmp_path, opener=lambda u: _Resp(b"x" * 300_000, length=0))
    assert list(tmp_path.iterdir()) == []


def test_download_goes_to_the_private_folder_and_clears_old_files(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    d = U.update_dir()
    assert d == tmp_path / "local" / "Signature Extractor" / "updates" and d.is_dir()
    (d / "SignatureExtractor-1.1-setup.exe").write_bytes(b"old")
    (d / "SignatureExtractor-1.2-setup.exe.part").write_bytes(b"broken")
    (d / "notes.txt").write_text("not ours")
    p = U.download(_rel(), None, opener=lambda u: _Resp(b"MZ" + b"z" * 1000))
    assert p == d / "SignatureExtractor-1.2-setup.exe" and p.read_bytes().startswith(b"MZ")
    assert sorted(x.name for x in d.iterdir()) == ["SignatureExtractor-1.2-setup.exe", "notes.txt"]


def test_update_dir_without_localappdata_uses_appdata(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roam"))
    assert U.update_dir() == tmp_path / "roam" / "Signature Extractor" / "updates"


def test_uninstaller_removes_the_update_folder():
    from pathlib import Path
    iss = (Path(__file__).resolve().parents[1] / "packaging" / "installer.iss").read_text(encoding="utf-8")
    body = iss.split("procedure RemoveAppData;", 1)[1].split("\nend;", 1)[0]
    assert "{localappdata}\\Signature Extractor\\updates'), True, True, True)" in body
