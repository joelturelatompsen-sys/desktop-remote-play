# Configuration

The host stores `host.json` (allowlisted executable), `host.crt`, `host.key`,
and `devices.json` in `%USERPROFILE%\DesktopRemotePlay` by default. The client
stores `clients.json` in `%USERPROFILE%\DesktopRemotePlayClient`. Neither
runtime directory is tracked by Git. Back up the certificate and key together
or re-pair all clients after regenerating them.
