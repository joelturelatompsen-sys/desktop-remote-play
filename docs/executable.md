# Windows x64 executables

This archive contains unsigned `DesktopRemotePlayHost.exe` and
`DesktopRemotePlayClient.exe`. It does **not** contain FFmpeg or an installer.
The host currently requires Windows 10/11 and a visible desktop session.

1. Install an FFmpeg build with `gdigrab` and `libx264`. Put `ffmpeg.exe` on
   `PATH` on **both** computers. Verify with `ffmpeg -hide_banner -encoders`.
2. On the host, open PowerShell in the extracted archive directory:

   ```powershell
   .\DesktopRemotePlayHost.exe configure --exe "C:\Apps\Example\Example.exe"
   .\DesktopRemotePlayHost.exe serve --bind 192.168.1.20 --pair
   ```

   If the launcher starts a separate game executable, configure both paths:

   ```powershell
   .\DesktopRemotePlayHost.exe configure --exe "C:\Games\Launcher\Launcher.exe" --capture-exe "C:\Games\Game\Game.exe"
   .\DesktopRemotePlayHost.exe serve --bind 192.168.1.20 --pair
   ```

   Only the launcher is started by the host. The configured game process must
   open a visible window within 30 seconds. A launcher requiring a manual
   Play click must be operated on the host before the stream begins.

3. On the client, compare the certificate fingerprint from the host terminal
   and use the temporary PIN (including leading zeros):

   ```powershell
   .\DesktopRemotePlayClient.exe pair --host 192.168.1.20 --fingerprint HOST_SHA256_HEX --pin 012345
   .\DesktopRemotePlayClient.exe play --host 192.168.1.20
   ```

   Before pairing, you can test TCP/TLS and the pinned host certificate
   without sending credentials:

   ```powershell
   .\DesktopRemotePlayClient.exe probe --host 192.168.1.20 --fingerprint HOST_SHA256_HEX
   ```

   For a remote client, use the host's VPN address instead of its LAN address.
   A direct public IP requires router TCP port forwarding and is not validated
   as safe for this pre-release.

Replace the example IP, fingerprint, PIN, and application path. Only allow
the host's private LAN address through Windows Firewall. Do not forward port
47990 to the public Internet. The native client viewer opens after pairing.

The Python runtime and application dependencies are bundled in the EXEs.
FFmpeg is deliberately external. These builds are unsigned; Windows may
display a publisher warning. Review the repository's source and the
`SHA256SUMS.txt` file before running them.

CI tests launching the EXEs and configuring an allowed Windows application.
Actual window capture, network streaming, and input still require validation
on real Windows desktops. No audio, gamepads, or installed service are included.
