import socket
import ssl
import tempfile
import threading
import unittest

from client.main import connect
from security.identity import ensure_identity


class ClientConnectionTests(unittest.TestCase):
    def test_tls_pin_accepts_host_and_rejects_wrong_host(self):
        with tempfile.TemporaryDirectory() as directory:
            cert, key, fingerprint = ensure_identity(directory)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen(2)
                listener.settimeout(5)

                def serve():
                    for _ in range(2):
                        raw, _ = listener.accept()
                        with context.wrap_socket(raw, server_side=True) as conn:
                            conn.settimeout(5)
                            try:
                                data = conn.recv(1)
                            except OSError:
                                data = b""  # Client may close without TLS close_notify.
                            self.assertEqual(data, b"")  # No PIN or token is sent.

                thread = threading.Thread(target=serve)
                thread.start()
                with connect("127.0.0.1", listener.getsockname()[1], fingerprint):
                    pass
                with self.assertRaises(ssl.SSLError):
                    connect("127.0.0.1", listener.getsockname()[1], "0" * 64)
                thread.join(timeout=6)
                self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
