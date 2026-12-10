import unittest
from unittest.mock import patch

from network.server import Server


class LauncherTests(unittest.TestCase):
    def test_captures_game_process_instead_of_launcher(self):
        server = Server(".", "launcher.exe", "127.0.0.1", 47990, "cert", "key",
                        capture_executable="game.exe")
        with patch("network.server.find_processes", return_value=[42]), \
             patch("network.server.find_window", return_value=(1234, "Game")), \
             patch("network.server.subprocess.Popen") as start:
            self.assertEqual(server._window(), (42, (1234, "Game")))
            start.assert_not_called()

    def test_only_launcher_is_started(self):
        server = Server(".", "launcher.exe", "127.0.0.1", 47990, "cert", "key",
                        capture_executable="game.exe")
        captures = iter([[], [42]])
        with patch("network.server.find_processes", side_effect=lambda _: next(captures)), \
             patch("network.server.find_process", return_value=None), \
             patch("network.server.find_window", return_value=(1234, "Game")), \
             patch("network.server.subprocess.Popen") as start:
            self.assertEqual(server._window(), (42, (1234, "Game")))
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0], [server.executable])

    def test_uses_visible_second_instance(self):
        server = Server(".", "game.exe", "127.0.0.1", 47990, "cert", "key")
        with patch("network.server.find_processes", return_value=[7, 42]), \
             patch("network.server.find_window", side_effect=lambda pid: (1234, "Game") if pid == 42 else None), \
             patch("network.server.subprocess.Popen") as start:
            self.assertEqual(server._window(), (42, (1234, "Game")))
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
