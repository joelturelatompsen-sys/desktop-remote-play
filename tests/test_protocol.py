import socket
import struct
import threading
import unittest

from core.protocol import JSON, MAX_SIZE, ProtocolError, parse_json, read_exact, recv_frame, send_json


class ProtocolTests(unittest.TestCase):
    def test_fragmented_bidirectional_message(self):
        left, right = socket.socketpair()
        with left, right:
            def send():
                for byte in struct.pack("!BI", JSON, 7) + b'{"a":1}':
                    left.sendall(bytes([byte]))
            worker = threading.Thread(target=send)
            worker.start()
            kind, payload = recv_frame(right)
            worker.join()
            self.assertEqual(kind, JSON)
            self.assertEqual(parse_json(payload), {"a": 1})
            send_json(right, {"type": "heartbeat"})
            self.assertEqual(parse_json(recv_frame(left)[1]), {"type": "heartbeat"})

    def test_rejects_large_packet_before_allocating(self):
        left, right = socket.socketpair()
        with left, right:
            left.sendall(struct.pack("!BI", JSON, MAX_SIZE + 1))
            with self.assertRaises(ProtocolError):
                recv_frame(right)

    def test_truncated_packet(self):
        left, right = socket.socketpair()
        with left, right:
            left.sendall(b"hi")
            left.shutdown(socket.SHUT_WR)
            with self.assertRaises(EOFError):
                read_exact(right, 3)

    def test_rejects_nonobject(self):
        with self.assertRaises(ProtocolError):
            parse_json(b"[]")


if __name__ == "__main__":
    unittest.main()
