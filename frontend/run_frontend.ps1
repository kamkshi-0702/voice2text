$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)

# Bind to IPv4 loopback to avoid confusing "::" output / invalid URLs.
python -m http.server 8000 --bind 127.0.0.1

