"""Host configuration and LAN server entry point."""
import argparse
import logging
import os
from pathlib import Path

from network.server import Server
from security.identity import ensure_identity, load_json, save_json


def main():
    if os.name != "nt":
        raise SystemExit("The host currently requires Windows 10/11")
    parser = argparse.ArgumentParser(description="Desktop Remote Play host")
    parser.add_argument("--data", type=Path, default=Path.home() / "DesktopRemotePlay")
    sub = parser.add_subparsers(dest="command", required=True)
    configure = sub.add_parser("configure", help="Allow one executable")
    configure.add_argument("--exe", required=True)
    serve = sub.add_parser("serve", help="Start the TLS server")
    serve.add_argument("--bind", default="127.0.0.1", help="Host LAN IP, or loopback for local tests")
    serve.add_argument("--port", type=int, default=47990)
    serve.add_argument("--pair", action="store_true", help="Allow one PIN pairing for 5 minutes")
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
        save_json(config_path, {"executable": executable})
        print(f"Allowed executable: {executable}")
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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = Server(args.data, executable, args.bind, args.port, cert, key, args.pair)
    print("Host certificate SHA-256 fingerprint:", fingerprint, flush=True)
    if server.pin:
        print("One-time PIN (valid 5 minutes):", server.pin, flush=True)
    server.serve()


if __name__ == "__main__":
    main()
