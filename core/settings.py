"""Settings file: %APPDATA%\\Signature Extractor\\settings.json (JSON, atomic write).

The installer never touches this file; the uninstaller removes it only when «Удалить настройки» is ticked
(remark 122).  A missing file is replaced by defaults.  Remark 128: a file that can't be read (locked by an
antivirus or a sync client) is retried and, if it still can't be read, never overwritten in this session; a file
that is really damaged is kept as ``settings.broken-<date>.json`` next to it before the defaults are written
(``reset_notice`` = that copy, the UI tells the user once); broken entries of the own colours / sizes lists are
skipped and the rest of the file is kept.  ``name_template`` = None means «language default» («подпись_{имя}» / ``signature_{name}``);
``save_folder`` = None is replaced at the start by «Documents\\Подписи» / «Documents\\Signatures» in the language of
that launch and then stays (remark 83).

Remark 144: several windows of the program may be open at once.  Each window writes only the keys it changed
since its last read or write: under a short lock file (``settings.lock``) the file is read again, the changed
keys are put into it and the result is written.  So a colour added in one window is not lost when another
window saves its window size.  Loading, migrations and «Сбросить» write the whole file.
"""
from __future__ import annotations

import copy
import json
import locale
import logging
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core import export as ex

log = logging.getLogger(__name__)

APP_DIR_NAME = "Signature Extractor"


def get_app_data_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    target = base / APP_DIR_NAME
    target.mkdir(parents=True, exist_ok=True)
    return target


CSIDL_PERSONAL = 5      # «Documents» for SHGetFolderPathW (remark 118, audit A12: a constant, not a comment)


