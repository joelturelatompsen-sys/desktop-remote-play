"""Rotating, credential-free diagnostics and FFmpeg subprocess management."""
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading

LOG = logging.getLogger(__name__)


def configure_logging(directory, role):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    target = directory / (role + ".log")
    if not any(getattr(h, "baseFilename", None) == str(target.resolve()) for h in root.handlers):
        handler = RotatingFileHandler(target, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"))
        root.addHandler(handler)
    if sys.stderr is not None and not any(type(h) is logging.StreamHandler for h in root.handlers):
        root.addHandler(logging.StreamHandler())


def find_ffmpeg():
    root = Path(sys.executable).parent
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
    configured = os.environ.get("DRP_FFMPEG")
    system_links = Path(os.environ.get("ProgramFiles", str(Path.home()))) / "WinGet" / "Links" / "ffmpeg.exe"
    for candidate in (configured, root / "ffmpeg.exe", root / "ffmpeg" / "bin" / "ffmpeg.exe",
                      root / "ffmpeg" / "ffmpeg.exe", local, system_links, Path.cwd() / "ffmpeg.exe"):
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    return shutil.which("ffmpeg") or "ffmpeg"


def require_ffmpeg():
    executable = find_ffmpeg()
    if executable == "ffmpeg" and not shutil.which(executable):
        raise RuntimeError("FFmpeg not installed. Run Install-FFmpeg.ps1 on this PC.")
    return executable


def monitor_stderr(process, role):
    def drain():
        try:
            for line in iter(process.stderr.readline, b""):
                LOG.warning("%s: %s", role, line.decode("utf-8", "replace").rstrip()[:2000])
        except (OSError, ValueError):
            LOG.debug("%s stderr closed", role)
    thread = threading.Thread(target=drain, name=role + "-stderr", daemon=True)
    thread.start()
    return process


def stop_process(process, role):
    if process is None:
        return
    try:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
    except OSError:
        LOG.exception("Could not terminate %s", role)
    finally:
        LOG.info("%s exit code: %s", role, process.poll())

def memory_status():
    import psutil
    ram = psutil.virtual_memory()
    result = {"ram_available":ram.available,"commit_available":None}
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        class Info(ctypes.Structure):
            _fields_ = [("cb",wintypes.DWORD)] + [(name,ctypes.c_size_t) for name in
                ("CommitTotal","CommitLimit","CommitPeak","PhysicalTotal","PhysicalAvailable",
                 "SystemCache","KernelTotal","KernelPaged","KernelNonpaged","PageSize")] + [
                ("HandleCount",wintypes.DWORD),("ProcessCount",wintypes.DWORD),("ThreadCount",wintypes.DWORD)]
        info = Info()
        info.cb = ctypes.sizeof(info)
        fn = ctypes.WinDLL("psapi").GetPerformanceInfo
        fn.argtypes = [ctypes.POINTER(Info),wintypes.DWORD]
        fn.restype = wintypes.BOOL
        if fn(ctypes.byref(info),info.cb):
            result["commit_available"] = max(0,info.CommitLimit-info.CommitTotal)*info.PageSize
    return result

def require_capture_memory():
    available = memory_status()["commit_available"]
    if available is not None and available < 256*1024**2:
        raise OSError(1455,"Low Windows commit headroom; enable or enlarge the page file")
