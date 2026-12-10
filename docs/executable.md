# Desktop Remote Play 0.3 - Windows x64

Install FFmpeg on both PCs with Install-FFmpeg.ps1 or run winget install --id Gyan.FFmpeg --exact. Reopen the application. Both executables must use protocol 3.

Host: configure the game executable, choose capture auto (WGC then window) or desktop (visible game region, pauses when focus changes), bind 0.0.0.0, port 47990. Start and copy fingerprint and PIN. For LAN, use the Host's LAN IPv4 shown by ipconfig or Host IPs. For remote, use Tailscale or a reachable public address. The bind address 0.0.0.0 is not a client destination.

Client: enter actual Host IP, fingerprint, PIN; Test, Pair, Play. Start at 720p30/6 Mbps. To reuse credentials at a different address, enter the same verified fingerprint. CLI: DesktopRemotePlayHost.exe serve --bind 0.0.0.0 --pair --capture auto. Client: DesktopRemotePlayClient.exe pair --host HOST_IP --fingerprint HOST_SHA256 --pin PIN; then DesktopRemotePlayClient.exe play --host HOST_IP --size 720p --fps 30 --mbps 6.

LAN: allow inbound TCP 47990 for the Host executable on the private network profile; do not disable Windows Firewall. Client can run Test-NetConnection HOST_IP -Port 47990. WAN direct: requires public routable IP or IPv6, appropriate firewall and router TCP forwarding to Host LAN address. CGNAT may prevent IPv4 forwarding; use Tailscale or ask ISP for public IP. Prefer VPN; direct public exposure has not received a security audit. Never share PIN/token publicly.

Desktop capture can reveal visible overlapping content; use WGC when possible. Keep the authorized game foreground for input. No audio/gamepad. Actual Windows GPU and WAN behavior require physical testing. CI includes actual FFmpeg H.264 encode, pinned TLS, decode, focus pause/resume on synthetic source.

The packaged Host also supports capture-check to verify the WGC native extension imports. For LAN firewall setup (elevated PowerShell in the extracted folder): New-NetFirewallRule -DisplayName 'Desktop Remote Play LAN' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 47990 -Program (Resolve-Path .\DesktopRemotePlayHost.exe).Path -Profile Private -RemoteAddress LocalSubnet. For WAN prefer VPN or explicitly scope the inbound rule to the remote client's public IP. Do not expose without understanding the risk.
