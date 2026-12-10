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
    from capture.geometry import crop_box
    rects = []
    if dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(frame), ctypes.sizeof(frame)) == 0:
        rects.append((frame.left,frame.top,frame.right,frame.bottom))
    if user32.GetWindowRect(hwnd, ctypes.byref(frame)):
        rects.append((frame.left,frame.top,frame.right,frame.bottom))
    return crop_box(width,height,(origin.x,origin.y,client.right-client.left,client.bottom-client.top),rects)


def run(hwnd, pid, width, height, fps, ready):
    import cv2
    cv2.setNumThreads(1)
    from windows_capture import WindowsCapture
    from host.windows import pid_for_window, user32, enable_dpi
    enable_dpi()
    if pid_for_window(hwnd) != pid:
        raise RuntimeError("Capture window ownership changed")
    frames = queue.Queue(1)
    closed = threading.Event()
    errors = []
    last_capture = 0.0
    capture = WindowsCapture(cursor_capture=False, window_hwnd=hwnd)

    @capture.event
    def on_frame_arrived(frame, capture_control):
        nonlocal last_capture
        try:
            now = time.monotonic()
            if now-last_capture < .85/fps:
                return
            last_capture = now
            if not user32.IsWindow(hwnd) or pid_for_window(hwnd) != pid:
                closed.set()
                capture_control.stop()
                return
            image = frame.frame_buffer
            if image.ndim != 3 or image.shape[2] != 4:
                raise ValueError(f'Invalid WGC BGRA buffer: {image.shape}')
            h,w = image.shape[:2]
            x,y,r,b = client_crop(hwnd,w,h)
            image = image[y:b,x:r]
            if (r-x,b-y) != (width,height):
                image = cv2.resize(image,(width,height),interpolation=cv2.INTER_LINEAR)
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
            errors.append(f'{type(exc).__name__}: {exc}')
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
            try:
                write_all(sys.stdout.buffer,latest)
                sys.stdout.buffer.flush()
            except (BrokenPipeError, OSError):
                return
            next_frame = max(next_frame+interval,time.monotonic())
            closed.wait(max(0,next_frame-time.monotonic()))
        if errors:
            raise RuntimeError(errors[-1])
    finally:
        control.stop()
