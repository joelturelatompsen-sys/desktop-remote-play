"""WASAPI default render-device loopback, 48 kHz stereo PCM, 10 ms packets."""
import logging
import queue
import threading
import audioop
from array import array

LOG = logging.getLogger(__name__)
RATE = 48000
FRAMES = 480
PACKET = FRAMES * 4

class PCMBuffer:
    def __init__(self, target=3, maximum=8):
        self.target = target * PACKET
        self.maximum = maximum * PACKET
        self.data = bytearray()
        self.lock = threading.Lock()
        self.primed = False
        self.dropped = 0
        self.underruns = 0

    def feed(self, data):
        if len(data) != PACKET:
            raise ValueError("Invalid PCM packet size")
        with self.lock:
            self.data.extend(data)
            excess = len(self.data)-self.maximum
            if excess > 0:
                del self.data[:excess]
                self.dropped += excess//4

    def read(self, frames):
        size = frames*4
        with self.lock:
            if not self.primed:
                if len(self.data) < max(self.target,size):
                    return bytes(size)
                self.primed = True
            if len(self.data) < size:
                self.underruns += 1
                self.primed = False
                self.data.clear()
                return bytes(size)
            data = bytes(self.data[:size])
            del self.data[:size]
            return data

class PCMConverter:
    def __init__(self, rate, channels):
        self.rate, self.channels = rate, channels
        self.state = None
        self.pending = bytearray()

    def feed(self, data):
        if self.channels == 1:
            data = audioop.tostereo(data,2,1,1)
        elif self.channels > 2:
            samples = array("h")
            samples.frombytes(data)
            stereo = array("h")
            for i in range(0,len(samples),self.channels):
                stereo.extend(samples[i:i+2])
            data = stereo.tobytes()
        if self.rate != RATE:
            data,self.state = audioop.ratecv(data,2,2,self.rate,RATE,self.state)
        self.pending.extend(data)
        while len(self.pending) >= PACKET:
            packet = bytes(self.pending[:PACKET])
            del self.pending[:PACKET]
            yield packet

class Loopback:
    def __init__(self, send):
        import pyaudiowpatch as pa
        self.audio = pa.PyAudio()
        self.stream = None
        self.stop = threading.Event()
        self.queue = queue.Queue(4)
        self.thread = None
        try:
            device = self.audio.get_default_wasapi_loopback()
            rate = int(device["defaultSampleRate"])
            channels = int(device["maxInputChannels"])
            if not 1 <= channels <= 32:
                raise RuntimeError("Invalid WASAPI loopback channel count")
            self.converter = PCMConverter(rate,channels)
            def callback(data, count, timing, flags):
                if self.stop.is_set():
                    return (None,pa.paComplete)
                if data:
                    try:
                        self.queue.put_nowait(data)
                    except queue.Full:
                        try:
                            self.queue.get_nowait()
                        except queue.Empty:
                            pass
                        try:
                            self.queue.put_nowait(data)
                        except queue.Full:
                            pass
                return (None,pa.paContinue)
            self.stream = self.audio.open(format=pa.paInt16,channels=channels,rate=rate,input=True,
                    input_device_index=device["index"],frames_per_buffer=max(1,rate//100),
                    stream_callback=callback,start=False)
            self.stream.start_stream()
            self.device = device["name"]
            def pump():
                try:
                    while not self.stop.is_set():
                        try:
                            data = self.queue.get(timeout=.1)
                        except queue.Empty:
                            continue
                        for packet in self.converter.feed(data):
                            if self.stop.is_set():
                                return
                            send(packet)
                except Exception:
                    if not self.stop.is_set():
                        LOG.exception("Audio transport stopped")
            self.thread = threading.Thread(target=pump,name="wasapi-loopback",daemon=True)
            self.thread.start()
        except BaseException:
            self.close()
            raise

    def close(self):
        self.stop.set()
        try:
            if self.stream:
                try:
                    self.stream.stop_stream()
                finally:
                    self.stream.close()
                    self.stream = None
        finally:
            if self.thread:
                self.thread.join(1)
            self.audio.terminate()

class Speaker:
    def __init__(self, volume=100):
        import pyaudiowpatch as pa
        self.audio = pa.PyAudio()
        self.stream = None
        self.buffer = PCMBuffer()
        self.volume = max(0,min(100,volume))/100
        try:
            wasapi = self.audio.get_host_api_info_by_type(pa.paWASAPI)
            device = self.audio.get_device_info_by_index(wasapi["defaultOutputDevice"])
            self.device = device["name"]
            last_error = None
            for rate in dict.fromkeys((RATE,int(device["defaultSampleRate"]))):
                state = None
                pending = bytearray()
                def callback(data,count,timing,flags):
                    nonlocal state
                    needed = count*4
                    while len(pending) < needed:
                        pcm = self.buffer.read(FRAMES)
                        if rate != RATE:
                            pcm,state = audioop.ratecv(pcm,2,2,RATE,rate,state)
                        pending.extend(pcm)
                    pcm = bytes(pending[:needed])
                    del pending[:needed]
                    if self.volume != 1:
                        pcm = audioop.mul(pcm,2,self.volume)
                    return (pcm,pa.paContinue)
                try:
                    self.stream = self.audio.open(format=pa.paInt16,channels=2,rate=rate,output=True,
                        output_device_index=device["index"],frames_per_buffer=max(1,rate//100),
                        stream_callback=callback,start=False)
                    self.stream.start_stream()
                    break
                except Exception as exc:
                    last_error = exc
                    if self.stream:
                        self.stream.close()
                        self.stream = None
            if not self.stream:
                raise RuntimeError("Cannot open audio output: "+str(last_error))
        except BaseException:
            self.close()
            raise

    def feed(self, packet):
        self.buffer.feed(packet)

    def close(self):
        try:
            if self.stream:
                try:
                    self.stream.stop_stream()
                finally:
                    self.stream.close()
                    self.stream = None
        finally:
            self.audio.terminate()
