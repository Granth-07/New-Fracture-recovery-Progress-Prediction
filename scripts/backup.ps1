param(
    [string]$BackupDir = "",
    [string]$ComposeFile = "compose.yaml",
    [string]$ProjectName = "",
    [string]$PostgresUser = "wristrehab",
    [string]$PostgresDb = "fracture_rehab"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot
try {
    $composeArgs = @("-f", $ComposeFile)
    if (-not [string]::IsNullOrWhiteSpace($ProjectName)) {
        $composeArgs += @("-p", $ProjectName)
    }

    function Invoke-Compose {
        param([string[]]$SubArgs)
        & docker compose @composeArgs @SubArgs
    }

    $pgContainer = ((Invoke-Compose @("ps", "-q", "postgres")) | Select-Object -First 1)
    if ($null -ne $pgContainer) { $pgContainer = $pgContainer.Trim() }
    if ([string]::IsNullOrWhiteSpace($pgContainer)) {
        throw "Postgres container not found/running for compose project. Specify -ProjectName if needed."
    }

    $apiContainer = ((Invoke-Compose @("ps", "-a", "-q", "api")) | Select-Object -First 1)
    if ($null -ne $apiContainer) { $apiContainer = $apiContainer.Trim() }
    if ([string]::IsNullOrWhiteSpace($apiContainer)) {
        throw "API container not found for compose project; cannot resolve private_storage mount dynamically."
    }

    $mountsJson = (& docker inspect --format "{{json .Mounts}}" $apiContainer)
    if ($LASTEXITCODE -ne 0) { throw "Failed to inspect API container mounts." }
    $mounts = $mountsJson | ConvertFrom-Json
    $storageMount = $mounts | Where-Object { $_.Destination -eq "/app/private_storage" -and $_.Type -eq "volume" } | Select-Object -First 1
    if ($null -eq $storageMount -or [string]::IsNullOrWhiteSpace($storageMount.Name)) {
        throw "Could not resolve named Docker volume mounted at /app/private_storage on container $apiContainer."
    }
    $resolvedVolume = $storageMount.Name
    Write-Host "Resolved Compose volume from API container mount: $resolvedVolume" -ForegroundColor DarkCyan

    $runningServicesRaw = (Invoke-Compose @("ps", "--status", "running", "--services"))
    $wasApiRunning = ($runningServicesRaw -contains "api")
    $wasWorkerRunning = ($runningServicesRaw -contains "worker")

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    if ([string]::IsNullOrWhiteSpace($BackupDir)) {
        $BackupDir = Join-Path $RepoRoot "work\backups\compose-$stamp"
    }
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    $ResolvedBackupDir = (Resolve-Path $BackupDir).Path

    $toStop = @()
    if ($wasApiRunning) { $toStop += "api" }
    if ($wasWorkerRunning) { $toStop += "worker" }

    try {
        if ($toStop.Count -gt 0) {
            Write-Host "Coordinating writes: stopping $($toStop -join ', ') during snapshot..." -ForegroundColor Cyan
            Invoke-Compose (@("stop") + $toStop) | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Failed stopping services cleanly before backup." }
        }

        $dumpFile = Join-Path $ResolvedBackupDir "postgres.dump"
        Write-Host "Backing up PostgreSQL database '$PostgresDb' -> $dumpFile ..." -ForegroundColor Cyan
        cmd.exe /c "docker exec $pgContainer pg_dump -U $PostgresUser -d $PostgresDb -Fc > `"$dumpFile`""
        if ($LASTEXITCODE -ne 0) {
            throw "pg_dump failed with exit code $LASTEXITCODE."
        }
        if ((Get-Item $dumpFile).Length -le 0) {
            throw "pg_dump produced an empty archive."
        }

        $storageArchive = "private_storage.tar.gz"
        $storageArchivePath = Join-Path $ResolvedBackupDir $storageArchive
        Write-Host "Backing up private_storage volume '$resolvedVolume' -> $storageArchivePath ..." -ForegroundColor Cyan
        docker run --rm `
            -v "${resolvedVolume}:/source:ro" `
            -v "${ResolvedBackupDir}:/backup" `
            alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc `
            tar -czf "/backup/$storageArchive" -C /source .
        if ($LASTEXITCODE -ne 0) {
            throw "Private storage archive failed with exit code $LASTEXITCODE."
        }
        if ((Get-Item $storageArchivePath).Length -le 0) {
            throw "Private storage archive produced an empty file."
        }

        $manifestPath = Join-Path $ResolvedBackupDir "manifest.sha256"
        $lines = @()
        foreach ($name in @("postgres.dump", "private_storage.tar.gz")) {
            $hash = (Get-FileHash -Path (Join-Path $ResolvedBackupDir $name) -Algorithm SHA256).Hash.ToLowerInvariant()
            $lines += "$hash  $name"
        }
        Set-Content -Path $manifestPath -Value $lines -Encoding ascii

        $meta = @{
            created_at_utc = (Get-Date).ToUniversalTime().ToString("o")
            compose_file   = $ComposeFile
            project_name   = $ProjectName
            storage_volume = $resolvedVolume
            postgres_db    = $PostgresDb
            postgres_user  = $PostgresUser
            artifacts      = @("postgres.dump", "private_storage.tar.gz")
        } | ConvertTo-Json -Depth 3
        Set-Content -Path (Join-Path $ResolvedBackupDir "backup-meta.json") -Value $meta -Encoding utf8
    } finally {
        if ($toStop.Count -gt 0) {
            Write-Host "Resuming services: starting $($toStop -join ', ')..." -ForegroundColor Cyan
            Invoke-Compose (@("start") + $toStop) | Out-Null
        }
    }

    Write-Host "Backup completed and verified with SHA-256 manifest: $ResolvedBackupDir" -ForegroundColor Green
} finally {
    Pop-Location
}
