"""Probe hardware encoders by actually encoding frames, not by listing names."""
import functools
import logging
import subprocess

LOG = logging.getLogger(__name__)
OPTIONS = {
    "h264_amf": ["-usage", "ultralowlatency", "-quality", "speed", "-rc", "cbr"],
    "h264_nvenc": ["-preset", "p1", "-tune", "ull", "-rc", "cbr", "-zerolatency", "1", "-rc-lookahead", "0"],
    "h264_qsv": ["-preset", "veryfast", "-look_ahead", "0", "-async_depth", "1"],
    "libx264": ["-preset", "ultrafast", "-tune", "zerolatency", "-threads", "2", "-x264-params", "lookahead_threads=1"],
}


def arguments(name, fps, bitrate):
    vbv = str(max(100000,int(float(bitrate[:-1])*1000000*.2))) if bitrate.endswith("M") else bitrate
    return ["-c:v", name, *OPTIONS[name], "-bf", "0", "-g", str(fps),
            "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", vbv,
            "-pix_fmt", "yuv420p"]


@functools.lru_cache(maxsize=32)
def probe(executable, name, width, height, fps, bitrate):
    command = [executable, "-hide_banner", "-loglevel", "error", "-nostdin",
               "-f", "lavfi", "-i", f"color=size={width}x{height}:rate={fps}",
               "-frames:v", "4", "-an", *arguments(name, fps, bitrate), "-f", "null", "-"]
    try:
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                timeout=5, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode == 0:
            return True
        LOG.info("Encoder %s probe failed: %s", name, result.stderr.decode("utf-8","replace")[:500])
    except (OSError, subprocess.TimeoutExpired):
        LOG.info("Encoder %s unavailable", name)
    return False


def choose(executable, width, height, fps, bitrate, preferred="auto", excluded=()):
    candidates = list(OPTIONS) if preferred == "auto" else [preferred, "libx264"]
    for name in dict.fromkeys(candidates):
        if name in OPTIONS and name not in excluded and probe(executable,name,width,height,fps,bitrate):
            return name
    raise RuntimeError("No working H.264 encoder; install FFmpeg with libx264 or GPU support")
