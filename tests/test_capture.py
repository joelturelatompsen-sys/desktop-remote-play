import unittest
from unittest.mock import patch

from capture.ffmpeg import start_capture


class CaptureTests(unittest.TestCase):
    @patch("capture.ffmpeg.require_capture_memory")
    @patch("capture.ffmpeg.monitor_stderr", side_effect=lambda process, _: process)
    @patch("capture.ffmpeg.subprocess.Popen")
    @patch("capture.ffmpeg.shutil.which", return_value="ffmpeg")
    def test_desktop_region_uses_screen_coordinates(self, _which, popen, _monitor, _memory):
        start_capture(123, 1280, 720, 30, "5M", bounds=(200, 100, 1920, 1080))
        command = popen.call_args.args[0]
        self.assertEqual(command[command.index("-offset_x"):command.index("-filter_threads")],
                         ["-offset_x", "200", "-offset_y", "100", "-video_size", "1920x1080", "-i", "desktop"])


if __name__ == "__main__":
    unittest.main()
