"""Capture a particular HWND, scale, and encode a low-delay H.264 MPEG-TS stream."""
import shutil
import subprocess
from core.diagnostics import find_ffmpeg, monitor_stderr


def start_capture(hwnd, width, height, fps, bitrate, bounds=None):
    ffmpeg = find_ffmpeg()
    if ffmpeg == "ffmpeg" and not shutil.which(ffmpeg):
        raise RuntimeError("ffmpeg was not found; set DRP_FFMPEG or install it beside the application")
    source = (["-offset_x", str(bounds[0]), "-offset_y", str(bounds[1]),
               "-video_size", f"{bounds[2]}x{bounds[3]}", "-i", "desktop"]
              if bounds else ["-i", f"hwnd={hwnd}"])
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
               "-f", "gdigrab", "-framerate", str(fps), *source,
               "-vf", f"scale={width}:{height}:flags=fast_bilinear",
               "-an", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
               "-bf", "0", "-g", str(fps), "-b:v", str(bitrate),
               "-pix_fmt", "yuv420p", "-flush_packets", "1", "-muxdelay", "0", "-muxpreload", "0",
               "-f", "mpegts", "pipe:1"]
    return monitor_stderr(subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, bufsize=0), "capture")
