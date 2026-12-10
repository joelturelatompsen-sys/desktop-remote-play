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
from core.protocol import JSON, MEDIA, AUDIO, parse_json, recv_frame, send_frame, send_json, ProtocolError
from host.windows import dispatch, find_process, find_processes, find_window, foreground_owned, window_bounds
from core.session import Wire
from core.diagnostics import stop_process
from core.quality import negotiate
from core.audio import Loopback
from host.windows import release_inputs, target_focused
from security.identity import load_json, save_json, token_digest

LOG = logging.getLogger(__name__)


class Server:
    def __init__(self, directory, executable, bind, port, cert, key, pairing=False,
                 capture_executable=None, capture_mode="auto", encoder="auto",
                 max_size="2160p", max_fps=120, max_mbps=50, audio_enabled=True):
        self.directory = Path(directory)
        self.executable = os.path.realpath(executable)
        self.capture_executable = os.path.realpath(capture_executable or executable)
        self.capture_mode = capture_mode
        self.encoder = encoder
        self.max_size,self.max_fps,self.max_mbps = max_size,max_fps,max_mbps
        self.audio_enabled = audio_enabled
        self.stream_info = {}
        self.failed_encoders = set()
        self.bind, self.port = bind, port
        self.cert, self.key = cert, key
        self.pin = f"{secrets.randbelow(1_000_000):06d}" if pairing else None
        self.pin_expires = time.monotonic() + 300
        self.lock = threading.Lock()
        self.failures = {}
        self.pair_failures = []
        self.auth_lock = threading.Lock()
        self.shutdown = threading.Event()
        self.disconnect = threading.Event()
        self.active_ip = None
        self.status = 'Stopped'
        self.connections = threading.BoundedSemaphore(24)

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
        for _ in range(900):
            for pid in find_processes(self.capture_executable):
                window = find_window(pid)
                if window:
                    return pid, window
            if self.shutdown.wait(0.1) or self.disconnect.is_set():
                raise RuntimeError('Session cancelled')
        raise RuntimeError("Configured game has no visible window after 90 seconds; open it on the Host")

    def _allowed(self, ip):
        now = time.monotonic()
        # Bound per-address state even when exposed to untrusted networks.
        for address in tuple(self.failures):
            recent = [t for t in self.failures[address] if now - t < 60]
            if recent:
                self.failures[address] = recent
            else:
                del self.failures[address]
        return len(self.failures.get(ip, ())) < 5 and (ip in self.failures or len(self.failures) < 4096)

    def _client(self, raw, ip, tls):
        with raw:
            raw.settimeout(15)
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            raw.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            raw.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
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
                    if hello.get("type") == "probe":
                        send_json(conn, {"type": "probe", "version": 3, "busy": self.lock.locked()})
                        return
                    if hello.get("type") == "pair":
                        with self.auth_lock:
                            self._pair(conn, hello, ip)
                        return
                    if hello.get("type") == "auth" and hello.get("version") != 3:
                        send_json(conn, {"type": "error", "code": "version", "message": "Update Host and Client to protocol 3"})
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
        now = time.monotonic()
        self.pair_failures = [t for t in self.pair_failures if now-t < 60]
        if len(self.pair_failures) >= 20:
            send_json(conn, {"type":"error","code":"auth","message":"Too many pairing attempts; wait one minute"})
            return
        pin = hello.get("pin")
        if not self.pin or time.monotonic() > self.pin_expires or not isinstance(pin, str) or not hmac.compare_digest(pin, self.pin):
            self.pair_failures.append(now)
            send_json(conn, {"type": "error", "code": "auth", "message": "Invalid or expired PIN; generate a new PIN on Host"})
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
        audio = None
        wire = None
        media_thread = None
        media_stop = None
        media_done = None
        media_sent = None
        pressed_keys, pressed_buttons = set(), set()
        bounds = None
        try:
            self.status = "Waiting for game window"
            send_json(conn, {"type": "status", "message": self.status})
            pid, (hwnd, title) = self._window()
            width,height,fps,mbps = negotiate(hello.get("quality"),self.max_size,self.max_fps,self.max_mbps)
            self.failed_encoders.clear()
            capture_backend = self.capture_mode
            self.stream_info = {"width":width,"height":height,"fps":fps,"mbps":mbps,"title":title}
            audio_requested = self.audio_enabled and hello.get("audio") is True
            send_json(conn, {"type": "ready", "audio": audio_requested, "version": 3, "width": width, "height": height,
                             "fps": fps, "title": title, "codec": "h264/mpegts"})
            wire = Wire(conn, outgoing=12, incoming=256).start()

            def halt():
                nonlocal process, media_thread, audio
                if audio:
                    try:
                        audio.close()
                    except Exception:
                        LOG.exception('Audio cleanup failed')
                    audio = None
                if media_stop:
                    media_stop.set()
                if process:
                    stop_process(process, "capture")
                if media_thread:
                    media_thread.join(timeout=3)
                    if media_thread.is_alive():
                        wire.stop.set()
                        raise RuntimeError("Capture writer did not stop")
                process = None
                media_thread = None

            def begin():
                nonlocal process, media_thread, media_stop, media_done, media_sent, bounds, audio
                bounds = window_bounds(hwnd) if capture_backend == "desktop" else None
                self.status = "Starting capture"
                wire.submit(JSON, {"type": "status", "message": self.status}, wait=5)
                process = start_capture(hwnd, width, height, fps, f"{mbps}M", bounds=bounds,
                                        backend=capture_backend, preferred=self.encoder, pid=pid,
                                        excluded=tuple(sorted(self.failed_encoders)))
                media_stop, media_done, media_sent = threading.Event(), threading.Event(), threading.Event()
                current, stopping, finished, sent = process, media_stop, media_done, media_sent
                wire.submit(JSON, {"type": "stream", "encoder": current.encoder, "capture": current.backend}, wait=5)
                LOG.info("Capture started: %s / %s %sx%s @%s %s Mbps", current.backend, current.encoder, width, height, fps, mbps)

                def pump():
                    try:
                        while not stopping.is_set() and not wire.stop.is_set():
                            chunk = current.stdout.read(4096)
                            if not chunk or stopping.is_set():
                                break
                            # Keep TLS/control alive under temporary congestion.
                            wire.submit(MEDIA, chunk, wait=.75)
                            sent.set()
                    except Exception:
                        if not stopping.is_set() and not wire.stop.is_set():
                            LOG.exception("Capture stream ended")
                    finally:
                        finished.set()
                media_thread = threading.Thread(target=pump, name="capture-media", daemon=True)
                media_thread.start()
                self.stream_info.update(encoder=current.encoder,capture=current.backend)
                self.status = "Waiting for first video packet"
                if audio_requested:
                    try:
                        audio = Loopback(lambda packet: wire.submit(AUDIO,packet))
                        self.stream_info["audio"] = audio.device
                        wire.submit(JSON,{"type":"audio_status","active":True,"message":audio.device},wait=.75)
                    except Exception as exc:
                        LOG.warning("WASAPI audio unavailable: %s",exc)
                        self.stream_info["audio"] = "Unavailable: "+str(exc)[:100]
                        wire.submit(JSON,{"type":"audio_status","active":False,"message":str(exc)[:180]},wait=.75)

            focused = None
            paused = False
            last_check = last_auth = 0
            attempts = 0
            retry_at = 0
            while not (wire.stop.is_set() or self.shutdown.is_set() or self.disconnect.is_set()):
                now = time.monotonic()
                if now - last_check >= .1:
                    last_check = now
                    current = target_focused(pid, hwnd)
                    if current != focused:
                        if not current:
                            release_inputs(pressed_keys, pressed_buttons)
                        focused = current
                        wire.submit(JSON, {"type": "focus", "active": focused}, wait=5)
                    if capture_backend == "desktop" and (not current or (process and window_bounds(hwnd) != bounds)):
                        if process:
                            halt()
                        if not paused:
                            self.status = "Paused: focus the game on Host"
                            wire.submit(JSON, {"type": "paused", "message": self.status}, wait=5)
                            paused = True
                    else:
                        if process and media_done.is_set():
                            failed = process.encoder
                            component = process.failed_component()
                            if component == "capture" and self.capture_mode == "auto" and process.backend == "wgc":
                                capture_backend = "window"
                            elif component == "encoder" and failed != "libx264":
                                self.failed_encoders.add(failed)
                            halt()
                            attempts += 1
                            retry_at = now + min(2**min(attempts,5),30)
                            wire.submit(JSON, {"type": "paused", "message": "Capture stopped; restarting"}, wait=5)
                            paused = True
                        if not process and now >= retry_at:
                            try:
                                begin()
                                paused = False
                            except Exception as exc:
                                LOG.exception("Capture startup failed")
                                halt()
                                attempts += 1
                                retry_at = now + (30 if getattr(exc,"winerror",None)==1455 or getattr(exc,"errno",None)==1455 else min(2**min(attempts,5),30))
                                self.status = "Capture failed: " + str(exc)[:240]
                                wire.submit(JSON, {"type": "paused", "message": self.status}, wait=5)
                                paused = True
                        if process and media_sent.is_set():
                            self.status = "Streaming"
                            attempts = 0
                if now - last_auth >= 2:
                    last_auth = now
                    if digest not in load_json(self.directory / "devices.json", {}):
                        raise PermissionError("Device revoked")
                try:
                    kind, payload = wire.inbox.get(timeout=.005)
                except queue.Empty:
                    continue
                if kind != JSON:
                    raise ProtocolError("only control messages accepted")
                event = parse_json(payload)
                if event.get("type") == "bye":
                    break
                if event.get("type") == "heartbeat":
                    wire.submit(JSON, {"type": "pong", "sent": event.get("sent")}, wait=5)
                if event.get("type") == "input":
                    if event.get("action") == "release" or not target_focused(pid, hwnd):
                        release_inputs(pressed_keys, pressed_buttons)
                        continue
                    if event.get("action") == "button" and event.get("down") is False and (type(event.get("button")) is not int or event.get("button") not in pressed_buttons):
                        continue
                    if event.get("action") == "key" and event.get("down") is False and (type(event.get("vk")) is not int or event.get("vk") not in pressed_keys):
                        continue
                    accepted = dispatch(event, pid, hwnd)
                    if accepted and event.get("action") == "key":
                        (pressed_keys.add if event["down"] else pressed_keys.discard)(event["vk"])
                    if accepted and event.get("action") == "button":
                        (pressed_buttons.add if event["down"] else pressed_buttons.discard)(event["button"])
        except PermissionError:
            LOG.info("Active device revoked")
        except Exception as exc:
            LOG.exception("Session stopped")
            if wire is None:
                try:
                    send_json(conn, {"type": "error", "code": "start", "message": str(exc)[:240]})
                except OSError:
                    pass
        finally:
            if media_stop:
                media_stop.set()
            if audio:
                try:
                    audio.close()
                except Exception:
                    LOG.exception('Audio cleanup failed')
            if wire:
                wire.close()
            release_inputs(pressed_keys, pressed_buttons)
            stop_process(process, "capture")
            if media_thread:
                media_thread.join(timeout=3)
            self.stream_info = {}
            self.status = "Listening"

    def _serve_client(self, sock, ip, context):
        try:
            self._client(sock, ip, context)
        finally:
            self.connections.release()

    def serve(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.cert, self.key)
        family = socket.AF_INET6 if ":" in self.bind else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6 and self.bind == "::":
                listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            listener.bind((self.bind, self.port))
            listener.listen(24)
            self.status = "Listening"
            listener.settimeout(.5)
            LOG.info("Listening on %s:%d", self.bind, self.port)
            while not self.shutdown.is_set():
                try:
                    sock, address = listener.accept()
                except TimeoutError:
                    continue
                if not self.connections.acquire(blocking=False):
                    sock.close()
                    continue
                threading.Thread(target=self._serve_client, args=(sock, address[0], context), daemon=True).start()
        self.disconnect.set()
        if self.lock.acquire(timeout=25):
            self.lock.release()
        self.status = "Stopped"
