import shutil
import subprocess
from core.diagnostics import find_ffmpeg, monitor_stderr


def start_decoder():
    ffmpeg = find_ffmpeg()
    if ffmpeg == "ffmpeg" and not shutil.which(ffmpeg):
        raise RuntimeError("ffmpeg was not found; set DRP_FFMPEG or install it beside the application")
    return monitor_stderr(subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                             "-fflags", "+genpts+discardcorrupt", "-flags", "low_delay", "-probesize", "32768",
                             "-analyzeduration", "100000", "-threads", "2", "-thread_type", "slice", "-f", "mpegts", "-i", "pipe:0", "-an",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-fps_mode", "passthrough", "pipe:1"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, bufsize=0, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)), "decoder")
