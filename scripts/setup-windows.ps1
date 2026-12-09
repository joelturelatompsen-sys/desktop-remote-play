param([string]$Python = "py")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
& $Python -3 -m venv .venv
if ($LASTEXITCODE -ne 0) { throw "Could not create virtual environment" }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Could not upgrade pip" }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Could not install requirements" }
Write-Host "Ready. Install FFmpeg and add ffmpeg.exe to PATH before streaming."
