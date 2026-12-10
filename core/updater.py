"""Updates through GitHub Releases (stage 5, no Tk).

* ``check_latest()`` asks ``releases/latest``, compares the tag with the running version and finds the
  installer ``SignatureExtractor-<ver>-setup.exe`` and its ``….exe.sha256`` asset.
* ``download()`` writes the installer into the app's own folder %LOCALAPPDATA%\\Signature Extractor\\updates
  (``.part`` first, then renamed), with progress, cancel and a size limit; only https addresses on GitHub's
  download hosts are opened, redirects included (remark 138); ``expected_sha256()`` reads the sum from the .sha256 asset, or from the release notes;
  ``verify()`` compares it with the downloaded file.  A file whose sum does not match is deleted.
* ``check_signature()`` (remark 129) checks the Ed25519 signature (``….exe.sig``) with the key built into the
  app.  The signature is mandatory (remark 140): a missing, unreadable or non-matching ``.sig`` deletes the
  file and the update is not installed.
* ``due()`` — the silent check on start-up runs at most once a day.

Network access goes through ``fetch`` / ``open_stream`` so tests can replace it (local http.server)."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

from core import signing  # noqa: E402  remark 129: Ed25519 signature of the installer
from core.version import API_LATEST, REPO_URL  # noqa: E402  remark 118 (A13): the repository is written in core/version.py

API_ENV = "SE_UPDATE_API"         # stage 6 (D7): «…/repos/<owner>/<test-repo>/releases/latest» for testing updates


# remark 93: quotes, spaces and invisible characters that come with a copied value (cmd «set X="…"», chat
# quotes, zero-width spaces, BOM, NBSP) are cut off the ends of SE_UPDATE_API
_TRIM = " \t\r\n\"'`\u00a0\u00ab\u00bb\u2018\u2019\u201a\u201c\u201d\u201e\u200b\u200c\u200d\u2060\ufeff"


def clean_url(value: str) -> str:
    return str(value or "").strip(_TRIM)


def api_url() -> str:
    """``releases/latest`` of the project; the environment variable SE_UPDATE_API replaces it (update tests
    against a separate test repository, the published releases are not touched).  Remark 150: only an https
    address is accepted (plain http only for a local test server on this computer: localhost / 127.0.0.1 / ::1);
    anything else is ignored with a warning in the log (remark 93)."""
    raw = os.environ.get(API_ENV)
    if raw is None or not raw.strip(_TRIM):
        return API_LATEST
    v = clean_url(raw)
    if not any(c.isspace() for c in v) and (v.startswith("https://") or _local_http(v)):
        return v
    log.warning("%s ignored (not an https address): %r; using %s", API_ENV, raw, API_LATEST)
    return API_LATEST


def _local_http(url: str) -> bool:
    """Remark 150: http:// to this computer only (the update tests run a local server)."""
    try:
        p = urlsplit(url)
    except ValueError:
        log.debug("_local_http: bad address %r", url, exc_info=True)
        return False
    return p.scheme == "http" and (p.hostname or "").lower() in ("localhost", "127.0.0.1", "::1")


def is_latest_endpoint(url: str) -> bool:
    return str(url or "").rstrip("/").endswith("/releases/latest")


def describe_error(exc: BaseException) -> str:
    """Remark 93: one line for the log — error class, HTTP code, rate limit and its reset time."""
    parts = [type(exc).__name__]
    if isinstance(exc, urllib.error.HTTPError):
        parts.append(f"HTTP {exc.code} {exc.reason}")
        hdrs = exc.headers or {}
        remaining, reset = hdrs.get("X-RateLimit-Remaining"), hdrs.get("X-RateLimit-Reset")
        if exc.code in (403, 429) and (remaining is not None or reset):
            when = "?"
            try:
                when = _dt.datetime.fromtimestamp(int(reset)).astimezone().isoformat(timespec="seconds")
            except (TypeError, ValueError, OverflowError, OSError):
                log.debug("describe_error: bad X-RateLimit-Reset %r", reset, exc_info=True)
            parts.append(f"rate limit (remaining {remaining}), resets {when}")
    else:
        reason = getattr(exc, "reason", None)
        parts.append(str(reason if reason is not None else exc))
    return ", ".join(p for p in parts if p)


