"""Capture a particular HWND, scale, and encode a low-delay H.264 MPEG-TS stream."""
import shutil
import subprocess


def start_capture(hwnd, width, height, fps, bitrate, bounds=None):
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg was not found in PATH")
    source = (["-offset_x", str(bounds[0]), "-offset_y", str(bounds[1]),
               "-video_size", f"{bounds[2]}x{bounds[3]}", "-i", "desktop"]
              if bounds else ["-i", f"hwnd={hwnd}"])
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
               "-f", "gdigrab", "-framerate", str(fps), *source,
               "-vf", f"scale={width}:{height}:flags=fast_bilinear",
               "-an", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
               "-bf", "0", "-g", str(fps), "-b:v", str(bitrate),
               "-f", "mpegts", "pipe:1"]
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0)
