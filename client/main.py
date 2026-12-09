"""PIN pairing and pygame desktop viewing window with keyboard and mouse input."""
import argparse
import hashlib
import hmac
from pathlib import Path
import queue
import socket
import ssl
import subprocess
import threading
import time

from core.protocol import JSON, MEDIA, ProtocolError, parse_json, recv_frame, send_json
from decoder.ffmpeg import start_decoder
from security.identity import load_json, save_json


def connect(host, port, fingerprint):
    expected = fingerprint.lower().replace(":", "")
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("Use the 64-character SHA-256 fingerprint shown on the host")
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # Explicit fingerprint pin replaces CA trust.
    raw = socket.create_connection((host, port), timeout=10)
    try:
        conn = context.wrap_socket(raw, server_hostname=host)
        actual = hashlib.sha256(conn.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(actual, expected):
            conn.close()
            raise ssl.SSLError("Host fingerprint mismatch; no credentials were sent")
        conn.settimeout(None)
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


def display(conn, ready):
    import pygame
    from input.keyboard import virtual_key

    width, height = ready["width"], ready["height"]
    if not (isinstance(width, int) and isinstance(height, int) and
            1 <= width <= 4096 and 1 <= height <= 4096):
        raise ProtocolError("invalid video size")
    decoder = start_decoder()
    frames = queue.Queue(maxsize=1)
    stopped = threading.Event()

    def receiver():
        try:
            while not stopped.is_set():
                kind, payload = recv_frame(conn)
                if kind != MEDIA:
                    raise ProtocolError("unexpected server message")
                decoder.stdin.write(payload)
        except (EOFError, OSError, ProtocolError, BrokenPipeError):
            stopped.set()
        finally:
            try:
                decoder.stdin.close()
            except OSError:
                pass

    def reader():
        length = width * height * 3
        try:
            while not stopped.is_set():
                buffer = bytearray(length)
                view = memoryview(buffer)
                offset = 0
                while offset < length:
                    n = decoder.stdout.readinto(view[offset:])
                    if not n:
                        stopped.set()
                        return
                    offset += n
                if frames.full():
                    try:
                        frames.get_nowait()
                    except queue.Empty:
                        pass
                frames.put_nowait(bytes(buffer))
        except (OSError, queue.Full):
            stopped.set()

    threading.Thread(target=receiver, daemon=True).start()
    threading.Thread(target=reader, daemon=True).start()
    pygame.init()
    screen = pygame.display.set_mode((width, height), pygame.RESIZABLE)
    pygame.display.set_caption(f"Remote Play — {ready.get('title', 'Application')}")
    clock = pygame.time.Clock()
    latest = None
    last_beat = 0
    last_move = 0
    down_keys = set()
    down_buttons = set()

    def coordinates(pos):
        sw, sh = screen.get_size()
        scale = min(sw / width, sh / height)
        dw, dh = round(width * scale), round(height * scale)
        ox, oy = (sw - dw) // 2, (sh - dh) // 2
        return (min(1.0, max(0.0, (pos[0] - ox) / dw)),
                min(1.0, max(0.0, (pos[1] - oy) / dh)))

    def send_input(**fields):
        try:
            send_json(conn, {"type": "input", **fields})
        except OSError:
            stopped.set()

    try:
        while not stopped.is_set():
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    stopped.set()
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_F12 and event.mod & pygame.KMOD_CTRL:
                        stopped.set()
                        continue
                    vk = virtual_key(event.key)
                    if vk is not None and vk not in down_keys:
                        send_input(action="key", vk=vk, down=True)
                        down_keys.add(vk)
                elif event.type == pygame.KEYUP:
                    vk = virtual_key(event.key)
                    if vk is not None and vk in down_keys:
                        send_input(action="key", vk=vk, down=False)
                        down_keys.discard(vk)
                elif event.type == pygame.WINDOWFOCUSLOST:
                    for vk in down_keys:
                        send_input(action="key", vk=vk, down=False)
                    down_keys.clear()
                    for button in down_buttons:
                        send_input(action="button", button=button, down=False,
                                   x=0.5, y=0.5)
                    down_buttons.clear()
                elif event.type == pygame.MOUSEMOTION and time.monotonic() - last_move > 0.008:
                    x, y = coordinates(event.pos)
                    send_input(action="move", x=x, y=y)
                    last_move = time.monotonic()
                elif event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
                    x, y = coordinates(event.pos)
                    if event.button in (1, 2, 3):
                        down = event.type == pygame.MOUSEBUTTONDOWN
                        send_input(action="button", button=event.button, down=down, x=x, y=y)
                        (down_buttons.add if down else down_buttons.discard)(event.button)
                    elif event.button in (4, 5) and event.type == pygame.MOUSEBUTTONDOWN:
                        send_input(action="scroll", delta=1 if event.button == 4 else -1,
                                   x=x, y=y)
                elif event.type == pygame.MOUSEWHEEL:
                    x, y = coordinates(pygame.mouse.get_pos())
                    send_input(action="scroll", delta=max(-10, min(10, event.y)), x=x, y=y)
            try:
                while True:
                    latest = frames.get_nowait()
            except queue.Empty:
                pass
            screen.fill((12, 12, 17))
            if latest:
                frame = pygame.image.frombuffer(latest, (width, height), "RGB")
                sw, sh = screen.get_size()
                scale = min(sw / width, sh / height)
                dw, dh = round(width * scale), round(height * scale)
                screen.blit(pygame.transform.scale(frame, (dw, dh)), ((sw - dw)//2, (sh - dh)//2))
            pygame.display.flip()
            if time.monotonic() - last_beat > 3:
                send_json(conn, {"type": "heartbeat"})
                last_beat = time.monotonic()
            clock.tick(60)
    finally:
        stopped.set()
        try:
            send_json(conn, {"type": "bye"})
        except OSError:
            pass
        conn.close()
        decoder.terminate()
        try:
            decoder.wait(timeout=2)
        except subprocess.TimeoutExpired:
            decoder.kill()
        pygame.quit()


def main():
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
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    try:
        if args.command == "probe":
            probe(args)
        elif args.command == "pair":
            pair(args)
        else:
            profile = load_json(args.data / "clients.json", {}).get(f"{args.host}:{args.port}")
            if not profile:
                parser.error("pair with this host first")
            with connect(args.host, args.port, profile["fingerprint"]) as conn:
                send_json(conn, {"type": "auth", "token": profile["token"]})
                ready = expect_json(conn)
                if ready.get("type") != "ready":
                    raise ProtocolError("host did not start a stream")
                display(conn, ready)
    except TimeoutError:
        parser.exit(1, f"TCP/TLS timeout connecting to {args.host}:{args.port}; check port forwarding, firewall and CGNAT\n")
    except ConnectionRefusedError:
        parser.exit(1, f"Connection refused at {args.host}:{args.port}; check that the host is running and listening there\n")
    except (OSError, EOFError, RuntimeError, ProtocolError, ValueError) as exc:
        parser.exit(1, f"Connection failed: {exc}\n")


if __name__ == "__main__":
    main()
