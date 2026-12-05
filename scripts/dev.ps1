param(
    [string]$ApiHost = "127.0.0.1",
    [int]$ApiPort = 8000,
    [string]$WebHost = "127.0.0.1",
    [int]$WebPort = 5173,
    [switch]$Smoke
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $RepoRoot "apps\api"
$WebDir = Join-Path $RepoRoot "apps\web"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$WebModules = Join-Path $WebDir "node_modules"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Missing project virtual environment at $VenvPython. Create .venv and install apps\api\requirements.txt first."
    exit 1
}

if (-not (Test-Path $WebModules)) {
    Write-Error "Missing frontend dependencies at $WebModules. Run 'npm.cmd install' inside apps\web first."
    exit 1
}

function Assert-PortFree {
    param([int]$Port, [string]$Label)

    $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($listeners) {
        $pids = ($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ", "
        throw "Port $Port ($Label) is already in use by PID(s): $pids. Stop the conflicting process or pass a different port."
    }
}

function Stop-ChildTree {
    param([System.Diagnostics.Process]$Process)

    if ($null -eq $Process) {
        return
    }
    try {
        if (-not $Process.HasExited) {
            & taskkill.exe /PID $Process.Id /T /F | Out-Null
        }
    } catch {
        try {
            if (-not $Process.HasExited) {
                $Process.Kill()
            }
        } catch {
            # Process already exited
        }
    }
}

function Wait-HttpReady {
    param(
        [string]$Url,
        [System.Diagnostics.Process]$Process,
        [string]$Label,
        [int]$TimeoutSeconds = 25
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if ($Process.HasExited) {
            throw "$Label exited prematurely with code $($Process.ExitCode)."
        }
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400) {
                return $resp
            }
        } catch {
            Start-Sleep -Milliseconds 400
        }
    }
    throw "Timed out waiting for $Label at $Url after ${TimeoutSeconds}s."
}

Assert-PortFree -Port $ApiPort -Label "FastAPI"
Assert-PortFree -Port $WebPort -Label "Vite"

$LogDir = Join-Path $RepoRoot "work\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$ApiOutLog = Join-Path $LogDir "api-dev.stdout.log"
$ApiErrLog = Join-Path $LogDir "api-dev.stderr.log"
$WebOutLog = Join-Path $LogDir "web-dev.stdout.log"
$WebErrLog = Join-Path $LogDir "web-dev.stderr.log"

$apiProc = $null
$webProc = $null

try {
    Write-Host "Applying database migrations (alembic upgrade head)..."
    Push-Location $ApiDir
    try {
        & $VenvPython -m alembic upgrade head | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Alembic migration failed with exit code $LASTEXITCODE."
        }
    } finally {
        Pop-Location
    }

    Write-Host "Starting FastAPI on http://${ApiHost}:${ApiPort} ..."
    $apiProc = Start-Process `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", $ApiHost, "--port", "$ApiPort") `
        -WorkingDirectory $ApiDir `
        -NoNewWindow `
        -PassThru `
        -RedirectStandardOutput $ApiOutLog `
        -RedirectStandardError $ApiErrLog

    $apiResp = Wait-HttpReady -Url "http://${ApiHost}:${ApiPort}/api/v1/health" -Process $apiProc -Label "FastAPI"
    Write-Host "FastAPI ready: $($apiResp.Content)"

    $prevApiBase = $env:VITE_API_BASE_URL
    $env:VITE_API_BASE_URL = "http://${ApiHost}:${ApiPort}"
    try {
        Write-Host "Starting Vite dev server on http://${WebHost}:${WebPort} ..."
        $webProc = Start-Process `
            -FilePath "cmd.exe" `
            -ArgumentList @("/c", "npm.cmd", "run", "dev", "--", "--host", $WebHost, "--port", "$WebPort", "--strictPort") `
            -WorkingDirectory $WebDir `
            -NoNewWindow `
            -PassThru `
            -RedirectStandardOutput $WebOutLog `
            -RedirectStandardError $WebErrLog
    } finally {
        if ($null -eq $prevApiBase) {
            Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue
        } else {
            $env:VITE_API_BASE_URL = $prevApiBase
        }
    }

    $webResp = Wait-HttpReady -Url "http://${WebHost}:${WebPort}/" -Process $webProc -Label "Vite"
    Write-Host "Vite ready (HTTP $($webResp.StatusCode))."

    if ($Smoke) {
        $healthPayload = $apiResp.Content | ConvertFrom-Json
        if ($healthPayload.status -ne "ok") {
            throw "API health returned status '$($healthPayload.status)' instead of 'ok'."
        }
        Write-Host "Smoke check PASSED: API and Web servers both responded cleanly." -ForegroundColor Green
        exit 0
    }

    Write-Host ""
    Write-Host "Both servers are running:" -ForegroundColor Green
    Write-Host "  Frontend: http://${WebHost}:${WebPort}/"
    Write-Host "  Backend:  http://${ApiHost}:${ApiPort}/api/v1/health"
    Write-Host "Press Ctrl+C to stop both servers."

    while (-not $apiProc.HasExited -and -not $webProc.HasExited) {
        Start-Sleep -Seconds 1
    }

    if ($apiProc.HasExited) {
        throw "FastAPI process exited unexpectedly with code $($apiProc.ExitCode)."
    }
    if ($webProc.HasExited) {
        throw "Vite process exited unexpectedly with code $($webProc.ExitCode)."
    }
} catch {
    Write-Host ""
    Write-Host "Startup or runtime failure: $_" -ForegroundColor Red
    foreach ($logFile in @($ApiErrLog, $ApiOutLog, $WebErrLog, $WebOutLog)) {
        if (Test-Path $logFile) {
            $content = Get-Content $logFile -Tail 25 -ErrorAction SilentlyContinue
            if ($content) {
                Write-Host "--- $logFile (tail) ---" -ForegroundColor Yellow
                $content | ForEach-Object { Write-Host $_ }
            }
        }
    }
    exit 1
} finally {
    Stop-ChildTree -Process $webProc
    Stop-ChildTree -Process $apiProc
}