def documents_dir() -> Path:
    """User «Documents» folder (Known Folder on Windows, ~/Documents elsewhere)."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_PERSONAL, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            log.debug("SHGetFolderPathW failed", exc_info=True)
    return Path.home() / "Documents"


DEFAULT_SETTINGS: Dict[str, Any] = {
    "theme": "system",            # system | light | dark
    "language": "system",         # system | ru | en
    "default_formats": ["PNG", "DXF"],
    "default_size": "15x5",
    "crop_margin_mm": 0.1,        # «Поле рамки», every size mode (remark 7; remark 154: 0.5 → 0.1)
    "dxf_line_mm": 0.18,          # DXF centreline thickness (remark 9)
    "svg_mode": "original",       # SVG thickness: original (filled outline) | stroke (remark 22)
    "svg_line_mm": 0.18,          # SVG «Заданная толщина», separate from DXF
    "default_color": "bright_blue",   # remark 126 (was "blue"); == core.export.DEFAULT_COLOR_KEY
    "png_resolution": 1200,       # remark 36: 300 | 600 | 1200 (150 removed)
    "save_folder": None,          # fixed at the first launch: Documents\<export.default_folder> (remark 83)
    "name_template": None,        # None = settings.name_template.value of the UI language
    "if_exists": "ask",           # add_number | replace | ask — remark 43: «Спрашивать» by default
    "check_updates": True,
    "last_update_check": None,    # stage 5: ISO time of the last silent check / «Позже» (once a day)
    "custom_sizes": [],
    "custom_colors": [],
    "window": None,               # remark 92: {"w", "h", "maximized"} — normal client size in logical px
    "last_export": {},            # formats, size, custom_w/h, png_dpi, color, svg_mode … — this run only (remark 163)
    "settings_version": 5,
}
SETTINGS_VERSION = 5               # v5 (remark 154): the saved old default margin 0.5 mm becomes 0.1 once
# v4 (remark 126): the saved default colour «Синий» becomes «Яркий синий» once
OLD_MARGIN_DEFAULT = 2.0          # v1 default; v2 makes 0.5 mm the default in every mode
OLD_MARGIN_DEFAULT_V4 = 0.5       # v2…v4 default; v5 (remark 154) makes 0.1 mm the default
PNG_DPI_VALUES = (300, 600, 1200)

# Remark 163: kept in memory for this run only (between photos and batches) — never read from or written to
# the file; a new launch starts screen 3 from the Settings defaults.  An old file's "last_export" is dropped.
SESSION_ONLY = ("last_export",)

# An export default changed in Settings resets the remembered last-export value (stage 3 decision).
LAST_EXPORT_LINKS: Dict[str, tuple] = {
    "default_formats": ("formats",),
    "default_size": ("size", "custom_w", "custom_h"),
    "png_resolution": ("png_dpi",),
    "default_color": ("color",),
    "svg_mode": ("svg_mode",),      # remark 29: Settings › Default formats › SVG thickness
    "svg_line_mm": ("svg_line_mm",),  # remark 32: Settings › «Толщина SVG» › «Толщина линии»
    "dxf_line_mm": ("dxf_line_mm",),  # remark 50: Settings › «Толщина DXF»
    "crop_margin_mm": ("margin_mm",),  # remark 164: Settings › «Поле рамки»
}


def read_installer_language(argv: List[str]) -> Optional[str]:
    """Only the launch argument ``--installer-language ru|en`` (no file, no environment variable)."""
    for i, arg in enumerate(argv):
        val = None
        if arg == "--installer-language" and i + 1 < len(argv):
            val = argv[i + 1]
        elif arg.startswith("--installer-language="):
            val = arg.split("=", 1)[1]
        if val is not None:
            val = val.strip().lower()
            return val if val in ("ru", "en") else None
    return None


def resolve_system_language() -> str:
    """Windows UI language -> ru / en (anything else -> en).  Test hook (remark 146): ``SE_SYSTEM_LANGUAGE``
    = ru / en stands for the system language (the Windows CI runner is English)."""
    forced = os.environ.get("SE_SYSTEM_LANGUAGE", "").strip().lower()
    if forced in ("ru", "en"):
        return forced
    try:
        if sys.platform.startswith("win"):
            import ctypes

            lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "ru" if (lid & 0x3FF) == 0x19 else "en"
        lang = os.environ.get("LANG") or locale.getlocale()[0] or ""
        return "ru" if lang and lang.lower().startswith("ru") else "en"
    except Exception:
        log.debug("resolve_system_language: Exception caught", exc_info=True)   # remark 81
        return "en"


# remark 100 (audit B2): what each setting may hold; the default is in DEFAULT_SETTINGS, keys not listed here
# take the type of their default.  ("text") str or None, ("dict") dict or None, ("choice", values),
# ("number", low, high) int / float in range, ("dpi", values), ("formats", values) a list of them, ("int",).
SETTINGS_SCHEMA: Dict[str, tuple] = {
    "save_folder": ("text",),
    "name_template": ("text",),
    "last_update_check": ("text",),
    "window": ("dict",),
    "theme": ("choice", ("system", "light", "dark")),
    "language": ("choice", ("system", "ru", "en")),
    "if_exists": ("choice", ("add_number", "replace", "ask")),
    "png_resolution": ("dpi", PNG_DPI_VALUES),
    "default_formats": ("formats", ("PNG", "SVG", "DXF")),
    "crop_margin_mm": ("number", 0, 100),
    "svg_mode": ("choice", ("original", "stroke")),
    "dxf_line_mm": ("number", 0.01, 5),
    "svg_line_mm": ("number", 0.01, 5),
    "settings_version": ("int",),
}


def _valid(key: str, value: Any) -> bool:
    rule = SETTINGS_SCHEMA.get(key)
    if rule is None:
        return isinstance(value, type(DEFAULT_SETTINGS[key]))
    kind = rule[0]
    flag = isinstance(value, bool)
    if kind == "text":
        return value is None or isinstance(value, str)
    if kind == "dict":
        return value is None or isinstance(value, dict)
    if kind == "choice":
        return value in rule[1]
    if kind == "dpi":
        return value in rule[1] and not flag
    if kind == "formats":
        return isinstance(value, list) and all(v in rule[1] for v in value)
    if kind == "number":
        return isinstance(value, (int, float)) and not flag and rule[1] <= value <= rule[2]
    return isinstance(value, int) and not flag      # "int"


_HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")


def _item_id_ok(v: Any) -> bool:
    return (isinstance(v, str) and v != "") or (isinstance(v, int) and not isinstance(v, bool))


def _number_ok(v: Any, low: float, high: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and low < v <= high


def valid_custom_color(c: Any) -> bool:
    """Remark 128: an own colour entry ``{"id", "name", "hex"}`` (export_page.add_color)."""
    return (isinstance(c, dict) and _item_id_ok(c.get("id")) and isinstance(c.get("hex"), str)
            and bool(_HEX_COLOR.fullmatch(c["hex"])) and isinstance(c.get("name", ""), str))


def valid_custom_size(s: Any) -> bool:
    """Remark 128: an own size entry ``{"id", "name", "w_mm", "h_mm"}`` (export_page.save_template)."""
    return (isinstance(s, dict) and _item_id_ok(s.get("id")) and _number_ok(s.get("w_mm"), 0, 10000)
            and _number_ok(s.get("h_mm"), 0, 10000) and isinstance(s.get("name", ""), str))


LIST_ITEM_RULES = {"custom_colors": valid_custom_color, "custom_sizes": valid_custom_size}
READ_ATTEMPTS = 4                   # remark 128: a locked file is read again (antivirus / OneDrive)
READ_RETRY_S = 0.25
LOCK_NAME = "settings.lock"         # remark 144: one window writes at a time
LOCK_WAIT_S = 2.0
LOCK_STALE_S = 10.0                 # a lock file left by a crashed window is ignored after this
SAVE_DEBOUNCE_MS = 300              # remark 192: a burst of changes (arrow repeats) is written once


class SettingsManager:
    def __init__(self, argv: Optional[List[str]] = None):
        self.path = get_app_data_dir() / "settings.json"
        self.data: Dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self.first_run = False          # test hook (remark 108): no settings.json before this start
        self.reset_notice: Optional[Path] = None   # remark 128: copy of a damaged file (the UI tells the user)
        self.read_failed = False        # remark 128: the file exists but couldn't be read — never overwrite it
        self._full_save = True          # remark 144: loading and migrations write the whole file
        self._defer = None              # remark 192: (after, after_cancel) of the window; None = write at once
        self._pending = None
        self._load(list(argv) if argv is not None else sys.argv[1:])
        self._full_save = False
        self._base: Dict[str, Any] = copy.deepcopy(self.data)   # remark 144: values as last read / written

    def _read_text(self) -> Optional[str]:
        """The file's text; ``None`` if it still can't be read after :data:`READ_ATTEMPTS` tries."""
        for attempt in range(READ_ATTEMPTS):
            try:
                return self.path.read_bytes().decode("utf-8-sig")
            except UnicodeDecodeError:
                raise
            except OSError:
                log.warning("settings file can't be read (attempt %d of %d)", attempt + 1, READ_ATTEMPTS,
                            exc_info=attempt == READ_ATTEMPTS - 1)
                if attempt < READ_ATTEMPTS - 1:
                    time.sleep(READ_RETRY_S)
        return None

    def _keep_broken_copy(self) -> Optional[Path]:
        """Remark 128: ``settings.broken-YYYY-MM-DD_HHMMSS.json`` next to the file (a number is added if taken)."""
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        for n in range(100):
            dst = self.path.with_name(f"settings.broken-{stamp}{'' if n == 0 else f'-{n}'}.json")
            if not dst.exists():
                try:
                    shutil.copy2(self.path, dst)
                    return dst
                except OSError:
                    log.exception("cannot keep a copy of the damaged settings file")
                    return None
        return None

    def _load(self, argv: List[str]) -> None:
        if not self.path.exists():
            self.first_run = True
            lang = read_installer_language(argv)
            if lang:
                self.data["language"] = lang
            self._safe_save()
            return
        try:
            text = self._read_text()
        except UnicodeDecodeError:
            log.warning("settings file is not UTF-8 text", exc_info=True)
            text = ""                   # damaged
        if text is None:                # locked / unreadable: defaults for this session, the file stays as it is
            self.read_failed = True
            log.warning("settings file can't be read; defaults are used and the file is not overwritten")
            return
        try:
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("settings root is not an object")
            for k in DEFAULT_SETTINGS:
                if k in SESSION_ONLY:
                    continue
                if k in parsed and _valid(k, parsed[k]):
                    self.data[k] = parsed[k]
            dropped = self._drop_broken_items()
            ver = parsed.get("settings_version")
            if not isinstance(ver, int) or ver < SETTINGS_VERSION:
                ver = ver if isinstance(ver, int) else 1
                # v1 saved every default, so 2.0 there is the old default, not a user choice
                if ver < 2 and parsed.get("crop_margin_mm") == OLD_MARGIN_DEFAULT:
                    self.data["crop_margin_mm"] = DEFAULT_SETTINGS["crop_margin_mm"]
                if ver < 3:
                    self._migrate_png_dpi(parsed)
                if ver < 4:
                    self._migrate_default_color(parsed)
                if ver < 5:
                    self._migrate_margin(parsed)
                self.data["settings_version"] = SETTINGS_VERSION
                self._safe_save()
            elif dropped or any(k in parsed for k in SESSION_ONLY):
                self._safe_save()           # remark 163: an old "last_export" leaves the file
        except Exception:
            log.warning("settings file damaged, defaults restored", exc_info=True)
            self.reset_notice = self._keep_broken_copy()
            self.data = copy.deepcopy(DEFAULT_SETTINGS)
            self._safe_save()

    def _drop_broken_items(self) -> int:
        """Remark 128: entries of the own colours / sizes lists that are not valid are skipped (logged)."""
        dropped = 0
        for key, ok in LIST_ITEM_RULES.items():
            items = self.data.get(key)
            if not isinstance(items, list):
                continue
            good = [it for it in items if ok(it)]
            if len(good) != len(items):
                log.warning("settings: %d broken %s entries skipped", len(items) - len(good), key)
                dropped += len(items) - len(good)
                self.data[key] = good
        return dropped

    def _migrate_png_dpi(self, parsed: Dict[str, Any]) -> None:
        """Remark 36 (once, v2 → v3): only the no-longer-offered 150 DPI becomes 300 (Settings and the
        remembered last export).  Any other saved DPI — 600 included — is the user's choice and stays
        (user decision 2026-11-17: an auto-saved old default can't be told from a deliberate 600, so 600 is
        never migrated).  A missing value keeps the new default 1200."""
        if parsed.get("png_resolution") == 150:
            self.data["png_resolution"] = 300       # (a saved last_export is not read since remark 163)

    def _migrate_margin(self, parsed: Dict[str, Any]) -> None:
        """Remark 154 (once, v4 → v5): «Поле рамки» 0.5 mm — the old default every earlier version saved —
        becomes the new default 0.1.  Any other value is the user's choice and stays; settings_version 5 is
        saved at once (the whole file, remark 144), so a user who sets 0.5 again later keeps it."""
        if parsed.get("crop_margin_mm") == OLD_MARGIN_DEFAULT_V4:
            self.data["crop_margin_mm"] = DEFAULT_SETTINGS["crop_margin_mm"]

    def _migrate_default_color(self, parsed: Dict[str, Any]) -> None:
        """Remark 126 (once, v3 → v4): the default colour «Синий» ("blue", the old default every earlier version
        saved) becomes «Яркий синий» ("bright_blue").  The remembered last-export colour «Синий» follows it, so
        screen 3 opens with the new default too.  Own colours and any other choice stay; settings_version 4 is
        saved at once, so a user who picks «Синий» again later keeps it."""
        if parsed.get("default_color") != "blue":
            return
        self.data["default_color"] = "bright_blue"     # (a saved last_export is not read since remark 163)

    def defer_saves(self, after: Callable, after_cancel: Callable) -> None:
        """Remark 192: from now on a change is written :data:`SAVE_DEBOUNCE_MS` after the last one (Tk's
        ``after`` / ``after_cancel`` of the window), not at once; :meth:`flush` writes a pending change now
        (the app calls it when it closes).  A reset still writes at once."""
        self._defer = (after, after_cancel)

    @property
    def save_pending(self) -> bool:
        return self._pending is not None

    def flush(self) -> None:
        """Remark 192: write a change that is still waiting for its debounce."""
        if self._pending is None:
            return
        self._cancel_pending()
        self._save_now()

    def _cancel_pending(self) -> None:
        pending, self._pending = self._pending, None
        if pending is not None and self._defer is not None:
            try:
                self._defer[1](pending)
            except Exception:
                log.debug("settings: cancelling the delayed save failed", exc_info=True)

    def _deferred_save(self) -> None:
        self._pending = None
        self._save_now()

    def _safe_save(self) -> None:
        if self._defer is not None and not self._full_save:
            self._cancel_pending()
            try:
                self._pending = self._defer[0](SAVE_DEBOUNCE_MS, self._deferred_save)
                return
            except Exception:           # the window is gone: write at once
                log.debug("settings: delayed save not possible, writing now", exc_info=True)
                self._pending = None
        self._cancel_pending()
        self._save_now()

    def _save_now(self) -> None:
        if self.read_failed:            # remark 128: the existing file couldn't be read, so it is not replaced
            log.info("settings not saved: the settings file couldn't be read at start")
            return
        try:
            self.save()
        except OSError:
            log.exception("cannot write settings")

    def save(self) -> None:
        """Remark 144: write the keys this window changed into the file as it is now (see the module doc)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self._lock()
        try:
            out = self.data if getattr(self, "_full_save", True) else self._merged()
            self._write(out)
            if hasattr(self, "_base"):
                self._base = copy.deepcopy(self.data)
        finally:
            self._unlock(lock)

    def changed_keys(self) -> List[str]:
        """Remark 144: keys whose value differs from the last read / write of this window."""
        base = getattr(self, "_base", {})
        return [k for k, v in self.data.items() if k not in base or base[k] != v]

    def _merged(self) -> Dict[str, Any]:
        """The file as it is now (valid keys only, unknown keys kept) with this window's changes on top.
        If the file can't be read, this window's data is written as it is."""
        try:
            disk = json.loads(self.path.read_bytes().decode("utf-8-sig"))
            if not isinstance(disk, dict):
                raise ValueError("settings root is not an object")
        except FileNotFoundError:
            log.debug("settings: no file yet, this window's settings are written")   # remark 81
            return self.data
        except (OSError, ValueError):
            log.warning("settings: the file couldn't be read before saving; this window's settings are written",
                        exc_info=True)
            return self.data
        out = {k: v for k, v in disk.items() if k not in DEFAULT_SETTINGS}
        changed = set(self.changed_keys())
        for k, v in self.data.items():
            if k not in changed and k in disk and _valid(k, disk[k]):
                out[k] = disk[k]
            else:
                out[k] = v
        return out

    def _lock(self) -> Optional[Path]:
        """Remark 144: create ``settings.lock`` (wait up to :data:`LOCK_WAIT_S`; a stale one is removed).
        Returns its path, or None if it couldn't be taken (the save goes on without it)."""
        lock = self.path.with_name(LOCK_NAME)
        end = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return lock
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > LOCK_STALE_S:
                        log.warning("settings: removing a stale %s", LOCK_NAME)
                        lock.unlink()
                        continue
                except OSError:
                    log.debug("settings: lock check failed", exc_info=True)
                if time.monotonic() > end:
                    log.warning("settings: %s is held by another window; saving without it", LOCK_NAME)
                    return None
                time.sleep(0.02)
            except OSError:
                log.warning("settings: cannot create %s; saving without it", LOCK_NAME, exc_info=True)
                return None

    @staticmethod
    def _unlock(lock: Optional[Path]) -> None:
        if lock is None:
            return
        try:
            lock.unlink()
        except OSError:
            log.warning("settings: cannot remove %s", lock, exc_info=True)

    def _write(self, data: Dict[str, Any]) -> None:
        data = {k: v for k, v in data.items() if k not in SESSION_ONLY}     # remark 163
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix="settings_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                log.debug("SettingsManager.save: OSError caught", exc_info=True)   # remark 81
            raise

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value
        if key not in SESSION_ONLY:         # remark 163: screen-3 memory is not written
            self._safe_save()

    def set_export_default(self, key: str, value: Any) -> None:
        """Set an export default from Settings and forget the remembered last-export value for it."""
        self.data[key] = value
        last = dict(self.data.get("last_export") or {})
        for field in LAST_EXPORT_LINKS.get(key, ()):
            last.pop(field, None)
        self.data["last_export"] = last
        self._safe_save()

    def delete_custom_color(self, key: str) -> str:
        """Stage 5: one action for screen 3 and Settings — remove an own colour; a deleted default
        colour gives «Яркий синий» back (remark 126); a remembered last-export colour is forgotten.  Returns the default."""
        cid = key[len(ex.CUSTOM_COLOR_PREFIX):] if key.startswith(ex.CUSTOM_COLOR_PREFIX) else key
        left, new_default = ex.remove_custom_color(list(self.data.get("custom_colors") or []), cid,
                                                   self.data.get("default_color", ex.DEFAULT_COLOR_KEY))
        self.data["custom_colors"] = left
        self.data["default_color"] = new_default
        last = dict(self.data.get("last_export") or {})
        if last.get("color") == ex.CUSTOM_COLOR_PREFIX + cid:
            last.pop("color", None)
            self.data["last_export"] = last
        self._safe_save()
        return new_default

    # remark 37: «Восстановить параметры по умолчанию» keeps the user's own size templates and colours
    KEEP_ON_RESET = ("custom_sizes", "custom_colors", "settings_version", "last_update_check",
                     "window")                   # remark 92: the window size is not a setting

    def reset_to_defaults(self) -> None:
        """All settings back to DEFAULT_SETTINGS (last_export forgotten too), except KEEP_ON_RESET."""
        keep = {k: copy.deepcopy(self.data.get(k, DEFAULT_SETTINGS[k])) for k in self.KEEP_ON_RESET}
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        self.data.update(keep)
        self.data["settings_version"] = SETTINGS_VERSION
        self._full_save = True          # remark 144: a reset writes every key, also those other windows changed
        try:
            self._safe_save()
        finally:
            self._full_save = False

    def effective_language(self) -> str:
        lang = self.data.get("language", "system")
        return lang if lang in ("ru", "en") else resolve_system_language()

    def save_folder(self, folder_name: str) -> Path:
        v = self.data.get("save_folder")
        return Path(v) if v else documents_dir() / folder_name

    def fix_save_folder(self, folder_name: str) -> Path:
        """Remark 83: the default save folder («Documents\\Подписи» or «Documents\\Signatures», the name from the
        table in the language of that launch) is chosen once — at the first launch or after «Сбросить» — and
        saved, so a later language change does not move the files to another folder.  A folder the user
        already has is used as it is (nothing is renamed or created here)."""
        if not self.data.get("save_folder"):
            self.data["save_folder"] = str(documents_dir() / folder_name)
            self._safe_save()
        return Path(self.data["save_folder"])

    def name_template(self, default_value: str) -> str:
        return self.data.get("name_template") or default_value
