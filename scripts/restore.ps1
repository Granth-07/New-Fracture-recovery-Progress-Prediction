param(
    [Parameter(Mandatory = $true)]
    [string]$BackupDir,
    [string]$ComposeFile = "compose.yaml",
    [string]$ProjectName = "",
    [string]$PostgresUser = "wristrehab",
    [string]$PostgresDb = "fracture_rehab",
    [switch]$ConfirmDestructive
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ConfirmDestructive) {
    Write-Error "Destructive restore blocked: pass -ConfirmDestructive explicitly to overwrite PostgreSQL and private_storage."
    exit 2
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot
try {
    if (-not (Test-Path $BackupDir)) {
        throw "Backup directory not found: $BackupDir"
    }
    $ResolvedBackupDir = (Resolve-Path $BackupDir).Path

    $manifestPath = Join-Path $ResolvedBackupDir "manifest.sha256"
    $dumpFile = Join-Path $ResolvedBackupDir "postgres.dump"
    $storageTar = Join-Path $ResolvedBackupDir "private_storage.tar.gz"
    if (-not (Test-Path $manifestPath)) { throw "Missing SHA-256 manifest: $manifestPath" }
    if (-not (Test-Path $dumpFile) -or (Get-Item $dumpFile).Length -le 0) {
        throw "Missing or empty database backup artifact: $dumpFile"
    }
    if (-not (Test-Path $storageTar) -or (Get-Item $storageTar).Length -le 0) {
        throw "Missing or empty storage backup artifact: $storageTar"
    }

    Write-Host "Validating manifest.sha256 completeness and SHA-256 digests..." -ForegroundColor Cyan
    $rawLines = Get-Content -Path $manifestPath | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    if (-not $rawLines -or $rawLines.Count -eq 0) {
        throw "Backup manifest is empty: $manifestPath"
    }

    $seenArtifacts = @{}
    foreach ($line in $rawLines) {
        if ($line -notmatch '^([0-9a-fA-F]{64})\s{1,}(.+)$') {
            throw "Malformed manifest line: '$line'"
        }
        $expectedHash = $matches[1].ToLowerInvariant()
        $fileName = $matches[2].Trim()
        if ($seenArtifacts.ContainsKey($fileName)) {
            throw "Duplicate artifact entry in manifest: $fileName"
        }
        if ($fileName -notin @("postgres.dump", "private_storage.tar.gz")) {
            throw "Unexpected manifest entry '$fileName'."
        }
        $filePath = Join-Path $ResolvedBackupDir $fileName
        if (-not (Test-Path $filePath)) {
            throw "Missing artifact listed in manifest: $fileName"
        }
        $actualHash = (Get-FileHash -Path $filePath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualHash -ne $expectedHash) {
            throw "Checksum mismatch for $fileName! Expected $expectedHash, got $actualHash."
        }
        $seenArtifacts[$fileName] = $actualHash
    }
    foreach ($required in @("postgres.dump", "private_storage.tar.gz")) {
        if (-not $seenArtifacts.ContainsKey($required)) {
            throw "Incomplete manifest: missing required artifact '$required'."
        }
    }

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
        throw "Postgres container not running for compose project."
    }

    $apiContainer = ((Invoke-Compose @("ps", "-a", "-q", "api")) | Select-Object -First 1)
    if ($null -ne $apiContainer) { $apiContainer = $apiContainer.Trim() }
    if ([string]::IsNullOrWhiteSpace($apiContainer)) {
        throw "API container not found for compose project; cannot resolve private_storage volume."
    }
    $mounts = (& docker inspect --format "{{json .Mounts}}" $apiContainer) | ConvertFrom-Json
    $storageMount = $mounts | Where-Object { $_.Destination -eq "/app/private_storage" -and $_.Type -eq "volume" } | Select-Object -First 1
    if ($null -eq $storageMount -or [string]::IsNullOrWhiteSpace($storageMount.Name)) {
        throw "Could not resolve named private_storage volume from API container $apiContainer."
    }
    $resolvedVolume = $storageMount.Name

    Write-Host "Pre-validating postgres.dump readability (pg_restore --list)..." -ForegroundColor Cyan
    docker cp $dumpFile "${pgContainer}:/tmp/validate_restore.dump"
    if ($LASTEXITCODE -ne 0) { throw "Failed copying dump for pre-validation." }
    try {
        $null = docker exec $pgContainer pg_restore --list /tmp/validate_restore.dump 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw "pg_restore --list failed: archive is invalid or corrupted."
        }
    } finally {
        docker exec $pgContainer rm -f /tmp/validate_restore.dump | Out-Null
    }

    Write-Host "Pre-validating private_storage.tar.gz archive paths and entry types..." -ForegroundColor Cyan
    $tarListing = docker run --rm -v "${ResolvedBackupDir}:/backup:ro" alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc tar -tzvf /backup/private_storage.tar.gz 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Storage tarball pre-validation failed: archive is corrupt or unreadable."
    }
    foreach ($entryLine in $tarListing) {
        if ([string]::IsNullOrWhiteSpace($entryLine)) { continue }
        # First char: '-' regular file, 'd' directory; reject symlinks ('l'), hardlinks ('h'), devices
        $entryType = $entryLine.Substring(0, 1)
        if ($entryType -notin @('-', 'd')) {
            throw "Unsafe tar entry type rejected before restore: $entryLine"
        }
        $tokens = $entryLine -split '\s+', 6
        if ($tokens.Count -ge 6) {
            $entryPath = $tokens[5]
            if ($entryPath.StartsWith("/") -or $entryPath -match '(^|[\\/])\.\.([\\/]|$)') {
                throw "Unsafe tar entry path traversal rejected before restore: $entryPath"
            }
        }
    }

    # All pre-flight checks passed cleanly. Now quiesce writers before modifying DB or volume.
    $runningServicesRaw = (Invoke-Compose @("ps", "--status", "running", "--services"))
    $toRestart = @()
    if ($runningServicesRaw -contains "worker") { $toRestart += "worker" }
    if ($runningServicesRaw -contains "api") { $toRestart += "api" }

    try {
        if ($toRestart.Count -gt 0) {
            Write-Host "Stopping $($toRestart -join ', ') to coordinate destructive restore..." -ForegroundColor Cyan
            Invoke-Compose (@("stop") + $toRestart) | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Failed stopping services before restore." }
        }

        Write-Host "Restoring PostgreSQL database '$PostgresDb'..." -ForegroundColor Cyan
        docker exec $pgContainer psql -U $PostgresUser -d $PostgresDb -v ON_ERROR_STOP=1 -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Failed resetting public schema before restore." }

        docker cp $dumpFile "${pgContainer}:/tmp/restore.dump"
        if ($LASTEXITCODE -ne 0) { throw "Failed copying dump into postgres container." }
        try {
            docker exec $pgContainer pg_restore -U $PostgresUser -d $PostgresDb --clean --if-exists --no-owner --no-privileges --exit-on-error /tmp/restore.dump
            if ($LASTEXITCODE -ne 0) { throw "pg_restore failed with exit code $LASTEXITCODE." }
        } finally {
            docker exec $pgContainer rm -f /tmp/restore.dump | Out-Null
        }

        Write-Host "Restoring private_storage volume '$resolvedVolume'..." -ForegroundColor Cyan
        docker run --rm `
            -v "${resolvedVolume}:/target" `
            -v "${ResolvedBackupDir}:/backup:ro" `
            alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc `
            sh -c "rm -rf /target/* /target/.[!.]* && tar -xzf /backup/private_storage.tar.gz -C /target --no-same-owner --no-same-permissions && chown -R 10001:10001 /target"
        if ($LASTEXITCODE -ne 0) {
            throw "Private storage restore failed with exit code $LASTEXITCODE."
        }
    } finally {
        if ($toRestart.Count -gt 0) {
            Write-Host "Restarting $($toRestart -join ', ')..." -ForegroundColor Cyan
            Invoke-Compose (@("start") + $toRestart) | Out-Null
        }
    }

    if ($runningServicesRaw -contains "api") {
        Write-Host "Waiting for API container readiness and running DB-to-file consistency check..." -ForegroundColor Cyan
        $deadline = (Get-Date).AddSeconds(45)
        $healthy = $false
        while ((Get-Date) -lt $deadline) {
            $status = (& docker inspect --format "{{.State.Health.Status}}" $apiContainer 2>&1)
            if ($status -eq "healthy") { $healthy = $true; break }
            Start-Sleep -Seconds 2
        }
        if (-not $healthy) { throw "API container did not become healthy after restore." }

        Invoke-Compose @("exec", "-T", "api", "python", "-m", "app.cli", "verify-storage-consistency")
        if ($LASTEXITCODE -ne 0) {
            throw "Post-restore DB-to-file consistency verification failed!"
        }
    }

    Write-Host "Backup restoration PASSED (validated manifest, safe archive, DB, storage, and consistency)." -ForegroundColor Green
} finally {
    Pop-Location
}
