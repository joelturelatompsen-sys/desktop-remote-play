"""Windows window ownership and focused, bounded input delivery."""
import ctypes
from ctypes import wintypes
import os

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True) if os.name == "nt" else None
if user32:
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.ClientToScreen.restype = wintypes.BOOL
    user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t]
    user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]


def pid_for_window(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def find_process(executable):
    return next(iter(find_processes(executable)), None)


def find_processes(executable):
    expected = os.path.normcase(os.path.realpath(executable))
    for process in psutil.process_iter(["exe"]):
        try:
            current = process.info["exe"]
            if current and os.path.normcase(os.path.realpath(current)) == expected:
                yield process.pid
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue


def find_window(pid):
    found = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _):
        if pid_for_window(hwnd) == pid and user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                title = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, title, len(title))
                found.append((hwnd, title.value))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found[0] if found else None


def foreground_owned(pid):
    hwnd = user32.GetForegroundWindow()
    return hwnd != 0 and pid_for_window(hwnd) == pid


def window_bounds(hwnd):
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise OSError("Cannot determine capture window bounds")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width < 1 or height < 1:
        raise ValueError("Capture window is minimized or has no visible area")
    return rect.left, rect.top, width, height


def dispatch(event, pid, hwnd):
    if not foreground_owned(pid):
        return False
    action = event.get("action")
    if action == "key":
        code = event.get("vk")
        down = event.get("down")
        if type(code) is not int or not 0 <= code <= 255 or type(down) is not bool:
            return False
        user32.keybd_event(code, 0, 0 if down else 2, 0)
        return True
    if action in ("move", "button", "scroll"):
        x, y = event.get("x"), event.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return False
        if not 0 <= x <= 1 or not 0 <= y <= 1:
            return False
        rect = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return False
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width < 1 or height < 1:
            return False
        point = wintypes.POINT(origin.x + min(int(x * width), width - 1),
                              origin.y + min(int(y * height), height - 1))
        if pid_for_window(user32.WindowFromPoint(point)) != pid:
            return False
        user32.SetCursorPos(point.x, point.y)
        if action == "button":
            button, down = event.get("button"), event.get("down")
            flags = {1: (0x0002, 0x0004), 2: (0x0020, 0x0040), 3: (0x0008, 0x0010)}
            if type(button) is not int or button not in flags or type(down) is not bool:
                return False
            user32.mouse_event(flags[button][0 if down else 1], 0, 0, 0, 0)
        elif action == "scroll":
            delta = event.get("delta")
            if type(delta) is not int or not -10 <= delta <= 10:
                return False
            user32.mouse_event(0x0800, 0, 0, delta * 120 & 0xffffffff, 0)
        return True
    return False
