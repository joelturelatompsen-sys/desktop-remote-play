"""Bounded full-duplex TLS transport. Exactly one thread touches the socket."""
import collections
import json
import logging
import queue
import struct
import threading
import time
import ssl

from core.protocol import JSON, MEDIA, AUDIO, MAX_SIZE, ProtocolError

LOG = logging.getLogger(__name__)


class Outbox:
    def __init__(self, limit):
        self.limit = limit
        self.items = collections.deque()
        self.lock = threading.Lock()

    def put(self, kind, payload):
        with self.lock:
            if kind == AUDIO:
                audio_indices = [i for i,(k,_) in enumerate(self.items) if k == AUDIO]
                if len(audio_indices) >= 4:
                    del self.items[audio_indices[0]]
                if len(self.items) >= self.limit:
                    return
            if kind == JSON and isinstance(payload, dict) and self.items:
                last_kind, last = self.items[-1]
                if (last_kind == JSON and isinstance(last, dict)
                        and payload.get("type") == last.get("type") == "input"):
                    action = payload.get("action")
                    if action == last.get("action") == "move":
                        self.items[-1] = (kind, dict(payload))
                        return
                    if action == last.get("action") == "relative":
                        dx, dy = last["dx"] + payload["dx"], last["dy"] + payload["dy"]
                        if abs(dx) <= 32767 and abs(dy) <= 32767:
                            self.items[-1] = (kind, dict(payload, dx=dx, dy=dy))
                            return
            if len(self.items) >= self.limit:
                raise queue.Full
            self.items.append((kind, dict(payload) if isinstance(payload, dict) else payload))

    def get(self):
        with self.lock:
            return self.items.popleft() if self.items else None


def encode(kind, payload):
    if isinstance(payload, dict):
        payload = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if kind not in (JSON, MEDIA, AUDIO) or len(payload) > MAX_SIZE:
        raise ProtocolError("invalid outgoing frame")
    return struct.pack("!BI", kind, len(payload)) + payload


class FrameReader:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        while len(self.buffer) >= 5:
            kind, size = struct.unpack_from("!BI", self.buffer)
            if kind not in (JSON, MEDIA, AUDIO) or size > MAX_SIZE:
                raise ProtocolError("invalid incoming frame")
            if len(self.buffer) < size + 5:
                return
            payload = bytes(self.buffer[5:size + 5])
            del self.buffer[:size + 5]
            yield kind, payload


class Wire:
    def __init__(self, sock, *, heartbeat=False, idle=90, outgoing=128, incoming=128):
        self.sock = sock
        self.heartbeat = heartbeat
        self.idle = idle
        self.outbox = Outbox(outgoing)
        self.inbox = queue.Queue(incoming)
        self.stop = threading.Event()
        self.done = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self._run, name="tls-io", daemon=True)

    def start(self):
        self.thread.start()
        return self

    def submit(self, kind, payload, wait=0):
        deadline = time.monotonic() + wait
        while not self.stop.is_set():
            try:
                self.outbox.put(kind, payload)
                return
            except queue.Full:
                if time.monotonic() >= deadline:
                    self.stop.set()
                    raise BufferError("outgoing queue congested; restarting session")
                self.stop.wait(.001)
        raise EOFError("session closed")

    def close(self):
        self.stop.set()
        self.thread.join(3)

    def _run(self):
        pending = None
        reader = FrameReader()
        frames = iter(())
        held = None
        now = last_rx = last_tx = last_beat = time.monotonic()
        try:
            self.sock.setblocking(False)
            while not self.stop.is_set():
                now = time.monotonic()
                if held is None and now - last_rx > self.idle:
                    raise TimeoutError("no incoming session traffic")
                if pending is None:
                    if self.heartbeat and now - last_beat >= 1:
                        item = (JSON, {"type": "heartbeat", "sent": now})
                        last_beat = now
                    else:
                        item = self.outbox.get()
                    if item is not None:
                        pending = memoryview(encode(*item))
                        last_tx = now
                progress = False
                if pending is not None:
                    try:
                        count = self.sock.send(pending)
                        if count <= 0:
                            raise EOFError("socket write closed")
                        pending = pending[count:] if count < len(pending) else None
                        progress = True
                        last_tx = now
                    except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                        if now - last_tx > 30:
                            raise TimeoutError("socket write stalled")
                # Never drop bytes from a compressed stream. Stop reading when
                # the consumer is behind; TCP propagates bounded backpressure.
                for _ in range(64):
                    if held is None:
                        held = next(frames, None)
                    if held is None:
                        break
                    try:
                        self.inbox.put_nowait(held)
                    except queue.Full:
                        break
                    held = None
                    progress = True
                if held is None:
                    held = next(frames, None)
                if held is None and not self.inbox.full():
                    try:
                        data = self.sock.recv(65536)
                        if not data:
                            raise EOFError("peer closed")
                        last_rx = now
                        progress = True
                        frames = reader.feed(data)
                        # Drain this generator before feeding additional bytes.
                        held = next(frames, None)
                    except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                        pass
                elif held is not None:
                    last_rx = now
                if not progress:
                    self.stop.wait(.001)
        except Exception as exc:
            self.error = exc
            if not self.stop.is_set():
                LOG.info("TLS session ended: %s", exc)
        finally:
            self.stop.set()
            try:
                self.sock.close()
            finally:
                self.done.set()


def write_all(pipe, payload):
    """Unbuffered pipe writes may legally consume only part of a payload."""
    view = memoryview(payload)
    while view:
        count = pipe.write(view)
        if not count or count > len(view):
            raise BrokenPipeError("decoder pipe made no progress")
        view = view[count:]
