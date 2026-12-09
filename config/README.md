# Configuration

The host stores `host.json` (allowed launcher executable and optional capture
executable), `host.crt`, `host.key`,
and `devices.json` in `%USERPROFILE%\DesktopRemotePlay` by default. The client
stores `clients.json` in `%USERPROFILE%\DesktopRemotePlayClient`. Neither
runtime directory is tracked by Git. Back up the certificate and key together
or re-pair all clients after regenerating them.
