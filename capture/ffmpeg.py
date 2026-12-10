"""Window capture, hardware H.264 selection, and explicit GDI fallback."""
import logging
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from core.diagnostics import find_ffmpeg, monitor_stderr, stop_process, require_capture_memory
from encoder.h264 import arguments, choose

LOG = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess,"CREATE_NO_WINDOW",0)


class Pipeline:
    def __init__(self, process, worker, encoder, backend):
        self.process, self.worker = process, worker
        self.encoder, self.backend = encoder, backend
        self.stdout = process.stdout

    def poll(self):
        return self.process.poll()

    def failed_component(self):
        if self.worker and self.worker.poll() not in (None,0):
            return 'capture'
        return 'encoder' if self.process.poll() not in (None,0) else 'capture'

    def terminate(self):
        if self.worker and self.worker.poll() is None:
            self.worker.terminate()
        if self.process.poll() is None:
            self.process.terminate()

    def kill(self):
        if self.worker and self.worker.poll() is None:
            self.worker.kill()
        if self.process.poll() is None:
            self.process.kill()

    def wait(self, timeout=None):
        try:
            return self.process.wait(timeout=timeout)
        finally:
            if self.worker:
                stop_process(self.worker,"wgc")
            for p in (self.process,self.worker):
                if p:
                    for pipe in (p.stdout,p.stdin):
                        if pipe and not pipe.closed:
                            pipe.close()


def start_capture(hwnd, width, height, fps, bitrate, bounds=None, *, backend="window",
                  preferred="libx264", pid=None, excluded=()):
    require_capture_memory()
    ffmpeg = find_ffmpeg()
    if ffmpeg == "ffmpeg" and not shutil.which(ffmpeg):
        raise RuntimeError("ffmpeg was not found; install it or set DRP_FFMPEG")
    name = choose(ffmpeg,width,height,fps,bitrate,preferred,excluded) if preferred != "libx264" else "libx264"
    worker = None
    mode = "desktop" if bounds else "window"
    if backend in ("auto","wgc") and not bounds and pid:
        marker = Path(tempfile.gettempdir()) / ("drp-wgc-"+uuid.uuid4().hex+".ready")
        try:
            command = [sys.executable] if getattr(sys,"frozen",False) else [sys.executable,"-m","host.main"]
            command += ["capture-worker",str(hwnd),str(pid),str(width),str(height),str(fps),str(marker)]
            worker = monitor_stderr(subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE,bufsize=0,creationflags=NO_WINDOW),"wgc")
            deadline = time.monotonic()+15
            while not marker.exists() and worker.poll() is None and time.monotonic()<deadline:
                time.sleep(.05)
            if not marker.exists() or worker.poll() is not None:
                raise RuntimeError("Windows Graphics Capture did not start")
            mode = "wgc"
        except Exception:
            stop_process(worker,"wgc")
            worker = None
            if backend == "wgc":
                raise
            LOG.exception("WGC failed; falling back to authorized HWND gdigrab")
        finally:
            marker.unlink(missing_ok=True)
    if worker:
        source = ["-f","rawvideo","-pixel_format","bgra","-video_size",f"{width}x{height}",
                  "-framerate",str(fps),"-i","pipe:0"]
    else:
        target = (["-offset_x",str(bounds[0]),"-offset_y",str(bounds[1]),
                   "-video_size",f"{bounds[2]}x{bounds[3]}","-i","desktop"]
                  if bounds else ["-i",f"hwnd={hwnd}"])
        source = ["-f","gdigrab","-framerate",str(fps),"-draw_mouse","0",*target]
    command = [ffmpeg,"-hide_banner","-loglevel","error","-nostdin",*source,
               "-filter_threads","1","-vf",f"scale={width}:{height}:flags=fast_bilinear","-an",
               *arguments(name,fps,bitrate),"-flush_packets","1","-muxdelay","0","-muxpreload","0",
               "-mpegts_flags","+resend_headers+initial_discontinuity","-pat_period","0.1",
               "-f","mpegts","pipe:1"]
    try:
        process = monitor_stderr(subprocess.Popen(command,stdin=worker.stdout if worker else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                                 creationflags=NO_WINDOW),"capture")
        if worker:
            worker.stdout.close()
        return Pipeline(process,worker,name,mode)
    except Exception:
        stop_process(worker,"wgc")
        raise
