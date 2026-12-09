import shutil
import subprocess


def start_decoder():
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg was not found in PATH")
    return subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                             "-fflags", "nobuffer", "-flags", "low_delay", "-probesize", "32768",
                             "-analyzeduration", "0", "-f", "mpegts", "-i", "pipe:0", "-an",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0)
