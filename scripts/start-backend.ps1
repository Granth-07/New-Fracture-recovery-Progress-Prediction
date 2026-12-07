$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 8000 is already occupied. Use scripts/server-status.ps1 to identify it; stop its owning terminal before restarting.'
}
$env:APP_ENV = 'development'
$env:DATABASE_URL = 'sqlite:///./fracture_rehab.db'
$env:JOB_BACKEND = 'local'
$env:COOKIE_SECURE = 'false'
Push-Location "$root\apps\api"
try {
    Write-Host "BACKEND | http://127.0.0.1:8000 | SQLite | terminal PID $PID" -ForegroundColor Cyan
    Write-Host "Working directory: $PWD"
    & "$root\.venv\Scripts\python.exe" -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Database migration failed.' }
    Write-Host 'Live API logs below. Press Ctrl+C to stop.'
    & "$root\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally { Pop-Location }
