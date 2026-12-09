# Desktop Remote Play

Open source, application-scoped remote viewing and control for Windows 10/11.
The application executable is set locally by the host owner. The current
milestone is a **LAN H.264 video and keyboard/mouse MVP**; see
[limitations](docs/limitations.md) before use.

## Architecture

| Component | Current implementation | Dependency |
| --- | --- | --- |
| Host | Allowlisted executable, process/window discovery, one remote session | Python 3.12, psutil, Windows user32 |
| Capture / encoder | Selected HWND → scaled H.264 MPEG-TS | FFmpeg `gdigrab`, `libx264` |
| Network / security | Framed stream over TLS, pinned host certificate, short-lived pairing PIN, revocable client tokens | Python `ssl`, cryptography |
| Client / decoder | Resizable native viewer, latest-frame display, keyboard and mouse | FFmpeg, pygame |
| Shared core | Bounded message framing and validation | Python standard library |

We use TLS over TCP for the first LAN build to provide a small transport with
reliable authentication. TCP retransmits lost video and can add latency; a
future real-time transport must address this. No cloud service is required.
See [protocol.md](docs/protocol.md) and [architecture.md](docs/architecture.md).

## Install on each Windows machine

Install Python 3.12 and an FFmpeg build with `gdigrab` and `libx264`; put
`ffmpeg.exe` on PATH. In PowerShell from the repository root:

```powershell
.\scripts\setup-windows.ps1
ffmpeg -hide_banner -encoders | Select-String libx264
```

The host must run in the **signed-in desktop user session**, where the target
window is visible. An elevated target application may require matching
permissions; this project does not bypass Windows input permissions.

## Configure and start the host

Use the exact path of the executable to allow remote launch of **only that
program**:

```powershell
.\.venv\Scripts\python.exe -m host.main configure --exe "C:\Apps\Example\Example.exe"
.\.venv\Scripts\python.exe -m host.main serve --bind 192.168.1.20 --pair
```

Replace the IP with the host's LAN IP. The default bind address is `127.0.0.1`
for local testing. If Windows Firewall asks, allow access on private networks
only. The host terminal prints a SHA-256 certificate fingerprint and a PIN
valid for five minutes and one successful pairing. Compare the fingerprint
with the host terminal directly before pairing; do not take it from an
untrusted message. The target process launches on first authorized session.

## Pair and connect from the client

On the client computer, use the fingerprint and PIN displayed locally on the
host. Preserve leading zeroes in the six-digit PIN:

```powershell
.\.venv\Scripts\python.exe -m client.main pair --host 192.168.1.20 --fingerprint HOST_SHA256_HEX --pin 012345
.\.venv\Scripts\python.exe -m client.main play --host 192.168.1.20
```

The pygame window shows the stream and sends supported keys, pointer position,
clicks and wheel to the host. Press **Ctrl+F12** or close the window to end the
session. Input is accepted only while an app-owned window is foreground on the
host. The mouse is limited to the selected window's client area; keep the host
window focused to control it.

To list/revoke paired devices from the host terminal:

```powershell
.\.venv\Scripts\python.exe -m host.main devices
.\.venv\Scripts\python.exe -m host.main revoke DEVICE_SHA256_FROM_LIST
```

After revocation, disconnect the current viewer to end its active session.
Host data lives in `%USERPROFILE%\DesktopRemotePlay`; client credentials in
`%USERPROFILE%\DesktopRemotePlayClient`. Protect these directories from other
users of your computer. Do not commit their contents.

## Verify and develop

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q .
```

The [Windows executable instructions](docs/executable.md) cover the unsigned
host and client EXEs produced by the release workflow. The EXEs bundle Python
and project dependencies; FFmpeg remains a separate requirement. An installer
and signed executable are not available.

## Implementation plan

1. **Done in source:** window-specific video capture, H.264 encoding,
   TLS and pairing, decode/render, keyboard/mouse, allowlist, tests and docs.
2. **Next:** test and correct the capture/input pipeline on Windows 10 and 11
   with actual hardware; measure latency, frame pacing, and memory usage.
3. Add process-specific audio and synchronized playback; hardware encoders,
   GPU rendering, adaptive bitrate, and higher resolutions/frame rates.
4. Add graphical host settings and client launcher, controllers, mDNS,
   reconnect, and a real-time media transport.
5. Validate VPN/Internet connectivity, package installers, and run extended
   security and stability testing.

Performance targets such as 1080p60 and <50 ms have **not** been measured.
