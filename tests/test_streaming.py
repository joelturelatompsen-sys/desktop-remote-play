"""Actual TLS + FFmpeg H.264 transport/decode, without needing a GPU or GUI."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from argparse import Namespace
from unittest.mock import patch

from capture.ffmpeg import Pipeline
from client.main import Playback, pair, probe, resolve_profile
from core.diagnostics import find_ffmpeg, monitor_stderr
from core.audio import PACKET
from network.server import Server
from security.identity import ensure_identity


class StreamingTests(unittest.TestCase):
    def test_pair_probe_video_pause_resume(self):
        self.exercise("127.0.0.1", reconnect=True)

    def test_lan_interface_stream(self):
        # UDP connect selects a local interface without sending any packets.
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            try:
                sock.connect(("192.0.2.1",9))
                address = sock.getsockname()[0]
            except OSError:
                self.skipTest("No routed IPv4 interface")
        if address.startswith("127."):
            self.skipTest("No non-loopback IPv4 interface")
        self.exercise(address)

    def exercise(self, address, reconnect=False):
        ffmpeg = find_ffmpeg()
        if not (Path(ffmpeg).is_file() or shutil.which(ffmpeg)):
            if os.environ.get("DRP_REQUIRE_STREAM_TEST"):
                self.fail("FFmpeg required for CI integration")
            self.skipTest("FFmpeg unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host_dir, client_dir = root/"host", root/"client"
            host_dir.mkdir()
            client_dir.mkdir()
            cert,key,fp = ensure_identity(host_dir)
            with socket.socket() as s:
                s.bind(("0.0.0.0",0))
                port = s.getsockname()[1]
            server = Server(host_dir,"game.exe","0.0.0.0",port,cert,key,True,capture_mode="desktop",encoder="libx264")
            focused = threading.Event()
            focused.set()
            processes = []
            audio_received = []
            inputs = []
            class FakeLoopback:
                device = 'Synthetic audio'
                def __init__(self,send):
                    self.stop = threading.Event()
                    def run():
                        while not self.stop.wait(.01):
                            try:
                                send(b'\x01\x00'*(PACKET//2))
                            except (EOFError,BufferError):
                                return
                    self.thread = threading.Thread(target=run,daemon=True)
                    self.thread.start()
                def close(self):
                    self.stop.set()
                    self.thread.join(1)
            class FakeSpeaker:
                def __init__(self,volume): pass
                def feed(self,data): audio_received.append(data)
                def close(self): pass
            def synthetic(hwnd,w,h,fps,bitrate,**kwargs):
                cmd = [ffmpeg,"-hide_banner","-loglevel","error","-re","-f","lavfi","-i",
                       f"testsrc2=size={w}x{h}:rate={fps}","-an","-c:v","libx264","-preset","ultrafast",
                       "-tune","zerolatency","-g",str(fps),"-bf","0","-pix_fmt","yuv420p",
                       "-flush_packets","1","-muxdelay","0","-f","mpegts","pipe:1"]
                p = monitor_stderr(subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0),"synthetic")
                processes.append(p)
                return Pipeline(p,None,"libx264","synthetic")
            args = Namespace(host=address,port=port,fingerprint=fp,pin=server.pin,
                             data=client_dir,size="480p",fps=30,mbps=4)
            thread = threading.Thread(target=server.serve,daemon=True)
            player = None
            def wait_for(fn, seconds=25):
                deadline = time.monotonic()+seconds
                while time.monotonic()<deadline:
                    if fn():
                        return True
                    time.sleep(.05)
                return False
            with patch.object(server,"_window",return_value=(42,(123,"Test"))), \
                 patch("network.server.target_focused",side_effect=lambda *_: focused.is_set()), \
                 patch("network.server.window_bounds",return_value=(0,0,854,480)), \
                 patch("network.server.dispatch",side_effect=lambda event,*_: inputs.append(event) or True), \
                 patch("network.server.release_inputs",side_effect=lambda keys,buttons: (keys.clear(),buttons.clear())), \
                 patch("network.server.Loopback",FakeLoopback), \
                 patch("client.main.Speaker",FakeSpeaker), \
                 patch("network.server.start_capture",side_effect=synthetic):
                try:
                    thread.start()
                    self.assertTrue(wait_for(lambda: server.status=="Listening",5))
                    probe(args)
                    pair(args)
                    profile = resolve_profile(client_dir,args.host,port)
                    self.assertIsNotNone(profile)
                    self.assertEqual(resolve_profile(client_dir,"other-address",port,fp),profile)
                    player = Playback(args,profile)
                    player.thread.start()
                    self.assertTrue(wait_for(lambda: player.frame is not None),player.status)
                    self.assertTrue(wait_for(lambda: bool(audio_received),5),player.ready)
                    self.assertEqual(audio_received[0],b'\x01\x00'*(PACKET//2))
                    first = player.frame
                    self.assertEqual(first[:2],(854,480))
                    self.assertGreater(len(set(first[2][::257])),8)
                    self.assertTrue(wait_for(lambda: player.frame is not first,5))
                    self.assertTrue(wait_for(lambda: player.focused,5))
                    player.send(action="key",vk=65,down=True)
                    player.send(action="key",vk=65,down=False)
                    self.assertTrue(wait_for(lambda: len(inputs)>=2,2),"Input stalled during audio/video")
                    self.assertEqual([e["down"] for e in inputs[:2]],[True,False])
                    focused.clear()
                    self.assertTrue(wait_for(lambda: player.status.startswith("Paused"),10),player.status)
                    self.assertEqual(player.reconnects,0)
                    old = player.frame
                    focused.set()
                    self.assertTrue(wait_for(lambda: player.status=="Streaming" and player.frame is not old),player.status)
                    self.assertEqual(player.reconnects,0)
                    self.assertGreaterEqual(len(processes),2)
                    if reconnect:
                        generation = player.generation
                        server.disconnect.set()
                        self.assertTrue(wait_for(lambda: player.generation > generation and player.frame is not None and player.status=="Streaming",35),player.status)
                        self.assertGreaterEqual(player.reconnects,1)
                finally:
                    if player:
                        player.cancel.set()
                        player.thread.join(10)
                    server.shutdown.set()
                    server.disconnect.set()
                    thread.join(5)
                    for p in processes:
                        if p.poll() is None:
                            p.kill()
                            p.wait(5)
