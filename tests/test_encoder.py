import unittest
from unittest.mock import patch

from encoder.h264 import choose, arguments


class EncoderTests(unittest.TestCase):
    @patch("encoder.h264.probe", side_effect=[False,False,True])
    def test_probes_until_working_encoder(self, probe):
        self.assertEqual(choose("ffmpeg",1920,1080,60,"10M"),"h264_qsv")
        self.assertEqual(probe.call_count,3)

    @patch("encoder.h264.probe", side_effect=[False,True])
    def test_amf_fallback(self, probe):
        self.assertEqual(choose("ffmpeg",1280,720,60,"10M","h264_amf"),"libx264")

    def test_no_b_frames(self):
        for name in ("h264_amf","h264_nvenc","h264_qsv","libx264"):
            options = arguments(name,60,"10M")
            self.assertEqual(options[options.index("-bf")+1],"0")
