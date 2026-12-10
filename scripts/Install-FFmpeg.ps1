$ErrorActionPreference = 'Stop'
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Install Microsoft App Installer (winget) or FFmpeg manually.' }
winget install --id Gyan.FFmpeg --exact --accept-package-agreements --accept-source-agreements
if ($LASTEXITCODE -ne 0) { throw "FFmpeg installation failed: $LASTEXITCODE" }
Write-Host 'FFmpeg installed. Close and reopen Desktop Remote Play.'
