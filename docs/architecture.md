# Architecture and boundaries

The host starts an executable only after a paired client connects. Its path is
set at the host via `configure` and compared to running process executable
paths. Window discovery selects a visible top-level window for that process.
FFmpeg captures the selected HWND rather than the entire desktop. The host
holds one active session; disconnect stops its encoder but leaves the app
running. Pairing PINs are one-time and expire after five minutes.

The client pins the server's TLS certificate SHA-256 fingerprint before sending
the PIN or token. The host stores SHA-256 token digests and can revoke devices.
The client stores its raw token. Application input is accepted only while an
app-owned window is the Windows foreground window. Mouse coordinates are
normalized to the app client area and checked against the window under the
cursor. No privilege escalation or capture protection bypass is provided.

| Directory | Responsibility |
| --- | --- |
| `host` | Executable configuration and Windows process/window/input binding |
| `client`, `ui` | Pairing CLI and desktop viewer; future launcher |
| `core` | Framed messages and size validation |
| `capture`, `encoder`, `decoder` | FFmpeg capture, codec setup and decode |
| `network` | TLS server, sessions and streaming |
| `input` | Keyboard translation |
| `security` | Identity, token digest and private config persistence |
| `config`, `tests`, `docs`, `installer`, `scripts` | Setup and maintenance |

FFmpeg produces 1280x720 at 30 FPS, x264 ultrafast and 5 Mbps in MPEG-TS.
The client decodes to RGB and displays the newest queued frame. Decoding and
scaling currently use CPU memory and can exceed latency or CPU targets. The
first implementation uses TLS/TCP, so lost packets can delay subsequent video.

Transport comparison for later work: WebRTC combines SRTP, congestion control,
ICE/STUN/TURN and real-time A/V but carries a sizeable integration cost.
QUIC datagrams can carry media with flexible control but require custom
congestion, recovery and discovery. RTP/SRTP is suited to media timing but
needs separate signaling, NAT traversal and session management. A future
choice requires measured Windows capture/encode and network tests.
