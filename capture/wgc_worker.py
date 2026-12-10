"""Isolated Windows Graphics Capture worker. stdout is raw BGRA only."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import queue
import sys
import threading
import time

from core.session import write_all


def client_crop(hwnd, width, height):
    from host.windows import user32
    client = wintypes.RECT()
    origin = wintypes.POINT()
    frame = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(client)) or not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        raise OSError("Cannot locate capture client area")
    dwm = ctypes.WinDLL("dwmapi")
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    if dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(frame), ctypes.sizeof(frame)) != 0:
        if not user32.GetWindowRect(hwnd, ctypes.byref(frame)):
            raise OSError("Cannot locate window frame")
    if abs((frame.right-frame.left)-width) > 16 or abs((frame.bottom-frame.top)-height) > 16:
        # WGC can expose client-only pixels on some Windows versions.
        if (client.right,client.bottom) == (width,height):
            return 0,0,width,height
        raise RuntimeError("Unexpected WGC frame geometry")
    x,y = max(0,origin.x-frame.left), max(0,origin.y-frame.top)
    right,bottom = min(width,x+client.right),min(height,y+client.bottom)
    if right <= x or bottom <= y:
        raise RuntimeError("Empty client crop")
    return x,y,right,bottom


def run(hwnd, pid, width, height, fps, ready):
    import numpy as np
    from windows_capture import WindowsCapture
    from host.windows import pid_for_window, user32, enable_dpi
    enable_dpi()
    if pid_for_window(hwnd) != pid:
        raise RuntimeError("Capture window ownership changed")
    frames = queue.Queue(1)
    closed = threading.Event()
    errors = []
    capture = WindowsCapture(cursor_capture=False, window_hwnd=hwnd)

    @capture.event
    def on_frame_arrived(frame, capture_control):
        try:
            if not user32.IsWindow(hwnd) or pid_for_window(hwnd) != pid:
                closed.set()
                capture_control.stop()
                return
            x,y,r,b = client_crop(hwnd,frame.width,frame.height)
            image = frame.frame_buffer[y:b,x:r]
            if (r-x,b-y) != (width,height):
                ys = np.arange(height, dtype=np.intp) * (b-y) // height
                xs = np.arange(width, dtype=np.intp) * (r-x) // width
                image = image[ys[:,None], xs[None,:]]
            data = image.tobytes()
            try:
                frames.put_nowait(data)
            except queue.Full:
                try:
                    frames.get_nowait()
                except queue.Empty:
                    pass
                frames.put_nowait(data)
        except Exception as exc:
            errors.append(str(exc))
            closed.set()
            capture_control.stop()

    @capture.event
    def on_closed():
        closed.set()

    control = capture.start_free_threaded()
    try:
        deadline = time.monotonic()+5
        latest = None
        while not closed.is_set() and time.monotonic()<deadline:
            try:
                latest = frames.get(timeout=.1)
                break
            except queue.Empty:
                pass
        if latest is None:
            raise RuntimeError("WGC did not produce a frame: "+("; ".join(errors) or "timeout"))
        Path(ready).touch()
        interval = 1/fps
        next_frame = time.monotonic()
        while not closed.is_set():
            if not user32.IsWindow(hwnd) or user32.IsIconic(hwnd) or pid_for_window(hwnd)!=pid:
                raise RuntimeError("Capture window closed or minimized")
            try:
                latest = frames.get_nowait()
            except queue.Empty:
                pass
            write_all(sys.stdout.buffer,latest)
            sys.stdout.buffer.flush()
            next_frame = max(next_frame+interval,time.monotonic())
            closed.wait(max(0,next_frame-time.monotonic()))
        if errors:
            raise RuntimeError(errors[-1])
    finally:
        control.stop()
