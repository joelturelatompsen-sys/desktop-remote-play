"""One authorized viewer at a time; TLS pinned by client fingerprint."""
import hmac
import logging
import os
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
from security.identity import load_json, save_json, token_digest

LOG = logging.getLogger(__name__)


class Server:
    def __init__(self, directory, executable, bind, port, cert, key, pairing=False,
                 capture_executable=None, capture_mode="window"):
        self.directory = Path(directory)
        self.executable = os.path.realpath(executable)
        self.capture_executable = os.path.realpath(capture_executable or executable)
        self.capture_mode = capture_mode
        self.bind, self.port = bind, port
        self.cert, self.key = cert, key
        self.pin = f"{secrets.randbelow(1_000_000):06d}" if pairing else None
        self.pin_expires = time.monotonic() + 300
        self.lock = threading.Lock()
        self.failures = {}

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
            time.sleep(0.1)
        raise RuntimeError("Configured capture executable has no visible window (timeout)")

    def _allowed(self, ip):
        now = time.monotonic()
        recent = [t for t in self.failures.get(ip, []) if now - t < 60]
        self.failures[ip] = recent
        return len(recent) < 5

    def _client(self, raw, ip, tls):
        with raw:
            if not self._allowed(ip):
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
                        return
                    if hello.get("type") != "auth":
                        raise PermissionError("authentication required")
                    token = hello.get("token")
                    clients = load_json(self.directory / "devices.json", {})
                    if not isinstance(token, str) or len(token) != 64:
                        raise PermissionError("invalid device")
                    try:
                        digest = token_digest(token)
                    except ValueError as exc:
                        raise PermissionError("invalid device") from exc
                    if not any(hmac.compare_digest(digest, item) for item in clients):
                        raise PermissionError("unknown device")
                    if not self.lock.acquire(blocking=False):
                        send_json(conn, {"type": "error", "message": "Session already active"})
                        return
                    try:
                        LOG.info("Session started: %s", ip)
                        self._session(conn)
                    finally:
                        self.lock.release()
                        LOG.info("Session ended: %s", ip)
            except (OSError, EOFError, ProtocolError, PermissionError, RuntimeError) as exc:
                self.failures.setdefault(ip, []).append(time.monotonic())
                LOG.warning("Connection from %s closed: %s", ip, exc)

    def _session(self, conn):
        pid, (hwnd, title) = self._window()
        width, height, fps, bitrate = 1280, 720, 30, "5M"
        bounds = window_bounds(hwnd) if self.capture_mode == "desktop" else None
        process = start_capture(hwnd, width, height, fps, bitrate, bounds=bounds)
        stop = threading.Event()
        pressed_keys = set()
        pressed_buttons = set()
        send_json(conn, {"type": "ready", "width": width, "height": height,
                         "fps": fps, "title": title, "codec": "h264/mpegts"})

        def media_writer():
            try:
                while not stop.is_set():
                    chunk = process.stdout.read(16384)
                    if not chunk:
                        break
                    send_frame(conn, MEDIA, chunk)
            except OSError:
                pass
            finally:
                stop.set()
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        thread = threading.Thread(target=media_writer, daemon=True)
        thread.start()
        try:
            while not stop.is_set():
                kind, payload = recv_frame(conn)
                if kind != JSON:
                    raise ProtocolError("only control messages accepted")
                event = parse_json(payload)
                if event.get("type") == "bye":
                    break
                if event.get("type") == "heartbeat":
                    continue
                if event.get("type") == "input":
                    accepted = dispatch(event, pid, hwnd)
                    if accepted and event.get("action") == "key":
                        (pressed_keys.add if event["down"] else pressed_keys.discard)(event["vk"])
                    if accepted and event.get("action") == "button":
                        (pressed_buttons.add if event["down"] else pressed_buttons.discard)(event["button"])
        except (EOFError, OSError, ProtocolError):
            pass
        finally:
            stop.set()
            if foreground_owned(pid):
                for key in pressed_keys:
                    dispatch({"action": "key", "vk": key, "down": False}, pid, hwnd)
                for button in pressed_buttons:
                    dispatch({"action": "button", "button": button, "down": False,
                              "x": 0.5, "y": 0.5}, pid, hwnd)
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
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
            LOG.info("Listening on %s:%d", self.bind, self.port)
            while True:
                sock, address = listener.accept()
                threading.Thread(target=self._client, args=(sock, address[0], context), daemon=True).start()
