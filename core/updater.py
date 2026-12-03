"""Updates through GitHub Releases (stage 5, no Tk).

* ``check_latest()`` asks ``releases/latest``, compares the tag with the running version and finds the
  installer ``SignatureExtractor-<ver>-setup.exe`` and its ``….exe.sha256`` asset.
* ``download()`` writes the installer into the temp folder (``.part`` first, then renamed), with progress
  and cancel; ``expected_sha256()`` reads the sum from the .sha256 asset, or from the release notes;
  ``verify()`` compares it with the downloaded file.  A file whose sum does not match is deleted.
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
from typing import Callable, Optional, Tuple

log = logging.getLogger(__name__)

from core.version import API_LATEST, REPO_URL  # noqa: E402  remark 118 (A13): the repository is written in core/version.py

API_ENV = "SE_UPDATE_API"         # stage 6 (D7): «…/repos/<owner>/<test-repo>/releases/latest» for testing updates


# remark 93: quotes, spaces and invisible characters that come with a copied value (cmd «set X="…"», chat
# quotes, zero-width spaces, BOM, NBSP) are cut off the ends of SE_UPDATE_API
_TRIM = " \t\r\n\"'`\u00a0\u00ab\u00bb\u2018\u2019\u201a\u201c\u201d\u201e\u200b\u200c\u200d\u2060\ufeff"


def clean_url(value: str) -> str:
    return str(value or "").strip(_TRIM)


def api_url() -> str:
    """``releases/latest`` of the project; the environment variable SE_UPDATE_API replaces it (update tests
    against a separate test repository, the published releases are not touched).  A value that is not an
    http(s) address is ignored with a warning in the log (remark 93)."""
    raw = os.environ.get(API_ENV)
    if raw is None or not raw.strip(_TRIM):
        return API_LATEST
    v = clean_url(raw)
    if v.startswith(("https://", "http://")) and not any(c.isspace() for c in v):
        return v
    log.warning("%s ignored (not an http(s) address): %r; using %s", API_ENV, raw, API_LATEST)
    return API_LATEST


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


def open_stream(url: str, timeout: float = TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)


def parse_release(data: dict) -> Release:
    ver = str(data.get("tag_name") or "").strip().lstrip("vV")
    want = f"SignatureExtractor-{ver}-setup.exe"
    inst = sha = None
    for a in data.get("assets") or []:
        name = str(a.get("name") or "")
        url = a.get("browser_download_url")
        if name.lower() == want.lower():
            inst = (name, url)
        elif name.lower() == (want + ".sha256").lower():
            sha = url
    page = str(data.get("html_url") or "").strip()
    if not page.startswith("https://"):
        page = ""
    return Release(ver, inst[1] if inst else None, inst[0] if inst else None, sha, str(data.get("body") or ""), page)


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
    fetcher = fetcher or fetch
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


def update_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "SignatureExtractor-update"
    d.mkdir(parents=True, exist_ok=True)
    return d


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
    try:
        with opener(rel.installer_url) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0) if getattr(r, "headers", None) else 0
            done = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled()
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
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
