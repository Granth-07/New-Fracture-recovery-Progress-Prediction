param(
    [switch]$IncludeDockerConfig
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$WebDir = Join-Path $RepoRoot "apps\web"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Missing .venv Python at $VenvPython."
    exit 1
}

Push-Location $RepoRoot
try {
    Write-Host "=== 1. Python dependency check (pip check & pip-audit) ===" -ForegroundColor Cyan
    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $VenvPython -m pip_audit -r apps\api\requirements.lock.txt --progress-spinner off
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "=== 2. Python lint (Ruff) ===" -ForegroundColor Cyan
    & $VenvPython -m ruff check apps\api ml
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "=== 3. Backend & ML pytest suite ===" -ForegroundColor Cyan
    & $VenvPython -m pytest apps\api\tests ml\tests -v
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "=== 4. Frontend tests, typecheck, lint, format & build ===" -ForegroundColor Cyan
    Push-Location $WebDir
    try {
        npm.cmd run test
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npx.cmd tsc --noEmit
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm.cmd run lint
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm.cmd run format:check
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm.cmd run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }

    if ($IncludeDockerConfig) {
        Write-Host "=== 5. Docker Compose configuration check ===" -ForegroundColor Cyan
        $hadPg = Test-Path Env:POSTGRES_PASSWORD
        $prevPg = $env:POSTGRES_PASSWORD
        if (-not $hadPg) {
            $env:POSTGRES_PASSWORD = "ephemeral-config-check-only"
        }
        try {
            docker compose config -q
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally {
            if (-not $hadPg) {
                Remove-Item Env:POSTGRES_PASSWORD -ErrorAction SilentlyContinue
            } else {
                $env:POSTGRES_PASSWORD = $prevPg
            }
        }
    }

    Write-Host "All project checks PASSED." -ForegroundColor Green
} finally {
    Pop-Location
}
