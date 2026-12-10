import queue
import socket
import time
import unittest

from core.protocol import JSON, MEDIA, ProtocolError, MAX_SIZE
from core.session import FrameReader, Outbox, Wire, encode, write_all


class TransportTests(unittest.TestCase):
    def test_fragmentation_and_multiple_messages(self):
        parser = FrameReader()
        raw = encode(JSON, {"type": "heartbeat"}) + encode(MEDIA, b"abc")
        result = []
        for byte in raw:
            result.extend(parser.feed(bytes([byte])))
        self.assertEqual(result, [(JSON, b'{"type":"heartbeat"}'), (MEDIA, b"abc")])

    def test_oversized_header(self):
        import struct
        with self.assertRaises(ProtocolError):
            list(FrameReader().feed(struct.pack("!BI", MEDIA, MAX_SIZE + 1)))

    def test_partial_pipe_writes(self):
        class Pipe:
            data = bytearray()
            def write(self, view):
                n = min(len(view), 3)
                self.data.extend(view[:n])
                return n
        pipe = Pipe()
        write_all(pipe, b"0123456789")
        self.assertEqual(pipe.data, b"0123456789")

    def test_relative_motion_does_not_cross_button_boundary(self):
        out = Outbox(4)
        for _ in range(10000):
            out.put(JSON, {"type": "input", "action": "relative", "dx": 1, "dy": -1})
        out.put(JSON, {"type": "input", "action": "button", "down": True})
        out.put(JSON, {"type": "input", "action": "relative", "dx": 5, "dy": 7})
        self.assertEqual(out.get()[1]["dx"], 10000)
        self.assertEqual(out.get()[1]["action"], "button")
        self.assertEqual(out.get()[1]["dx"], 5)

    def test_queue_overflow_does_not_silently_drop_buttons(self):
        out = Outbox(1)
        out.put(JSON, {"type": "input", "action": "key", "down": True})
        with self.assertRaises(queue.Full):
            out.put(JSON, {"type": "input", "action": "key", "down": False})

    def test_slow_consumer_preserves_all_media(self):
        a,b = socket.socketpair()
        left,right = Wire(a,outgoing=128).start(),Wire(b,incoming=2).start()
        try:
            for n in range(60):
                left.submit(MEDIA,bytes([n])*16384)
            time.sleep(.25)
            self.assertFalse(right.stop.is_set())
            for n in range(60):
                self.assertEqual(right.inbox.get(timeout=5),(MEDIA,bytes([n])*16384))
        finally:
            left.close()
            right.close()

    def test_full_duplex_and_peer_disconnect(self):
        a, b = socket.socketpair()
        left, right = Wire(a).start(), Wire(b).start()
        try:
            for n in range(50):
                left.submit(MEDIA, bytes([n]) * 16384)
                right.submit(JSON, {"n": n})
            for n in range(50):
                self.assertEqual(right.inbox.get(timeout=3), (MEDIA, bytes([n]) * 16384))
                self.assertEqual(left.inbox.get(timeout=3), (JSON, ('{"n":%d}' % n).encode()))
            right.close()
            self.assertTrue(left.done.wait(3))
        finally:
            left.close()
            right.close()
