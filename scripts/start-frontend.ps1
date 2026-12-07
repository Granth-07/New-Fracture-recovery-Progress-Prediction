$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 5173 is already occupied. Use scripts/server-status.ps1 to identify it; stop its owning terminal before restarting.'
}
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000'
Push-Location "$root\apps\web"
try {
    Write-Host "FRONTEND | http://127.0.0.1:5173 | terminal PID $PID" -ForegroundColor Cyan
    Write-Host "Working directory: $PWD"
    Write-Host 'Live Vite logs below. Press Ctrl+C to stop.'
    & npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
} finally { Pop-Location }
