# Wire protocol v0 (experimental)

Transport: TLS 1.2+ on TCP port 47990; host certificate fingerprint is pinned
on the client. To expose a host to LAN, bind its LAN IP explicitly. No
automatic Internet or NAT traversal. The server accepts one viewer at a time.

Framing: `kind` (unsigned byte), `size` (unsigned 32-bit big endian), then
`size` bytes. Payload limit: 262144 bytes. `kind=1` contains a UTF-8 JSON
object; `kind=2` contains MPEG-TS bytes. There is no version negotiation yet.

1. Client connects and checks host certificate fingerprint locally.
2. Initial JSON is `{"type":"pair","pin":"123456"}` or
   `{"type":"auth","token":"<64 hex digits>"}`.
3. Pair returns `{"type":"paired","token":"<64 hex digits>"}`.
4. Auth starts configured app and returns a `ready` JSON with `width`,
   `height`, `fps`, `title`, `codec`. Video follows as kind 2 frames.
5. Client sends JSON heartbeats every three seconds, `input` messages, and
   `bye` on exit. No server-side telemetry or A/V timing data is available.

Input keys use Windows virtual-key codes (`vk`, `down`); pointer actions use
normalized client-area `x`,`y` in [0,1]. `button` values 1/2/3 correspond to
left/middle/right; `scroll` carries a bounded integer number of wheel steps.
The host validates ranges and foreground application ownership.

Tokens and fingerprints are secrets/trust roots, respectively. Initial
pairing requires comparison of the host fingerprint through a trusted channel.
