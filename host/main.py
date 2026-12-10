"""Host configuration and LAN server entry point."""
import argparse
import logging
import os
import sys
from pathlib import Path

from network.server import Server
from core.diagnostics import configure_logging
from security.identity import ensure_identity, load_json, save_json


def main():
    if os.name != "nt":
        raise SystemExit("The host currently requires Windows 10/11")
    if len(sys.argv) > 1 and sys.argv[1] == "audio-check":
        import pyaudiowpatch as pa
        assert hasattr(pa.PyAudio,"get_default_wasapi_loopback")
        print("WASAPI native module import OK")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "capture-check":
        import inspect
        import numpy
        from windows_capture import WindowsCapture
        if "window_hwnd" not in inspect.signature(WindowsCapture).parameters:
            raise RuntimeError("Installed WGC library lacks HWND capture support")
        print("WGC package, native extension and NumPy import OK")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "capture-worker":
        from capture.wgc_worker import run
        run(*map(int,sys.argv[2:7]),sys.argv[7])
        return
    from host.windows import enable_dpi
    enable_dpi()
    if len(sys.argv) > 1 and sys.argv[1] == "gui-check":
        from ui.launcher import gui_check
        gui_check("host")
        return
    if len(sys.argv) == 1 or sys.argv[1:] == ["gui"]:
        from ui.launcher import host_gui
        host_gui()
        return
    parser = argparse.ArgumentParser(description="Desktop Remote Play host")
    parser.add_argument("--data", type=Path, default=Path.home() / "DesktopRemotePlay")
    sub = parser.add_subparsers(dest="command", required=True)
    configure = sub.add_parser("configure", help="Allow one executable")
    configure.add_argument("--exe", required=True)
    configure.add_argument("--capture-exe", help="Optional executable whose window to capture after starting the launcher")
    serve = sub.add_parser("serve", help="Start the TLS server")
    serve.add_argument("--bind", default="0.0.0.0", help="Listen on all IPv4 interfaces by default; use a specific IP to restrict access")
    serve.add_argument("--port", type=int, default=47990)
    serve.add_argument("--pair", action="store_true", help="Allow one PIN pairing for 5 minutes")
    serve.add_argument("--capture", choices=("auto", "wgc", "window", "desktop"), default="auto",
                       help="Capture the window or its visible desktop region (for games that render white with GDI window capture)")
    serve.add_argument("--encoder", choices=("auto","h264_amf","h264_nvenc","h264_qsv","libx264"), default="auto")
    serve.add_argument("--no-audio",action="store_true",help="Disable system audio loopback")
    sub.add_parser("devices", help="List authorized device identifiers")
    revoke = sub.add_parser("revoke", help="Revoke an authorized device")
    revoke.add_argument("digest", help="SHA-256 device identifier from devices command")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    config_path = args.data / "host.json"
    if args.command == "configure":
        executable = os.path.realpath(args.exe)
        if not os.path.isfile(executable) or not executable.lower().endswith(".exe"):
            parser.error("--exe must be an existing Windows executable")
        capture_executable = os.path.realpath(args.capture_exe) if args.capture_exe else executable
        if not os.path.isfile(capture_executable) or not capture_executable.lower().endswith(".exe"):
            parser.error("--capture-exe must be an existing Windows executable")
        save_json(config_path, {"executable": executable, "capture_executable": capture_executable})
        print(f"Allowed executable: {executable}")
        print(f"Captured executable: {capture_executable}")
        return
    if args.command == "devices":
        for digest, device in load_json(args.data / "devices.json", {}).items():
            print(digest, device)
        return
    if args.command == "revoke":
        path = args.data / "devices.json"
        devices = load_json(path, {})
        if args.digest not in devices:
            parser.error("device not found")
        del devices[args.digest]
        save_json(path, devices)
        print("Device revoked; disconnect its active session to apply immediately")
        return
    executable = load_json(config_path, {}).get("executable")
    if not executable or not os.path.isfile(executable):
        parser.error("configure an executable first")
    cert, key, fingerprint = ensure_identity(args.data)
    configure_logging(args.data, "host")
    capture_executable = load_json(config_path, {}).get("capture_executable", executable)
    if not os.path.isfile(capture_executable):
        parser.error("captured executable no longer exists; configure again")
    server = Server(args.data, executable, args.bind, args.port, cert, key, args.pair,
                    capture_executable=capture_executable, capture_mode=args.capture, encoder=args.encoder,audio_enabled=not args.no_audio)
    import socket
    import psutil
    print("Host addresses (use the LAN IP on the Client):", flush=True)
    for name, addresses in psutil.net_if_addrs().items():
        for address in addresses:
            if address.family == socket.AF_INET and not address.address.startswith(("127.","169.254.")):
                print(f"  {name}: {address.address}", flush=True)
    print("Host certificate SHA-256 fingerprint:", fingerprint, flush=True)
    if server.pin:
        print("One-time PIN (valid 5 minutes):", server.pin, flush=True)
    server.serve()


if __name__ == "__main__":
    main()
