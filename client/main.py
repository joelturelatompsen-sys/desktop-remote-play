"""PIN pairing and pygame desktop viewing window with keyboard and mouse input."""
import argparse
import hashlib
import logging
import sys
import hmac
from pathlib import Path
import queue
import socket
import ssl
import subprocess
import threading
import time

from core.protocol import JSON, MEDIA, ProtocolError, parse_json, recv_frame, send_json
from core.session import Wire, write_all
from core.diagnostics import configure_logging, stop_process
from decoder.ffmpeg import start_decoder
from security.identity import load_json, save_json


def connect(host, port, fingerprint):
    expected = fingerprint.lower().replace(":", "")
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("Use the 64-character SHA-256 fingerprint shown on the host")
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # Explicit fingerprint pin replaces CA trust.
    raw = socket.create_connection((host, port), timeout=10)
    raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    try:
        conn = context.wrap_socket(raw, server_hostname=host)
        actual = hashlib.sha256(conn.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(actual, expected):
            conn.close()
            raise ssl.SSLError("Host fingerprint mismatch; no credentials were sent")
        conn.settimeout(75)
        return conn
    except BaseException:
        raw.close()
        raise


def expect_json(conn):
    kind, payload = recv_frame(conn)
    if kind != JSON:
        raise ProtocolError("expected JSON response")
    message = parse_json(payload)
    if message.get("type") == "error":
        raise RuntimeError(message.get("message", "host error"))
    return message


def pair(args):
    if not args.fingerprint or not args.pin:
        raise ValueError("pair requires --fingerprint and --pin from the host terminal")
    with connect(args.host, args.port, args.fingerprint) as conn:
        send_json(conn, {"type": "pair", "pin": args.pin})
        try:
            reply = expect_json(conn)
        except EOFError as exc:
            raise RuntimeError("Host closed pairing: check the PIN, its five-minute expiry and the host log") from exc
        if reply.get("type") != "paired" or not isinstance(reply.get("token"), str):
            raise ProtocolError("unexpected pairing response")
    config = load_json(args.data / "clients.json", {})
    config[f"{args.host}:{args.port}"] = {
        "fingerprint": args.fingerprint.lower().replace(":", ""), "token": reply["token"]}
    save_json(args.data / "clients.json", config)
    print("Paired successfully. You can now run: python -m client.main play --host", args.host)


def probe(args):
    """Verify reachability and the pinned TLS identity without sending credentials."""
    with connect(args.host, args.port, args.fingerprint):
        print(f"TCP/TLS connection OK: {args.host}:{args.port}")
        print("Host certificate fingerprint matches. No PIN or token was sent.")


LOG = logging.getLogger(__name__)


class PermanentError(RuntimeError):
    pass


class Playback:
    def __init__(self, args, profile):
        self.args, self.profile = args, profile
        self.cancel = threading.Event()
        self.lock = threading.Lock()
        self.wire = None
        self.status = "Connecting"
        self.ready = {}
        self.frame = None
        self.focused = False
        self.rtt = None
        self.reconnects = 0
        self.generation = 0
        self.thread = threading.Thread(target=self.run, name="playback", daemon=True)

    def send(self, **fields):
        with self.lock:
            wire = self.wire
        if wire is not None and (self.focused or fields.get("action") == "release"):
            try:
                wire.submit(JSON, {"type": "input", **fields})
            except (BufferError, EOFError):
                LOG.info("Input queue unavailable; restarting session")

    def run(self):
        delay = 1
        while not self.cancel.is_set():
            conn = None
            wire = None
            decoder = None
            reader = None
            guard = None
            stop = threading.Event()
            try:
                self.status = "Connecting" if not self.reconnects else "Reconnecting"
                conn = connect(self.args.host, self.args.port, self.profile["fingerprint"])
                self.status = "Authenticating / starting capture"
                send_json(conn, {"type": "auth", "version": 2, "token": self.profile["token"],
                                 "quality": {"size": self.args.size, "fps": self.args.fps, "mbps": self.args.mbps}})
                kind, payload = recv_frame(conn)
                if kind != JSON:
                    raise ProtocolError("Expected ready message")
                ready = parse_json(payload)
                if ready.get("type") == "error":
                    if ready.get("code") in ("auth", "version") or "Update" in ready.get("message", ""):
                        raise PermanentError(ready.get("message", "Authentication refused"))
                    raise RuntimeError(ready.get("message", "Host error"))
                if ready.get("type") != "ready" or ready.get("version") != 2:
                    raise PermanentError("Update both Host and Client to protocol 2")
                width, height = ready.get("width"), ready.get("height")
                if type(width) is not int or type(height) is not int or not (1 <= width <= 4096 and 1 <= height <= 2160):
                    raise ProtocolError("Invalid video size")
                decoder = start_decoder()
                wire = Wire(conn, heartbeat=True, outgoing=512, incoming=64).start()
                with self.lock:
                    self.ready = ready
                    self.frame = None
                    self.generation += 1
                    self.wire = wire
                self.focused = False
                self.status = "Starting video"

                def read_frames():
                    length = width * height * 3
                    try:
                        while not stop.is_set():
                            buffer = bytearray(length)
                            view = memoryview(buffer)
                            offset = 0
                            while offset < length:
                                n = decoder.stdout.readinto(view[offset:])
                                if not n:
                                    raise EOFError("Decoder output closed")
                                offset += n
                            with self.lock:
                                self.frame = (width, height, buffer)
                            self.status = "Streaming"
                    except Exception:
                        if not stop.is_set():
                            LOG.exception("Decoder output stopped")
                    finally:
                        stop.set()
                        wire.stop.set()

                reader = threading.Thread(target=read_frames, name="decoder-frames", daemon=True)
                reader.start()
                started = time.monotonic()
                def watchdog():
                    previous = None
                    last_frame_at = started
                    while not stop.wait(.1):
                        current = self.frame
                        if current is not previous:
                            previous = current
                            last_frame_at = time.monotonic()
                        if self.cancel.is_set() or wire.stop.is_set() or time.monotonic() - last_frame_at > 15:
                            wire.stop.set()
                            if decoder.poll() is None:
                                try:
                                    decoder.terminate()
                                except OSError:
                                    pass
                            return
                guard = threading.Thread(target=watchdog, name="decoder-watchdog", daemon=True)
                guard.start()
                last_media = time.monotonic()
                while not (self.cancel.is_set() or stop.is_set() or wire.stop.is_set()):
                    try:
                        kind, payload = wire.inbox.get(timeout=.1)
                    except queue.Empty:
                        if time.monotonic() - last_media > 12:
                            raise TimeoutError("No video received")
                        continue
                    if kind == MEDIA:
                        write_all(decoder.stdin, payload)
                        last_media = time.monotonic()
                        if self.frame is not None:
                            delay = 1
                    else:
                        message = parse_json(payload)
                        if message.get("type") == "focus":
                            self.focused = message.get("active") is True
                        elif message.get("type") == "pong":
                            sent = message.get("sent")
                            if type(sent) in (int, float):
                                self.rtt = max(0, (time.monotonic() - sent)*1000)
                if not self.cancel.is_set():
                    raise RuntimeError(str(wire.error or "Video or connection ended"))
            except (ssl.SSLError, PermanentError) as exc:
                self.status = "Error: " + str(exc)
                LOG.warning("Permanent connection error: %s", exc)
                return
            except Exception as exc:
                if not self.cancel.is_set():
                    self.status = "Reconnecting: " + str(exc)
                    LOG.exception("Playback interrupted")
            finally:
                stop.set()
                self.focused = False
                with self.lock:
                    self.wire = None
                if wire:
                    wire.close()
                elif conn:
                    conn.close()
                stop_process(decoder, "decoder")
                if reader:
                    reader.join(timeout=2)
                if guard:
                    guard.join(timeout=2)
            if self.cancel.wait(delay):
                break
            self.reconnects += 1
            delay = min(delay * 2, 15)


def display(args, profile):
    import pygame
    from input.keyboard import virtual_key
    pygame.init()
    screen = pygame.display.set_mode((1280, 720), pygame.RESIZABLE)
    pygame.display.set_caption("Desktop Remote Play")
    font = pygame.font.Font(None, 26)
    clock = pygame.time.Clock()
    session = Playback(args, profile)
    session.thread.start()
    keys, buttons = set(), set()
    captured = False
    fullscreen = False
    stats = False
    window_size = (1280, 720)
    last_frame = None
    scaled = None
    last_size = None
    generation = -1
    local_focus = True

    def release():
        nonlocal captured
        session.send(action="release")
        keys.clear()
        buttons.clear()
        captured = False
        pygame.event.set_grab(False)
        pygame.mouse.set_visible(True)

    def viewport():
        w, h = session.ready.get("width", 1280), session.ready.get("height", 720)
        sw, sh = screen.get_size()
        scale = min(sw / w, sh / h)
        dw, dh = max(1, round(w*scale)), max(1, round(h*scale))
        return pygame.Rect((sw-dw)//2, (sh-dh)//2, dw, dh)

    def coords(pos):
        rect = viewport()
        if not rect.collidepoint(pos):
            return None
        return {"x": (pos[0]-rect.x)/rect.width, "y": (pos[1]-rect.y)/rect.height}

    try:
        if args.fullscreen:
            fullscreen = True
            screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        while not session.cancel.is_set():
            if args.cancel_file and args.cancel_file.exists():
                break
            if generation != session.generation or not session.focused:
                if captured or keys or buttons:
                    release()
                generation = session.generation
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    session.cancel.set()
                    break
                if event.type == pygame.WINDOWFOCUSLOST:
                    local_focus = False
                    release()
                    continue
                if event.type == pygame.WINDOWFOCUSGAINED:
                    local_focus = True
                    continue
                if event.type == pygame.KEYDOWN:
                    ctrl = bool(event.mod & pygame.KMOD_CTRL)
                    alt = bool(event.mod & pygame.KMOD_ALT)
                    if ctrl and event.key == pygame.K_F12:
                        session.cancel.set()
                        break
                    if ctrl and alt and event.key in (pygame.K_m, pygame.K_f, pygame.K_s):
                        previous = captured
                        release()
                        if event.key == pygame.K_m and session.focused:
                            captured = not previous
                            pygame.event.set_grab(captured)
                            pygame.mouse.set_visible(not captured)
                            pygame.mouse.get_rel()
                        elif event.key == pygame.K_f:
                            if not fullscreen:
                                window_size = screen.get_size()
                            fullscreen = not fullscreen
                            screen = pygame.display.set_mode((0, 0) if fullscreen else window_size,
                                                             pygame.FULLSCREEN if fullscreen else pygame.RESIZABLE)
                        elif event.key == pygame.K_s:
                            stats = not stats
                        continue
                if not local_focus or not session.focused:
                    continue
                if event.type in (pygame.KEYDOWN, pygame.KEYUP):
                    vk = virtual_key(event.key)
                    if vk is not None:
                        down = event.type == pygame.KEYDOWN
                        if down != (vk in keys):
                            session.send(action="key", vk=vk, down=down)
                            (keys.add if down else keys.discard)(vk)
                elif event.type == pygame.MOUSEMOTION:
                    if captured:
                        dx, dy = event.rel
                        if dx or dy:
                            session.send(action="relative", dx=max(-32767,min(32767,dx)), dy=max(-32767,min(32767,dy)))
                    else:
                        pos = coords(event.pos)
                        if pos:
                            session.send(action="move", **pos)
                elif event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
                    button = {1:1, 2:2, 3:3, 6:6, 7:7}.get(event.button)
                    if button is None:
                        continue
                    down = event.type == pygame.MOUSEBUTTONDOWN
                    pos = {} if captured else coords(event.pos)
                    if not down and button in buttons:
                        session.send(action="button", button=button, down=False)
                        buttons.discard(button)
                    elif down and pos is not None:
                        session.send(action="button", button=button, down=True, **pos)
                        buttons.add(button)
                elif event.type == pygame.MOUSEWHEEL:
                    dx, dy = max(-10,min(10,event.x)), max(-10,min(10,event.y))
                    if captured:
                        session.send(action="relative_scroll", dx=dx, dy=dy)
                    else:
                        pos = coords(pygame.mouse.get_pos())
                        if pos:
                            session.send(action="scroll", delta=dy, horizontal=dx, **pos)
            frame = session.frame
            rect = viewport()
            size = rect.size
            if frame is not None and (frame is not last_frame or size != last_size):
                w, h, pixels = frame
                surface = pygame.image.frombuffer(pixels, (w,h), "RGB")
                scaled = pygame.transform.scale(surface, size) if size != (w,h) else surface
                last_frame, last_size = frame, size
            screen.fill((12,12,17))
            if scaled is not None:
                screen.blit(scaled, rect.topleft)
            if stats or session.status != "Streaming" or not session.focused:
                rtt = "N/D" if session.rtt is None else f"{session.rtt:.1f} ms"
                lines = [session.status, "Host input: " + ("active" if session.focused else "paused")]
                if stats:
                    lines += [f"RTT: {rtt} | reconnects: {session.reconnects}",
                              f"{session.ready.get('width','?')}x{session.ready.get('height','?')} | target FPS {session.ready.get('fps','?')}",
                              f"Encoder: {session.ready.get('encoder','N/D')} | capture: {session.ready.get('capture','N/D')}",
                              "Ctrl+Alt+M mouse | Ctrl+Alt+F fullscreen | Ctrl+F12 exit"]
                for index, line in enumerate(lines):
                    text = font.render(line[:140], True, (255,255,255), (20,20,20))
                    screen.blit(text, (10, 10+index*26))
            pygame.display.flip()
            clock.tick(120)
    finally:
        release()
        session.cancel.set()
        with session.lock:
            wire = session.wire
        if wire:
            wire.stop.set()
        session.thread.join(timeout=3)
        pygame.quit()


def main():
    if len(sys.argv) == 1:
        from ui.launcher import client_gui
        client_gui()
        return
    parser = argparse.ArgumentParser(description="Desktop Remote Play client")
    parser.add_argument("--data", type=Path, default=Path.home() / "DesktopRemotePlayClient")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("probe", "pair", "play"):
        p = sub.add_parser(command)
        p.add_argument("--host", required=True)
        p.add_argument("--port", type=int, default=47990)
        if command == "pair":
            p.add_argument("--fingerprint", required=True)
            p.add_argument("--pin", required=True)
        elif command == "probe":
            p.add_argument("--fingerprint", required=True)
        else:
            p.add_argument("--size", choices=("480p", "720p", "1080p", "1440p"), default="720p")
            p.add_argument("--fps", type=int, choices=(30,60,90,120), default=60)
            p.add_argument("--mbps", type=int, choices=range(2,51), metavar="2-50", default=10)
            p.add_argument("--fullscreen", action="store_true")
            p.add_argument("--cancel-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    configure_logging(args.data, 'client')
    try:
        if args.command == "probe":
            probe(args)
        elif args.command == "pair":
            pair(args)
        else:
            profile = load_json(args.data / "clients.json", {}).get(f"{args.host}:{args.port}")
            if not profile:
                parser.error("pair with this host first")
            display(args, profile)
    except TimeoutError:
        parser.exit(1, f"TCP/TLS timeout connecting to {args.host}:{args.port}; check port forwarding, firewall and CGNAT\n")
    except ConnectionRefusedError:
        parser.exit(1, f"Connection refused at {args.host}:{args.port}; check that the host is running and listening there\n")
    except (OSError, EOFError, RuntimeError, ProtocolError, ValueError) as exc:
        parser.exit(1, f"Connection failed: {exc}\n")


if __name__ == "__main__":
    main()
