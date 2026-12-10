"""One authorized viewer at a time; TLS pinned by client fingerprint."""
import hmac
import logging
import os
import queue
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import threading
import time

from capture.ffmpeg import start_capture
from core.protocol import JSON, MEDIA, parse_json, recv_frame, send_frame, send_json, ProtocolError
from host.windows import dispatch, find_process, find_processes, find_window, foreground_owned, window_bounds
from core.session import Wire
from core.diagnostics import stop_process
from host.windows import release_inputs, target_focused
from security.identity import load_json, save_json, token_digest

LOG = logging.getLogger(__name__)


class Server:
    def __init__(self, directory, executable, bind, port, cert, key, pairing=False,
                 capture_executable=None, capture_mode="auto", encoder="auto"):
        self.directory = Path(directory)
        self.executable = os.path.realpath(executable)
        self.capture_executable = os.path.realpath(capture_executable or executable)
        self.capture_mode = capture_mode
        self.encoder = encoder
        self.failed_encoders = set()
        self.bind, self.port = bind, port
        self.cert, self.key = cert, key
        self.pin = f"{secrets.randbelow(1_000_000):06d}" if pairing else None
        self.pin_expires = time.monotonic() + 300
        self.lock = threading.Lock()
        self.failures = {}
        self.auth_lock = threading.Lock()
        self.shutdown = threading.Event()
        self.disconnect = threading.Event()
        self.active_ip = None

    def _window(self):
        # A configured launcher is the only program this server starts. The
        # capture path is an explicit second allowlist entry, never executed.
        for pid in find_processes(self.capture_executable):
            window = find_window(pid)
            if window:
                return pid, window
        if find_process(self.executable) is None:
            subprocess.Popen([self.executable], cwd=os.path.dirname(self.executable),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        for _ in range(300 if self.capture_executable != self.executable else 100):
            for pid in find_processes(self.capture_executable):
                window = find_window(pid)
                if window:
                    return pid, window
            if self.shutdown.wait(0.1) or self.disconnect.is_set():
                raise RuntimeError('Session cancelled')
        raise RuntimeError("Configured capture executable has no visible window (timeout)")

    def _allowed(self, ip):
        now = time.monotonic()
        recent = [t for t in self.failures.get(ip, []) if now - t < 60]
        self.failures[ip] = recent
        return len(recent) < 5

    def _client(self, raw, ip, tls):
        with raw:
            raw.settimeout(15)
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self.auth_lock:
                allowed = self._allowed(ip)
            if not allowed:
                LOG.warning("Rate limit: %s", ip)
                return
            try:
                with tls.wrap_socket(raw, server_side=True) as conn:
                    conn.settimeout(15)
                    kind, payload = recv_frame(conn)
                    if kind != JSON:
                        raise ProtocolError("expected authentication")
                    hello = parse_json(payload)
                    if hello.get("type") == "pair":
                        with self.auth_lock:
                            self._pair(conn, hello, ip)
                        return
                    if hello.get("type") == "auth" and hello.get("version") != 2:
                        send_json(conn, {"type": "error", "code": "version", "message": "Update Host and Client to protocol 2"})
                        return
                    if hello.get("type") != "auth":
                        send_json(conn, {"type": "error", "code": "auth", "message": "Authentication required"})
                        raise PermissionError("authentication required")
                    token = hello.get("token")
                    clients = load_json(self.directory / "devices.json", {})
                    if not isinstance(token, str) or len(token) != 64:
                        send_json(conn, {"type": "error", "code": "auth", "message": "Invalid device"})
                        raise PermissionError("invalid device")
                    try:
                        digest = token_digest(token)
                    except ValueError as exc:
                        send_json(conn, {"type": "error", "code": "auth", "message": "Invalid device"})
                        raise PermissionError("invalid device") from exc
                    if not any(hmac.compare_digest(digest, item) for item in clients):
                        send_json(conn, {"type": "error", "code": "auth", "message": "Device revoked or unknown"})
                        raise PermissionError("unknown device")
                    if not self.lock.acquire(blocking=False):
                        send_json(conn, {"type": "error", "code": "busy", "message": "Session already active"})
                        return
                    try:
                        LOG.info("Session started: %s", ip)
                        self.disconnect.clear()
                        self.active_ip = ip
                        self._session(conn, hello, digest)
                    finally:
                        self.active_ip = None
                        self.lock.release()
                        LOG.info("Session ended: %s", ip)
            except PermissionError:
                with self.auth_lock:
                    self.failures.setdefault(ip, []).append(time.monotonic())
                LOG.warning("Authentication refused from %s", ip)
            except (OSError, EOFError, ProtocolError, RuntimeError, ValueError):
                LOG.exception("Connection from %s closed", ip)

    def _pair(self, conn, hello, ip):
        pin = hello.get("pin")
        if not self.pin or time.monotonic() > self.pin_expires or not isinstance(pin, str) or not hmac.compare_digest(pin, self.pin):
            raise PermissionError("pairing denied")
        self.pin = None
        token = secrets.token_hex(32)
        clients = load_json(self.directory / "devices.json", {})
        clients[token_digest(token)] = {"name": "Paired client", "created": int(time.time())}
        save_json(self.directory / "devices.json", clients)
        send_json(conn, {"type": "paired", "token": token})
        LOG.info("Paired a device from %s", ip)

    def new_pin(self):
        with self.auth_lock:
            self.pin = f"{secrets.randbelow(1_000_000):06d}"
            self.pin_expires = time.monotonic() + 300
            return self.pin

    def _session(self, conn, hello, digest):
        process = None
        wire = None
        thread = None
        pressed_keys, pressed_buttons = set(), set()
        stop = threading.Event()
        try:
            pid, (hwnd, title) = self._window()
            requested = hello.get("quality", {})
            if not isinstance(requested, dict):
                requested = {}
            sizes = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080), "1440p": (2560, 1440)}
            size = requested.get("size")
            width, height = sizes.get(size, (1280, 720)) if isinstance(size, str) else (1280, 720)
            fps = requested.get("fps", 60)
            fps = fps if type(fps) is int and fps in (30, 60, 90, 120) else 60
            mbps = requested.get("mbps", 10)
            mbps = mbps if type(mbps) is int and 2 <= mbps <= 50 else 10
            bounds = window_bounds(hwnd) if self.capture_mode == "desktop" else None
            if bounds and not target_focused(pid, hwnd):
                raise RuntimeError("Focus the authorized game before desktop capture")
            process = start_capture(hwnd, width, height, fps, f"{mbps}M", bounds=bounds,
                                    backend=self.capture_mode, preferred=self.encoder, pid=pid,
                                    excluded=tuple(sorted(self.failed_encoders)))
            send_json(conn, {"type": "ready", "version": 2, "width": width, "height": height,
                             "fps": fps, "title": title, "codec": "h264/mpegts", "encoder": process.encoder, "capture": process.backend})
            wire = Wire(conn, outgoing=16, incoming=1024).start()

            def media_writer():
                sent = False
                try:
                    while not stop.is_set() and not wire.stop.is_set():
                        chunk = process.stdout.read(16384)
                        if not chunk:
                            raise EOFError("capture process ended")
                        wire.submit(MEDIA, chunk, wait=1)
                        sent = True
                except Exception:
                    if not stop.is_set():
                        LOG.exception("Capture stream ended")
                finally:
                    if not sent and process.poll() not in (None,0) and process.encoder != "libx264":
                        self.failed_encoders.add(process.encoder)
                    stop.set()

            thread = threading.Thread(target=media_writer, name="capture-media", daemon=True)
            thread.start()
            focused = None
            last_check = 0
            while not (stop.is_set() or wire.stop.is_set() or self.shutdown.is_set() or self.disconnect.is_set()):
                now = time.monotonic()
                if now - last_check >= .1:
                    current = target_focused(pid, hwnd)
                    if current != focused:
                        if not current:
                            release_inputs(pressed_keys, pressed_buttons)
                        focused = current
                        wire.submit(JSON, {"type": "focus", "active": focused}, wait=.2)
                    if self.capture_mode == "desktop" and not current:
                        raise RuntimeError("Desktop-region capture paused: authorized window lost focus")
                    if self.capture_mode == "desktop" and window_bounds(hwnd) != bounds:
                        raise RuntimeError("Desktop capture bounds changed")
                    last_check = now
                    if digest not in load_json(self.directory / "devices.json", {}):
                        raise PermissionError("Device revoked")
                try:
                    kind, payload = wire.inbox.get(timeout=.05)
                except queue.Empty:
                    continue
                if kind != JSON:
                    raise ProtocolError("only control messages accepted")
                event = parse_json(payload)
                if event.get("type") == "bye":
                    break
                if event.get("type") == "heartbeat":
                    wire.submit(JSON, {"type": "pong", "sent": event.get("sent")}, wait=.2)
                if event.get("type") == "input":
                    if event.get("action") == "release":
                        release_inputs(pressed_keys, pressed_buttons)
                        continue
                    if not target_focused(pid, hwnd):
                        release_inputs(pressed_keys, pressed_buttons)
                        continue
                    accepted = dispatch(event, pid, hwnd)
                    if accepted and event.get("action") == "key":
                        (pressed_keys.add if event["down"] else pressed_keys.discard)(event["vk"])
                    if accepted and event.get("action") == "button":
                        (pressed_buttons.add if event["down"] else pressed_buttons.discard)(event["button"])
        except PermissionError:
            LOG.info("Active device revoked")
        except Exception:
            LOG.exception("Session stopped")
            if wire is None:
                try:
                    send_json(conn, {"type": "error", "code": "start", "message": "Unable to start capture; inspect Host log"})
                except OSError:
                    pass
        finally:
            stop.set()
            release_inputs(pressed_keys, pressed_buttons)
            if wire:
                wire.close()
            stop_process(process, "capture")
            if thread:
                thread.join(timeout=2)

    def serve(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.cert, self.key)
        family = socket.AF_INET6 if ":" in self.bind else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.bind, self.port))
            listener.listen(8)
            listener.settimeout(.5)
            LOG.info("Listening on %s:%d", self.bind, self.port)
            while not self.shutdown.is_set():
                try:
                    sock, address = listener.accept()
                except TimeoutError:
                    continue
                threading.Thread(target=self._client, args=(sock, address[0], context), daemon=True).start()
