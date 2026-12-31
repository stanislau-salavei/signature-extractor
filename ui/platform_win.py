"""Windows integration: per-monitor DPI v2, DWM caption colours, AppUserModelID, system theme.
Every call is a silent no-op on other systems / older Windows."""
from __future__ import annotations

import logging
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple

log = logging.getLogger(__name__)
IS_WIN = sys.platform.startswith("win")


def enable_per_monitor_dpi_v2() -> None:
    if not IS_WIN:
        return
    import ctypes
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4 (Windows 10 1703+)
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        log.warning("enable_per_monitor_dpi_v2: Exception caught", exc_info=True)   # remark 81
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        log.debug("DPI awareness not set", exc_info=True)


def set_app_user_model_id(app_id: str) -> None:
    if not IS_WIN:
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        log.debug("AppUserModelID not set", exc_info=True)


def _colorref(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def _dimmed(color: str, dark: bool) -> str:
    alpha = int(255 * (0.5 if dark else 0.3)) / 255       # the same smoke as ContentDialog.render
    return "#" + "".join("%02X" % int(round(int(color[i:i + 2], 16) * (1 - alpha))) for i in (1, 3, 5))


def caption_dimming_supported() -> bool:
    """DWMWA_CAPTION_COLOR / DWMWA_TEXT_COLOR exist on Windows 11 (build 22000) and later."""
    if not IS_WIN:
        return False
    try:
        return sys.getwindowsversion().build >= 22000
    except Exception:
        log.debug("caption_dimming_supported: Exception caught", exc_info=True)
        return False


def sync_caption_dimming(root, dim: bool, bg: str, text: str, dark: bool) -> None:
    """Remark 202: dim the title bar while a modal dialog is open; restore it afterwards."""
    if dim == getattr(root, "_caption_dimmed", False) or not caption_dimming_supported():
        return
    root._caption_dimmed = dim
    set_caption_colors(root, bg, text, dark)


def set_caption_colors(root, bg: str, text: str, dark: bool) -> None:
    """Title bar in the interface background like Windows Terminal (DWM 35/36/20)."""
    if not IS_WIN:
        return
    if getattr(root, "_caption_dimmed", False):
        bg, text = _dimmed(bg, dark), _dimmed(text, dark)
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        dwm = ctypes.windll.dwmapi
        val = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(val), ctypes.sizeof(val))
        for attr, color in ((35, bg), (36, text)):
            c = wintypes.DWORD(_colorref(color))
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(c), ctypes.sizeof(c))
    except Exception:
        log.debug("DWM caption colours not applied (Windows 10?)", exc_info=True)


def system_is_dark() -> bool:
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
        except Exception:
            log.debug("system_is_dark: Exception caught", exc_info=True)   # remark 81
            return False
    try:
        import darkdetect
        return bool(darkdetect.isDark())
    except Exception:
        log.debug("system_is_dark: Exception caught", exc_info=True)   # remark 81
        return False


def accent_from_registry(name: str, value: object, kind: object, dword: int) -> Optional[str]:
    """DWM AccentColor is 0xAABBGGRR; ColorizationColor is 0xAARRGGBB.  The alpha byte is ignored."""
    if kind != dword or not isinstance(value, int) or isinstance(value, bool):
        return None
    if not -0x80000000 <= value <= 0xFFFFFFFF:
        return None
    value &= 0xFFFFFFFF
    b0, g, b2 = value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF
    if name == "AccentColor":
        r, b = b0, b2
    elif name == "ColorizationColor":
        r, b = b2, b0
    else:
        return None
    return "#%02X%02X%02X" % (r, g, b)


def palette_from_registry(value: object, kind: object, binary: int) -> Optional[Tuple[str, ...]]:
    """AccentPalette: 8 × RGBA — Light3, Light2, Light1, Base, Dark1, Dark2, Dark3, unused."""
    if kind != binary or not isinstance(value, (bytes, bytearray)) or len(value) != 32:
        return None
    return tuple("#%02X%02X%02X" % tuple(value[i:i + 3]) for i in range(0, 28, 4))


