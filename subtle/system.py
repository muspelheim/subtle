"""Windows integration: start with Windows, the clipboard, one running copy, error boxes."""

from __future__ import annotations

import sys
import time
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Subtle"


def launcher() -> Path:
    return Path(__file__).resolve().parent.parent / "run.cmd"


def set_autostart(enabled: bool) -> None:
    """Add or remove Subtle from the user's Run key (HKCU, no admin needed)."""
    if sys.platform != "win32":
        return
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{launcher()}" --hidden')
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass


def alert(text: str) -> None:
    """A message box: the only way an app without a console can say it failed to start."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, NAME, 0x10)  # MB_ICONERROR


# What Windows says the user is doing (SHQueryUserNotificationState): a full-screen
# app (a borderless game or a video too), an exclusive Direct3D one, a presentation.
FULL_SCREEN = {2, 3, 4}  # QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE


def full_screen() -> bool:
    """The window the user is in is a game, a video or a slideshow filling its screen:
    Windows says one runs (what silences notifications), and it is this window, not
    one on another monitor."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    shell32, user32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("user32")
    shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    shell32.SHQueryUserNotificationState.restype = ctypes.c_long
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]

    state = ctypes.c_int()
    if shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0 or state.value not in FULL_SCREEN:
        return False
    window, rect, monitor = user32.GetForegroundWindow(), wintypes.RECT(), MONITORINFO()
    monitor.cbSize = ctypes.sizeof(MONITORINFO)
    if not window or not user32.GetWindowRect(window, ctypes.byref(rect)) or not user32.GetMonitorInfoW(
            user32.MonitorFromWindow(window, 2), ctypes.byref(monitor)):  # MONITOR_DEFAULTTONEAREST
        return False
    screen = monitor.rcMonitor
    return (rect.left, rect.top, rect.right, rect.bottom) == (screen.left, screen.top, screen.right, screen.bottom)


# ---- clipboard (Win32, text only) ------------------------------------------

CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE = 1, 7, 13, 16
TEXT_FORMATS = {CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE}
GMEM_MOVEABLE = 0x0002


def _win32():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    return ctypes, user32, kernel32


def _open_clipboard(user32) -> None:
    for _ in range(10):  # another app may hold it for a moment
        if user32.OpenClipboard(None):
            return
        time.sleep(0.05)
    raise OSError("the clipboard is busy")


def clipboard_text() -> tuple[bool, str | None]:
    """(holds only text or nothing, that text). False: something richer is on it
    (HTML from a browser, an image, files) that a text round trip would lose."""
    ctypes, user32, kernel32 = _win32()
    _open_clipboard(user32)
    try:
        formats, f = set(), user32.EnumClipboardFormats(0)
        while f:
            formats.add(f)
            f = user32.EnumClipboardFormats(f)
        if not formats:
            return True, None
        if not formats <= TEXT_FORMATS or CF_UNICODETEXT not in formats:
            return False, None
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        pointer = kernel32.GlobalLock(handle) if handle else None
        if not pointer:
            return False, None
        try:
            return True, ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> None:
    ctypes, user32, kernel32 = _win32()
    data = text.encode("utf-16-le") + b"\0\0"
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise OSError("out of memory for the clipboard")
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        raise OSError("could not lock clipboard memory")
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)
    try:
        _open_clipboard(user32)
    except OSError:
        kernel32.GlobalFree(handle)
        raise
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)  # still ours: the clipboard did not take it
            raise OSError("the clipboard refused the text")
    finally:
        user32.CloseClipboard()


# ---- one Subtle at a time ----------------------------------------------------

INSTANCE_PORT = 47231


def claim_instance(on_show) -> bool:
    """True when no other Subtle answers. A second launch asks the running one to
    show its window (calls its `on_show`) and gets False. If the port is taken by
    something that is not Subtle, this one runs anyway, just without the check."""
    import socket
    import threading

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", INSTANCE_PORT))
    except OSError:
        sock.close()
        try:
            with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=5) as other:
                other.settimeout(5)  # a Subtle busy loading models can take a moment to answer
                other.sendall(b"show")
                return other.recv(16) != b"ok"  # Subtle answered: let it show itself
        except OSError:
            return True
    sock.listen(2)

    def serve():
        while True:
            try:
                conn, _ = sock.accept()
                with conn:
                    conn.settimeout(1)
                    if conn.recv(16) == b"show":
                        conn.sendall(b"ok")
                        # Not here: showing waits for the window (pywebview: up to 20 s) and
                        # the next launch must get its answer meanwhile.
                        threading.Thread(target=on_show, daemon=True).start()
            except Exception:
                continue

    threading.Thread(target=serve, name="instance", daemon=True).start()
    return True