USER_AGENT = "signature-extractor-updater"
TIMEOUT = 8.0
CHUNK = 64 * 1024
_HEX64 = re.compile(r"\b([0-9a-fA-F]{64})\b")

# remark 138: release assets are only downloaded from GitHub (the asset link on github.com redirects to a
# signed URL on one of the githubusercontent download hosts), over https, and not larger than these limits
ASSET_HOSTS = frozenset({"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"})
MAX_INSTALLER_BYTES = 300 * 1024 * 1024     # the 1.0.2 installer is ~48 MB
MAX_SMALL_ASSET_BYTES = 64 * 1024           # .sha256 / .sig text files


class DownloadCancelled(Exception):
    pass


class DownloadFailed(Exception):
    """Network error while downloading (shown as «Не удалось скачать обновление»)."""


def parse_version(v: str) -> Tuple[int, ...]:
    """«v1.10» → (1, 10); junk parts count as 0; an empty or wrong tag → ()."""
    v = str(v or "").strip().lstrip("vV")
    if not re.match(r"^\d", v):
        return ()
    out = []
    for p in v.split("."):
        m = re.match(r"\d+", p)
        out.append(int(m.group(0)) if m else 0)
    while len(out) > 1 and out[-1] == 0:
        out.pop()
    return tuple(out)


def is_newer(tag: str, current: str) -> bool:
    new = parse_version(tag)
    return bool(new) and new > parse_version(current)


@dataclass
class Release:
    version: str                      # «1.1» (tag without «v»)
    installer_url: Optional[str]
    installer_name: Optional[str]
    sha_url: Optional[str]
    notes: str = ""
    page_url: str = ""                # remark 124: the release page («Все изменения на GitHub»)
    sig_url: Optional[str] = None     # remark 129: ``….exe.sig`` (Ed25519 signature), if the release has one

    @property
    def page(self) -> str:
        """``html_url`` from the API; without it the tag page of the main repository."""
        return self.page_url or f"{REPO_URL}/releases/tag/v{self.version}"


@dataclass
class CheckResult:
    status: str                       # "new" | "latest" | "offline"
    release: Optional[Release] = None


def fetch(url: str, timeout: float = TIMEOUT) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def asset_url_ok(url: str) -> bool:
    """Remark 138: https on one of :data:`ASSET_HOSTS` (no user info, default port)."""
    try:
        p = urlsplit(str(url or ""))
        port = p.port
    except ValueError:
        log.debug("asset_url_ok: bad address %r", url, exc_info=True)
        return False
    return (p.scheme == "https" and (p.hostname or "").lower() in ASSET_HOSTS and not p.username
            and port in (None, 443))


