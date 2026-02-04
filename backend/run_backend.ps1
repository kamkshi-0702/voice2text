$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)

if (-not (Test-Path ".venv")) {
  python -m venv .venv
}

. .\.venv\Scripts\Activate.ps1

# Auto-detect common FFmpeg zip extraction (e.g. C:\ffmpeg-8.0.1-essentials_build\bin)
if (-not $env:FFMPEG_PATH -or -not (Test-Path $env:FFMPEG_PATH)) {
  $ffmpegBin = Get-ChildItem -Force C:\ -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -like "ffmpeg-*-essentials_build" } |
    Sort-Object Name -Descending |
    Select-Object -First 1
  if ($ffmpegBin) {
    $candidate = Join-Path $ffmpegBin.FullName "bin\\ffmpeg.exe"
    if (Test-Path $candidate) { $env:FFMPEG_PATH = $candidate }
  }
}

if (-not $env:FFPROBE_PATH -or -not (Test-Path $env:FFPROBE_PATH)) {
  $ffprobeBin = Get-ChildItem -Force C:\ -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -like "ffmpeg-*-essentials_build" } |
    Sort-Object Name -Descending |
    Select-Object -First 1
  if ($ffprobeBin) {
    $candidate = Join-Path $ffprobeBin.FullName "bin\\ffprobe.exe"
    if (Test-Path $candidate) { $env:FFPROBE_PATH = $candidate }
  }
}

# If you have a corporate proxy misconfigured, it can break installs.
$oldHttp = $env:HTTP_PROXY
$oldHttps = $env:HTTPS_PROXY
$oldAll = $env:ALL_PROXY
$env:HTTP_PROXY = ""
$env:HTTPS_PROXY = ""
$env:ALL_PROXY = ""
$env:http_proxy = ""
$env:https_proxy = ""
$env:all_proxy = ""

# Some environments set this, which prevents pip from using PyPI at all.
$oldPipNoIndex = $env:PIP_NO_INDEX
$env:PIP_NO_INDEX = ""

python -m pip install -U pip | Out-Host
pip install -r requirements.txt | Out-Host

$env:PIP_NO_INDEX = $oldPipNoIndex

# Restore proxies only if they weren't the known-bad localhost:9 values.
if ($oldHttp -and $oldHttp -notmatch "127\\.0\\.0\\.1:9|localhost:9") { $env:HTTP_PROXY = $oldHttp }
if ($oldHttps -and $oldHttps -notmatch "127\\.0\\.0\\.1:9|localhost:9") { $env:HTTPS_PROXY = $oldHttps }
if ($oldAll -and $oldAll -notmatch "127\\.0\\.0\\.1:9|localhost:9") { $env:ALL_PROXY = $oldAll }

try {
  ffprobe -version | Out-Null
} catch {
  Write-Host ""
  Write-Host "WARNING: ffprobe not found. Install FFmpeg or set FFPROBE_PATH to ffprobe.exe." -ForegroundColor Yellow
  Write-Host "Example:" -ForegroundColor Yellow
  Write-Host '  $env:FFPROBE_PATH="C:\ffmpeg\bin\ffprobe.exe"' -ForegroundColor Yellow
  Write-Host ""
}

try {
  ffmpeg -version | Out-Null
} catch {
  Write-Host ""
  Write-Host "WARNING: ffmpeg not found. Install FFmpeg, set FFMPEG_PATH, or rely on pip-installed imageio-ffmpeg." -ForegroundColor Yellow
  Write-Host "Example:" -ForegroundColor Yellow
  Write-Host '  $env:FFMPEG_PATH="C:\ffmpeg\bin\ffmpeg.exe"' -ForegroundColor Yellow
  Write-Host ""
}

python app.py
