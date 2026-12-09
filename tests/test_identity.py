import tempfile
import unittest
from pathlib import Path

from security.identity import ensure_identity, load_json, save_json, token_digest


class IdentityTests(unittest.TestCase):
    def test_persistent_certificate_and_device_store(self):
        with tempfile.TemporaryDirectory() as root:
            first = ensure_identity(root)
            self.assertEqual(first, ensure_identity(root))
            self.assertEqual(len(first[2]), 64)
            path = Path(root) / "devices.json"
            digest = token_digest("ab" * 32)
            save_json(path, {digest: {"name": "test"}})
            self.assertEqual(load_json(path, {})[digest]["name"], "test")


if __name__ == "__main__":
    unittest.main()
