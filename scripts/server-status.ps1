foreach ($port in @(8000, 5173)) {
    $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    if (!$listeners.Count) { Write-Host "Port ${port}: not listening"; continue }
    foreach ($listener in $listeners) {
        $serverProcess = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
        [pscustomobject]@{ Port=$port; Address=$listener.LocalAddress; PID=$listener.OwningProcess; Process=$serverProcess.ProcessName; Executable=$serverProcess.Path }
    }
}