def system_accent():
    """Remarks 200 / 201: Windows' accent palette, else the DWM accent colour, else None (also outside Windows)."""
    if not IS_WIN:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as k:
            value, kind = winreg.QueryValueEx(k, "AccentPalette")
        palette = palette_from_registry(value, kind, winreg.REG_BINARY)
        if palette is not None:
            return palette
    except Exception:
        log.debug("system_accent: AccentPalette unavailable", exc_info=True)
    return _dwm_accent()


def _dwm_accent() -> Optional[str]:
    """Remark 200: the accent colour chosen in Windows Settings; None elsewhere or when it cannot be read."""
    if not IS_WIN:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
            for name in ("AccentColor", "ColorizationColor"):
                try:
                    value, kind = winreg.QueryValueEx(k, name)
                except FileNotFoundError:
                    log.debug("system_accent: %s not found", name, exc_info=True)
                    continue
                color = accent_from_registry(name, value, kind, winreg.REG_DWORD)
                if color is not None:
                    return color
    except Exception:
        log.debug("system_accent: Exception caught", exc_info=True)
    return None


# ------------------------------------------------------------------ stage 5: system info
# remark 88: no graphics card / DirectX 12 detection (it was only needed for AI)


def windows_version() -> str:
    """«Windows 11 23H2 (build 22631)»; outside Windows — platform.platform()."""
    if not sys.platform.startswith("win"):
        return platform.platform()
    build, display = "", ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            def q(name):
                try:
                    return str(winreg.QueryValueEx(k, name)[0])
                except OSError:
                    log.debug("windows_version.q: OSError caught", exc_info=True)   # remark 81
                    return ""
            build = q("CurrentBuild") or q("CurrentBuildNumber")
            display = q("DisplayVersion") or q("ReleaseId")
    except Exception:
        log.debug("registry read failed", exc_info=True)
    try:
        name = "Windows 11" if build and int(build) >= 22000 else f"Windows {platform.release()}"
    except ValueError:
        log.debug("windows_version: ValueError caught", exc_info=True)   # remark 81
        name = f"Windows {platform.release()}"
    parts = [name] + ([display] if display else [])
    return " ".join(parts) + (f" (build {build})" if build else "")


# Stage 6: the Inno Setup installer finds the running app by this mutex (AppMutex in packaging/installer.iss)
INSTANCE_MUTEX = "StanislauSalavei.SignatureExtractor.Running"
_mutex_handle = None

# D5: an update from the app shows only the progress window of the installer.  /SP- — no «This will
# install…» question; Restart Manager closes what is still running; the installer starts the new version
# itself ([Run] entry without skipifsilent); no UAC — the installer is per-user (PrivilegesRequired=lowest).
INSTALLER_UPDATE_ARGS = ("/SILENT", "/SP-", "/CLOSEAPPLICATIONS", "/NORESTARTAPPLICATIONS")


def acquire_instance_mutex(name: str = INSTANCE_MUTEX) -> bool:
    """Create the named mutex the installer checks («close the app first»).  It does not block a second
    copy of the app.  No-op outside Windows."""
    global _mutex_handle
    if not IS_WIN or _mutex_handle:
        return bool(_mutex_handle)
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.c_void_p
        _mutex_handle = k32.CreateMutexW(None, False, name) or None
    except Exception:
        log.warning("acquire_instance_mutex: Exception caught", exc_info=True)
        _mutex_handle = None
    return bool(_mutex_handle)


def release_instance_mutex() -> None:
    """Before an update installer starts: the app is about to close, so the installer must not wait for it."""
    global _mutex_handle
    if not IS_WIN or not _mutex_handle:
        _mutex_handle = None
        return
    try:
        import ctypes
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(_mutex_handle))
    except Exception:
        log.warning("release_instance_mutex: Exception caught", exc_info=True)
    _mutex_handle = None


