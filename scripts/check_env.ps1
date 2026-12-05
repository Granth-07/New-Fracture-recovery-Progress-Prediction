Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$FallbackPython = "C:\Users\LENOVO\AppData\Local\Programs\Python\Python312\python.exe"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$WebPkgLock = Join-Path $RepoRoot "apps\web\package-lock.json"
$TailwindPkgJson = Join-Path $RepoRoot "apps\web\node_modules\tailwindcss\package.json"

$failures = @()

Write-Host "=== Environment Check ==="

try {
    $pyVer = & py --version 2>&1
    Write-Host "py launcher: $pyVer"
} catch {
    Write-Host "py launcher: unavailable"
    if (Test-Path $FallbackPython) {
        $fbVer = & $FallbackPython --version 2>&1
        Write-Host "fallback Python: $fbVer ($FallbackPython)"
    } else {
        $failures += "Neither 'py' launcher nor fallback Python 3.12 was found."
    }
}

try {
    $nodeVer = & node --version 2>&1
    Write-Host "node: $nodeVer"
} catch {
    $failures += "Node.js ('node') is not installed or not on PATH."
}

try {
    $npmVer = & npm.cmd --version 2>&1
    Write-Host "npm.cmd: $npmVer"
} catch {
    $failures += "npm ('npm.cmd') is not installed or not on PATH."
}

try {
    $gitVer = & git --version 2>&1
    Write-Host "git: $gitVer"
} catch {
    $failures += "Git ('git') is not installed or not on PATH."
}

if (Test-Path $VenvPython) {
    $venvVer = & $VenvPython --version 2>&1
    Write-Host ".venv python: $venvVer"
    & $VenvPython -c "import fastapi, pydantic, sqlalchemy, alembic, argon2, PIL, onnxruntime, numpy; print('backend imports: ok')" 2>&1 | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) {
        $failures += "Backend dependencies failed to import from .venv."
    }
} else {
    $failures += "Project-local .venv not found at $VenvPython."
}

if (Test-Path $TailwindPkgJson) {
    $twMeta = Get-Content $TailwindPkgJson -Raw | ConvertFrom-Json
    Write-Host "tailwindcss installed: $($twMeta.version)"
    if ($twMeta.version -ne "3.4.17") {
        $failures += "Expected tailwindcss 3.4.17, found $($twMeta.version)."
    }
} else {
    $failures += "Frontend node_modules/tailwindcss not found. Run 'npm.cmd install' in apps\web."
}

if (-not (Test-Path $WebPkgLock)) {
    $failures += "apps\web\package-lock.json not found."
}

$MediapipeWasm = Join-Path $RepoRoot "apps\web\public\mediapipe\wasm\vision_wasm_internal.wasm"
$MediapipeHand = Join-Path $RepoRoot "apps\web\public\mediapipe\models\hand_landmarker.task"
$MediapipePose = Join-Path $RepoRoot "apps\web\public\mediapipe\models\pose_landmarker_lite.task"
if (-not ((Test-Path $MediapipeWasm) -and (Test-Path $MediapipeHand) -and (Test-Path $MediapipePose))) {
    $failures += "MediaPipe tracking assets missing in apps\web\public\mediapipe\. Run 'npm.cmd run setup:mediapipe' inside apps\web."
}

if ($failures.Count -gt 0) {
    Write-Host ""
    Write-Host "Environment check FAILED:" -ForegroundColor Red
    foreach ($item in $failures) {
        Write-Host " - $item" -ForegroundColor Red
    }
    exit 1
}

Write-Host ""
Write-Host "Environment check PASSED." -ForegroundColor Green
exit 0
