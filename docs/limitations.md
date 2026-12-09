# Known limitations of the first milestone

- Source has not been run on Windows hardware in this environment; the tests
  cover certificate persistence and framing only. End-to-end game capture is
  not verified. Some GPU-rendered or protected windows may capture black.
- Only one visible window is captured. Dialogs and secondary windows are not
  included; system/DRM protected content is never bypassed.
- 720p30 H.264 video, software encoding and CPU RGB decoding only. No audio,
  HEVC, AV1, HDR, gamepad, vibration, hardware encode, or zero-copy path.
- No home screen, host tray, discovery, favorites, session resume, app
  termination UI, or packaged installer. The viewer itself is a native window.
- Keyboard support is a subset of virtual keys; text input, IME, keyboard
  layouts, raw/relative mouse, multi-monitor and high-DPI mappings are not
  validated. Host foreground focus is required for each input.
- TLS is pinned and pairing uses a temporary PIN, but the MVP has no device
  name confirmation UI, active-session host indicator, strong Windows ACL
  management, or encrypted client token at rest. The host terminal logs
  session activity; keep it visible to the host owner.
- TCP head-of-line blocking can increase latency under packet loss. No
  congestion control, bitrate adaptation, jitter buffer, or packet metrics.
- Revocation blocks future authentication; an active session needs to be
  disconnected. Restart the host to create a new pairing PIN.
- Do not expose the port directly to the Internet. Use a trusted VPN only
  after validating firewall and host access controls in your environment.