def other_instance_running(name: str = INSTANCE_MUTEX) -> bool:
    """Remark 176: is the app open in another window?  The silent installer (/CLOSEAPPLICATIONS) would stop
    at its own «close the program» question, so the update is not started while one is.  Our own handle is
    closed for a moment: if the named mutex still exists, another process holds it.  Outside Windows: False."""
    if not IS_WIN:
        return False
    had = bool(_mutex_handle)
    release_instance_mutex()
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.OpenMutexW.restype = ctypes.c_void_p
        h = k32.OpenMutexW(0x00100000, False, name)        # SYNCHRONIZE
        if h:
            k32.CloseHandle(ctypes.c_void_p(h))
        return bool(h)
    except Exception:
        log.warning("other_instance_running: Exception caught", exc_info=True)
        return False
    finally:
        if had:
            acquire_instance_mutex(name)


def installer_command(path) -> list:
    """Command line of the downloaded update installer (D5: /SILENT, progress window only)."""
    return [str(path), *INSTALLER_UPDATE_ARGS]


def explorer_exe() -> str:
    """Remark 150: Explorer by its full path (%WINDIR%\\explorer.exe), not looked up through the search path."""
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    return str(Path(windir) / "explorer.exe")


def reveal_file(path) -> bool:
    """Remark 128: Explorer with ``path`` selected (other systems: its folder)."""
    path = Path(path)
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(f'"{explorer_exe()}" /select,"{path}"')      # noqa: S602 — paths we created, quoted
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
        return True
    except Exception:
        log.exception("cannot show %s", path)
        return False


def launch_installer(path) -> bool:
    """Start the downloaded installer detached from the app with the update flags (stage 6)."""
    try:
        release_instance_mutex()
        if sys.platform.startswith("win"):
            subprocess.Popen(installer_command(path), close_fds=True,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0x8)
                             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200))
        else:
            subprocess.Popen(installer_command(path), close_fds=True, start_new_session=True)
        return True
    except Exception:
        log.exception("cannot start the installer %s", path)
        acquire_instance_mutex()
        return False


def work_area(root) -> tuple:
    """Remark 92: (left, top, width, height) in physical pixels of the area the window opens in — the work
    area (without the taskbar) of the monitor under the window, else the primary work area, else the
    whole screen as Tk sees it."""
    if IS_WIN:
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            u32 = ctypes.windll.user32
            u32.MonitorFromWindow.restype = ctypes.c_void_p
            hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
            mon = u32.MonitorFromWindow(wintypes.HWND(hwnd), 1)        # MONITOR_DEFAULTTOPRIMARY
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if mon and u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
                r = mi.rcWork
                return r.left, r.top, r.right - r.left, r.bottom - r.top
        except Exception:
            log.warning("work_area: Exception caught", exc_info=True)   # remark 115
    return 0, 0, int(root.winfo_screenwidth()), int(root.winfo_screenheight())


def frame_extra(root) -> tuple:
    """Physical pixels the window frame adds to the client size (title bar and borders): (dx, dy)."""
    if IS_WIN:
        try:
            import ctypes
            u32 = ctypes.windll.user32
            dpi = 96
            try:
                hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
                dpi = u32.GetDpiForWindow(hwnd) or 96
                gsm = lambda i: u32.GetSystemMetricsForDpi(i, dpi)      # noqa: E731
            except Exception:
                log.debug("frame_extra: no per-monitor metrics (Windows 10 < 1607)", exc_info=True)
                gsm = u32.GetSystemMetrics
            frame = gsm(32) + gsm(92)                     # SM_CXSIZEFRAME + SM_CXPADDEDBORDER
            return 2 * frame, gsm(4) + 2 * frame          # SM_CYCAPTION
        except Exception:
            log.warning("frame_extra: Exception caught", exc_info=True)   # remark 115
    return 0, 0
