import unittest
from capture.geometry import crop_box
from core.quality import negotiate
from unittest.mock import patch
from core.diagnostics import require_capture_memory

class QualityGeometryTests(unittest.TestCase):
    def test_client_only(self):
        self.assertEqual(crop_box(1280,720,(10,20,1280,720),[]),(0,0,1280,720))
    def test_scaled_frame(self):
        self.assertEqual(crop_box(1500,900,(10,20,980,560),[(0,0,1000,600)]),(15,30,1485,870))
    def test_unknown_geometry(self):
        self.assertEqual(crop_box(1920,1080,(0,0,1280,720),[]),(0,0,1920,1080))
    def test_quality_limits(self):
        self.assertEqual(negotiate({"size":"2160p","fps":120,"mbps":50},"1080p",60,12),(1920,1080,60,12))
        self.assertEqual(negotiate({"size":[],"fps":True,"mbps":-1}),(1280,720,30,6))
    def test_memory_guard(self):
        with patch("core.diagnostics.memory_status",return_value={"commit_available":1024}):
            with self.assertRaises(OSError):
                require_capture_memory()
