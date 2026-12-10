"""Bounded binary framing: one byte kind, four bytes payload size, then payload."""
import json
import struct

JSON = 1
MEDIA = 2
AUDIO = 3
MAX_SIZE = 256 * 1024


class ProtocolError(Exception):
    pass


def read_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        part = sock.recv(count - len(data))
        if not part:
            raise EOFError("connection closed")
        data.extend(part)
    return bytes(data)


def send_frame(sock, kind, payload):
    if kind not in (JSON, MEDIA, AUDIO) or len(payload) > MAX_SIZE:
        raise ProtocolError("invalid outgoing frame")
    sock.sendall(struct.pack("!BI", kind, len(payload)) + payload)


def recv_frame(sock):
    kind, size = struct.unpack("!BI", read_exact(sock, 5))
    if kind not in (JSON, MEDIA, AUDIO) or size > MAX_SIZE:
        raise ProtocolError("invalid incoming frame")
    return kind, read_exact(sock, size)


def send_json(sock, message):
    send_frame(sock, JSON, json.dumps(message, separators=(",", ":")).encode("utf-8"))


def parse_json(payload):
    try:
        result = json.loads(payload)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError("invalid JSON") from exc
    if not isinstance(result, dict):
        raise ProtocolError("expected JSON object")
    return result
