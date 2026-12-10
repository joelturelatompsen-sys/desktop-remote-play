import unittest
from core.audio import PCMBuffer, PCMConverter, PACKET
from core.protocol import AUDIO, MEDIA, JSON
from core.session import Outbox, FrameReader, encode

class AudioTests(unittest.TestCase):
    def test_pcm_buffer_bounds_and_reprime(self):
        b = PCMBuffer(target=2,maximum=4)
        b.feed(b"\x01"*PACKET)
        self.assertEqual(b.read(480),bytes(PACKET))
        for n in range(2,8):
            b.feed(bytes([n])*PACKET)
        self.assertEqual(b.read(480),bytes([4])*PACKET)
        self.assertGreater(b.dropped,0)
        for _ in range(3):
            b.read(480)
        self.assertEqual(b.read(480),bytes(PACKET))
        self.assertEqual(b.underruns,1)
    def test_resample_mono(self):
        c = PCMConverter(24000,1)
        packets = list(c.feed(b"\x01\x00"*480))
        self.assertEqual(len(packets),1)
        self.assertEqual(packets[0],b"\x01\x00"*960)
    def test_audio_does_not_drop_video_or_input(self):
        q = Outbox(6)
        q.put(JSON,{"type":"stream"})
        q.put(MEDIA,b"video")
        for i in range(10):
            q.put(AUDIO,bytes([i])*PACKET)
        self.assertEqual(q.get()[0],JSON)
        self.assertEqual(q.get(),(MEDIA,b"video"))
        self.assertEqual(q.get(),(AUDIO,bytes([6])*PACKET))
    def test_audio_framing(self):
        data = bytes(PACKET)
        self.assertEqual(list(FrameReader().feed(encode(AUDIO,data))),[(AUDIO,data)])
