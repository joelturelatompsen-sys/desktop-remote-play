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
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t]
    user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]


def enable_dpi():
    if user32:
        try:
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            user32.SetProcessDPIAware()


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
    foreground = user32.GetForegroundWindow()

    def visit(hwnd, _):
        if pid_for_window(hwnd) == pid and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            rect = wintypes.RECT()
            if user32.GetClientRect(hwnd, ctypes.byref(rect)):
                area = (rect.right-rect.left)*(rect.bottom-rect.top)
                if area >= 4096:
                    length = user32.GetWindowTextLengthW(hwnd)
                    title = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, title, len(title))
                    found.append((hwnd == foreground, area, hwnd, title.value or "Game"))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    if not found:
        return None
    _, _, hwnd, title = max(found)
    return hwnd, title


def foreground_owned(pid):
    hwnd = user32.GetForegroundWindow()
    return hwnd != 0 and pid_for_window(hwnd) == pid


def target_focused(pid, hwnd):
    return bool(user32 and user32.IsWindow(hwnd) and not user32.IsIconic(hwnd)
                and pid_for_window(hwnd) == pid and foreground_owned(pid))


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", wintypes.DWORD), ("data", INPUT_UNION)]


if user32:
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT


def mouse(flags, dx=0, dy=0, data=0):
    value = INPUT(type=0)
    value.mi = MOUSEINPUT(dx, dy, data & 0xffffffff, flags, 0, 0)
    return user32.SendInput(1, ctypes.byref(value), ctypes.sizeof(value)) == 1


def key(code, down):
    value = INPUT(type=1)
    extended = code in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x6F, 0x90, 0xA3, 0xA5)
    value.ki = KEYBDINPUT(code, 0, (0 if down else 2) | int(extended), 0, 0)
    return user32.SendInput(1, ctypes.byref(value), ctypes.sizeof(value)) == 1


BUTTONS = {1: (2, 4, 0), 2: (0x20, 0x40, 0), 3: (8, 16, 0),
           6: (0x80, 0x100, 1), 7: (0x80, 0x100, 2)}


def release_inputs(keys, buttons):
    # Only release input previously injected by this session. Never move cursor.
    for code in tuple(keys):
        if key(code, False):
            keys.discard(code)
    for button in tuple(buttons):
        _, up, data = BUTTONS[button]
        if mouse(up, data=data):
            buttons.discard(button)


def window_bounds(hwnd):
    rect = wintypes.RECT()
    point = wintypes.POINT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)) or not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        raise OSError("Cannot determine capture window bounds")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width < 1 or height < 1:
        raise ValueError("Capture window is minimized or has no visible area")
    return point.x, point.y, width, height


def dispatch(event, pid, hwnd):
    if not target_focused(pid, hwnd):
        return False
    action = event.get("action")
    if action == "key":
        code = event.get("vk")
        down = event.get("down")
        if type(code) is not int or not 0 <= code <= 255 or type(down) is not bool:
            return False
        return key(code, down)
    if action == 'relative':
        dx, dy = event.get('dx'), event.get('dy')
        if type(dx) is not int or type(dy) is not int or abs(dx) > 32767 or abs(dy) > 32767:
            return False
        return mouse(1, dx, dy)
    if action == 'button' and 'x' not in event and 'y' not in event:
        button, down = event.get('button'), event.get('down')
        if type(button) is not int or button not in BUTTONS or type(down) is not bool:
            return False
        point = wintypes.POINT()
        if down and (not user32.GetCursorPos(ctypes.byref(point)) or pid_for_window(user32.WindowFromPoint(point)) != pid):
            return False
        press, release, data = BUTTONS[button]
        return mouse(press if down else release, data=data)
    if action == 'relative_scroll':
        dx, dy = event.get('dx'), event.get('dy')
        if type(dx) is not int or type(dy) is not int or abs(dx) > 10 or abs(dy) > 10:
            return False
        point = wintypes.POINT()
        if not user32.GetCursorPos(ctypes.byref(point)) or pid_for_window(user32.WindowFromPoint(point)) != pid:
            return False
        return (not dy or mouse(0x800, data=dy*120)) and (not dx or mouse(0x1000, data=dx*120))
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
            flags = BUTTONS
            if type(button) is not int or button not in flags or type(down) is not bool:
                return False
            return mouse(flags[button][0 if down else 1], data=flags[button][2])
        elif action == "scroll":
            delta = event.get("delta")
            if type(delta) is not int or not -10 <= delta <= 10:
                return False
            horizontal = event.get('horizontal', 0)
            if type(horizontal) is not int or abs(horizontal) > 10:
                return False
            return (not delta or mouse(0x0800, data=delta*120)) and (not horizontal or mouse(0x1000, data=horizontal*120))
        return True
    return False
