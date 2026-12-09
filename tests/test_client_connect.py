import socket
import ssl
import tempfile
import threading
import unittest

from client.main import connect
from security.identity import ensure_identity


class ClientConnectionTests(unittest.TestCase):
    def _exercise(self, expected_matches):
        with tempfile.TemporaryDirectory() as directory:
            cert, key, fingerprint = ensure_identity(directory)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                listener.settimeout(5)
                received = []
                server_errors = []

                def serve():
                    try:
                        raw, _ = listener.accept()
                        with context.wrap_socket(raw, server_side=True) as conn:
                            conn.settimeout(5)
                            if expected_matches:
                                conn.sendall(b"x")  # Let the client finish the handshake.
                            try:
                                received.append(conn.recv(1))
                            except OSError:
                                received.append(b"")
                    except ConnectionAbortedError as exc:
                        if expected_matches:
                            server_errors.append(exc)

                thread = threading.Thread(target=serve)
                thread.start()
                if expected_matches:
                    with connect("127.0.0.1", listener.getsockname()[1], fingerprint) as conn:
                        self.assertEqual(conn.recv(1), b"x")
                else:
                    with self.assertRaises(ssl.SSLError):
                        connect("127.0.0.1", listener.getsockname()[1], "0" * 64)
                thread.join(timeout=6)
                self.assertFalse(thread.is_alive())
                self.assertEqual(server_errors, [])
                self.assertTrue(all(data == b"" for data in received))

    def test_valid_host_certificate(self):
        self._exercise(True)

    def test_wrong_host_certificate_is_rejected(self):
        self._exercise(False)


if __name__ == "__main__":
    unittest.main()