class _AssetRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to another allowed download address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not asset_url_ok(newurl):
            raise urllib.error.URLError(f"redirect to a download address that is not allowed: {urlsplit(newurl).hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_ASSET_OPENER = urllib.request.build_opener(_AssetRedirects)


def open_stream(url: str, timeout: float = TIMEOUT):
    """The installer download (remark 138: GitHub download hosts only, also after redirects)."""
    if not asset_url_ok(url):
        raise DownloadFailed(f"not a GitHub download address: {url!r}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return _ASSET_OPENER.open(req, timeout=timeout)


def fetch_asset(url: str, timeout: float = TIMEOUT, limit: int = MAX_SMALL_ASSET_BYTES) -> bytes:
    """A small release asset (.sha256 / .sig): the same address check, at most ``limit`` bytes."""
    with open_stream(url, timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise DownloadFailed(f"asset larger than {limit} bytes: {url!r}")
    return data


def parse_release(data: dict) -> Release:
    ver = str(data.get("tag_name") or "").strip().lstrip("vV")
    want = f"SignatureExtractor-{ver}-setup.exe"
    inst = sha = sig = None
    for a in data.get("assets") or []:
        name = str(a.get("name") or "")
        url = a.get("browser_download_url")
        if name.lower() == want.lower():
            inst = (name, url)
        elif name.lower() == (want + ".sha256").lower():
            sha = url
        elif name.lower() == (want + signing.SIG_SUFFIX).lower():
            sig = url
    page = str(data.get("html_url") or "").strip()
    if not page.startswith("https://"):
        page = ""
    return Release(ver, inst[1] if inst else None, inst[0] if inst else None, sha, str(data.get("body") or ""), page,
                   sig)


def check_latest(current: str, api_url: str = API_LATEST, fetcher: Callable[[str], bytes] = None) -> CheckResult:
    """Never raises: no network / bad answer → «offline».  Remark 93: HTTP 404 from ``releases/latest``
    (the repository has no release yet) means there is nothing newer → «latest»; every failure is written to
    the log as a WARNING with the address, the error class and the HTTP code."""
    fetcher = fetcher or fetch
    try:
        data = json.loads(fetcher(api_url).decode("utf-8"))
        rel = parse_release(data)
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and is_latest_endpoint(api_url):
            log.warning("update check %s: HTTP 404 — no published release yet, treated as up to date", api_url)
            return CheckResult("latest")
        log.warning("update check %s failed: %s", api_url, describe_error(exc))
        log.debug("check_latest: HTTPError caught", exc_info=True)
        return CheckResult("offline")
    except Exception as exc:
        log.warning("update check %s failed: %s", api_url, describe_error(exc))
        log.debug("check_latest: Exception caught", exc_info=True)   # remark 81
        return CheckResult("offline")
    if is_newer(rel.version, current):
        return CheckResult("new", rel)
    return CheckResult("latest", rel)


def sha_from_text(text: str) -> Optional[str]:
    m = _HEX64.search(text or "")
    return m.group(1).lower() if m else None


def expected_sha256(rel: Release, fetcher: Callable[[str], bytes] = None) -> Optional[str]:
    """From the ``.sha256`` asset («<hash>  <file>»); if it is missing or unreadable — from the notes."""
    fetcher = fetcher or fetch_asset
    if rel.sha_url:
        try:
            s = sha_from_text(fetcher(rel.sha_url).decode("utf-8", "replace"))
            if s:
                return s
        except Exception:
            log.warning("expected_sha256: Exception caught", exc_info=True)   # remark 81
    return sha_from_text(rel.notes)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _update_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base) if base else Path(tempfile.gettempdir())
    return root / "Signature Extractor" / "updates"


def update_dir() -> Path:
    """Remark 138: the app's own per-user folder (%LOCALAPPDATA%\\Signature Extractor\\updates), not the shared
    temp folder, so nothing else replaces the installer between the checks and its start."""
    d = _update_path()
    d.mkdir(parents=True, exist_ok=True)
    return d


INSTALLER_FILE_RE = re.compile(r"^SignatureExtractor-(.+?)-setup\.exe(\..*)?$", re.IGNORECASE)


def clear_installed(current: str, dest_dir: Optional[Path] = None) -> List[Path]:
    """Remark 185: at start-up, downloaded installers (and their ``.part`` / ``.sha256`` / ``.sig`` files) of a
    version not newer than the running one are deleted — the update has been installed (or is older).  A newer
    file stays (the update was not installed yet).  Returns the deleted files; the folder is not created."""
    d = Path(dest_dir) if dest_dir else _update_path()
    cur = parse_version(current)
    removed: List[Path] = []
    if not cur or not d.is_dir():
        return removed
    try:
        names = list(d.iterdir())
    except OSError:
        log.debug("clear_installed: OSError caught", exc_info=True)   # remark 81
        return removed
    for p in names:
        m = INSTALLER_FILE_RE.match(p.name)
        if not m or not p.is_file():
            continue
        v = parse_version(m.group(1))
        if v and cur >= v:
            _rm(p)
            if not p.exists():
                removed.append(p)
    if removed:
        log.info("removed %d old update file(s) from %s", len(removed), d)
    return removed


def _clear_old(dest_dir: Path) -> None:
    """Earlier downloads (installers already run, broken ``.part`` files) are removed before a new one."""
    for p in list(dest_dir.glob("SignatureExtractor-*-setup.exe*")):
        _rm(p)


def download(rel: Release, dest_dir: Optional[Path] = None, progress: Callable[[int, int], None] = None,
             cancel: Optional[threading.Event] = None, opener=None) -> Path:
    """Download the installer.  Raises DownloadCancelled / DownloadFailed; partial files are removed."""
    if not rel.installer_url:
        raise DownloadFailed("no installer asset")
    opener = opener or open_stream
    dest_dir = Path(dest_dir) if dest_dir else update_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / (rel.installer_name or f"SignatureExtractor-{rel.version}-setup.exe")
    part = final.with_name(final.name + ".part")
    _clear_old(dest_dir)
    try:
        with opener(rel.installer_url) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0) if getattr(r, "headers", None) else 0
            if total > MAX_INSTALLER_BYTES:
                raise DownloadFailed(f"installer too large: {total} bytes")
            done = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled()
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if done > MAX_INSTALLER_BYTES:
                    raise DownloadFailed(f"installer larger than {MAX_INSTALLER_BYTES} bytes")
                if progress:
                    progress(done, total)
        if total and done < total:
            raise DownloadFailed("connection closed early")
        if final.exists():
            final.unlink()
        os.replace(part, final)
        return final
    except DownloadCancelled:
        _rm(part)
        raise
    except DownloadFailed:
        _rm(part)
        raise
    except Exception as exc:
        _rm(part)
        raise DownloadFailed(str(exc)) from exc


def verify(path: Path, expected: Optional[str]) -> bool:
    """True when the file's SHA-256 equals ``expected``.  On a mismatch (or no sum) the file is deleted."""
    ok = bool(expected) and path.exists() and file_sha256(path) == expected.lower()
    if not ok:
        _rm(path)
    return ok


# remark 129: results of check_signature
SIG_OK = "ok"                 # signed with the key of the app
SIG_BAD = "bad"               # no .sig asset, a .sig that cannot be read or does not match, no key: never install
SIG_INSTALL = frozenset({SIG_OK})   # remark 140: the signature is mandatory, no transition any more


def check_signature(rel: Release, path: Path, fetcher: Callable[[str], bytes] = None,
                    key: Optional[bytes] = None) -> str:
    """Remark 129: the Ed25519 signature of the downloaded installer (after the SHA-256 check).
    Remark 145: the signature covers the version too; it must be the version of ``rel``.
    Remark 140: the signature is mandatory.  A release without a ``.sig`` asset, a ``.sig`` that cannot be
    downloaded or read, a signature that does not match, or an app without a valid key all give ``SIG_BAD``,
    and the file is deleted (see docs/RELEASING.md)."""
    key = key if key is not None else signing.embedded_key()
    fetcher = fetcher or fetch_asset
    try:
        if key is None:
            raise signing.SignatureError("the app has no valid public key")
        if not rel.sig_url:
            raise signing.SignatureError(f"release {rel.version} has no {signing.SIG_SUFFIX} asset")
        text = fetcher(rel.sig_url).decode("ascii", "replace")
        sig = signing.parse_signature(text)
        if signing.signed_version(text) != rel.version:           # remark 145: the version is signed too
            raise signing.SignatureError(f"the .sig is for version {signing.signed_version(text)!r}, "
                                         f"the release is {rel.version!r}")
        ok = signing.verify(key, signing.UpdatePayload(rel.version, path), sig)
    except Exception:
        log.warning("update signature of %s missing or could not be read", rel.version, exc_info=True)
        ok = False
    if ok:
        log.info("update signature of %s verified", rel.version)
        return SIG_OK
    log.warning("update signature of %s not verified: the installer is deleted", rel.version)
    _rm(path)
    return SIG_BAD


def _rm(p: Path) -> None:
    try:
        Path(p).unlink()
    except OSError:
        log.debug("_rm: OSError caught", exc_info=True)   # remark 81


# ------------------------------------------------------------------ once a day
def due(last: Optional[str], now: Optional[_dt.datetime] = None, hours: float = 24.0) -> bool:
    """``last`` = ISO time of the previous silent check (settings «last_update_check»)."""
    now = now or _dt.datetime.now()
    if not last:
        return True
    try:
        prev = _dt.datetime.fromisoformat(str(last))
    except ValueError:
        log.debug("due: ValueError caught", exc_info=True)   # remark 81
        return True
    if prev > now:               # clock moved back
        return True
    return (now - prev).total_seconds() >= hours * 3600


def now_iso(now: Optional[_dt.datetime] = None) -> str:
    return (now or _dt.datetime.now()).replace(microsecond=0).isoformat()
