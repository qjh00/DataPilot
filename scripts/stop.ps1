# DP-019 / DP-129 / QA-01 stop.ps1 - ASCII-safe PowerShell 5.1
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts/stop.ps1
#   powershell -ExecutionPolicy Bypass -File scripts/stop.ps1 -WorkspaceRoot .dp096/workspace
#
# A valid workspace PID file identifies the instance. Descendant processes
# (npm.cmd -> cmd.exe -> node.exe) are stopped before the recorded roots.
# Ports are checked afterwards. An unrelated listener is never killed merely
# because it appears on a port recorded for an instance whose root is gone.

[CmdletBinding()]
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [string]$WorkspaceRoot = "",
    [ValidateRange(1, 60)]
    [int]$ShutdownTimeoutSeconds = 10,
    # Only explicit interactive/startup-failure cleanup may kill a listener
    # that cannot be linked to this workspace's PID file.
    [switch]$AllowUnmanagedPortStop
)

$ErrorActionPreference = "Continue"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path

if ([string]::IsNullOrWhiteSpace($WorkspaceRoot)) {
    $WorkspacePath = $ProjectRoot
} elseif ([System.IO.Path]::IsPathRooted($WorkspaceRoot)) {
    $WorkspacePath = [System.IO.Path]::GetFullPath($WorkspaceRoot)
} else {
    $WorkspacePath = [System.IO.Path]::GetFullPath((Join-Path $ProjectRoot $WorkspaceRoot))
}
$RuntimeDir = Join-Path $WorkspacePath "runtime"
if ($WorkspacePath -eq $ProjectRoot) {
    # Match start.ps1 and retain the existing ignored development PID path.
    $PidFile = Join-Path $WorkspacePath ".dp-pids.json"
} else {
    $PidFile = Join-Path $RuntimeDir "dp-pids.json"
}
$LegacyPidFile = Join-Path $WorkspacePath ".dp-pids.json"

function Get-ProcessTreeIds {
    param([int[]]$RootIds)

    $allProcesses = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
    $childrenByParent = @{}
    foreach ($process in $allProcesses) {
        $parentId = [int]$process.ParentProcessId
        if (-not $childrenByParent.ContainsKey($parentId)) {
            $childrenByParent[$parentId] = New-Object System.Collections.ArrayList
        }
        [void]$childrenByParent[$parentId].Add([int]$process.ProcessId)
    }

    $orderedIds = New-Object System.Collections.Generic.List[int]
    $queue = New-Object System.Collections.Generic.Queue[int]
    $seen = @{}
    foreach ($rootId in @($RootIds)) {
        if ($rootId -gt 0 -and -not $seen.ContainsKey($rootId)) {
            $seen[$rootId] = $true
            $queue.Enqueue($rootId)
        }
    }
    while ($queue.Count -gt 0) {
        $currentId = $queue.Dequeue()
        $orderedIds.Add($currentId)
        if ($childrenByParent.ContainsKey($currentId)) {
            foreach ($childId in $childrenByParent[$currentId]) {
                if (-not $seen.ContainsKey($childId)) {
                    $seen[$childId] = $true
                    $queue.Enqueue($childId)
                }
            }
        }
    }
    return $orderedIds.ToArray()
}

function Get-ListenerIds {
    param([int[]]$Ports)

    $listenerIds = @()
    foreach ($port in @($Ports | Select-Object -Unique)) {
        $connections = @(Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue -State Listen)
        foreach ($connection in $connections) {
            $processId = [int]$connection.OwningProcess
            if ($processId -gt 0 -and ($listenerIds -notcontains $processId)) {
                $listenerIds += $processId
            }
        }
    }
    return @($listenerIds)
}

function Wait-PortsClosed {
    param([int[]]$Ports, [int]$TimeoutSeconds)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (@(Get-ListenerIds -Ports $Ports).Count -eq 0) {
            return $true
        }
        Start-Sleep -Milliseconds 250
    }
    return @(Get-ListenerIds -Ports $Ports).Count -eq 0
}

$targetPids = @()
$pidFileToRemove = $null
$allowPortScan = [bool]$AllowUnmanagedPortStop
$workspaceMismatch = $false
$hasValidPidEntries = $false
$managedPorts = @()

if (Test-Path $PidFile) {
    try {
        $pids = Get-Content $PidFile -Raw | ConvertFrom-Json
        $recordedWorkspace = [string]$pids.workspace_root
        if ($recordedWorkspace -and ([System.IO.Path]::GetFullPath($recordedWorkspace) -ne $WorkspacePath)) {
            Write-Host "[WARN] PID file workspace mismatch: expected $WorkspacePath, found $recordedWorkspace. Ignoring its PIDs and preserving the file." -ForegroundColor Yellow
            if (-not $PSBoundParameters.ContainsKey("BackendPort") -and -not $PSBoundParameters.ContainsKey("FrontendPort")) {
                $allowPortScan = $false
            }
            $workspaceMismatch = $true
        } else {
            if ($pids.backend) {
                $targetPids += [int]$pids.backend
                $hasValidPidEntries = $true
            }
            if ($pids.frontend) {
                $targetPids += [int]$pids.frontend
                $hasValidPidEntries = $true
            }
            $pidFileToRemove = $PidFile
            if ($pids.backend_port) {
                $BackendPort = [int]$pids.backend_port
                $managedPorts += $BackendPort
            } elseif ($pids.backend) {
                $managedPorts += $BackendPort
            }
            if ($pids.frontend_port) {
                $FrontendPort = [int]$pids.frontend_port
                $managedPorts += $FrontendPort
            } elseif ($pids.frontend) {
                $managedPorts += $FrontendPort
            }
            Write-Host "[INFO] Read PID file: $PidFile ($($targetPids -join ', '))"
        }
    } catch {
        Write-Host "[WARN] PID file parse failed - unmanaged port stop was not authorized" -ForegroundColor Yellow
    }
} elseif ((Test-Path $LegacyPidFile) -and ($WorkspacePath -eq $ProjectRoot)) {
    # Compatible with pre-DP129 legacy PID file at project root only.
    # Never read this fallback for another workspace.
    try {
        $pids = Get-Content $LegacyPidFile -Raw | ConvertFrom-Json
        if ($pids.backend) {
            $targetPids += [int]$pids.backend
            $hasValidPidEntries = $true
            $managedPorts += $BackendPort
        }
        if ($pids.frontend) {
            $targetPids += [int]$pids.frontend
            $hasValidPidEntries = $true
            $managedPorts += $FrontendPort
        }
        $pidFileToRemove = $LegacyPidFile
        Write-Host "[INFO] Read legacy PID file: $LegacyPidFile ($($targetPids -join ', '))"
    } catch {
        Write-Host "[WARN] Legacy PID file parse failed - unmanaged port stop was not authorized" -ForegroundColor Yellow
    }
}

if ($workspaceMismatch -and -not $allowPortScan) {
    Write-Host "[ERROR] Refusing default port scan after workspace mismatch; no processes stopped. Preserve or correct the PID file." -ForegroundColor Red
    exit 1
}

if (-not $targetPids) {
    if ($managedPorts.Count -eq 0) {
        $managedPorts = @($BackendPort, $FrontendPort)
    }
    $managedPorts = @($managedPorts | Select-Object -Unique)
    $unmanagedListeners = @(Get-ListenerIds -Ports $managedPorts)
    if ($unmanagedListeners.Count -eq 0) {
        Write-Host "[INFO] No listening DataPilot processes found for workspace: $WorkspacePath" -ForegroundColor Green
        if ($pidFileToRemove -and (Test-Path $pidFileToRemove)) {
            Remove-Item $pidFileToRemove -Force
            Write-Host "[INFO] Stale PID file cleaned up: $pidFileToRemove"
        }
        exit 0
    }
    if (-not $allowPortScan) {
        Write-Host "[ERROR] PID file is missing/invalid and listeners exist on $($managedPorts -join ', ') with PID=$($unmanagedListeners -join ','). Refusing to kill unmanaged processes; verify ownership, then rerun with -AllowUnmanagedPortStop." -ForegroundColor Red
        exit 1
    }
    Write-Host "[WARN] Explicit unmanaged port stop authorized for $($managedPorts -join ', ')." -ForegroundColor Yellow
    $targetPids = $unmanagedListeners
}

if ($managedPorts.Count -eq 0) {
    $managedPorts = @($BackendPort, $FrontendPort)
}
$managedPorts = @($managedPorts | Select-Object -Unique)

# Capture the complete tree before stopping any parent. Stop children first,
# then the recorded root, so npm/cmd cannot leave Vite's node process behind.
$processTreeIds = @(Get-ProcessTreeIds -RootIds $targetPids)
$killed = 0
$stopErrors = 0
for ($index = $processTreeIds.Count - 1; $index -ge 0; $index--) {
    $procId = [int]$processTreeIds[$index]
    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if ($proc) {
        try {
            Stop-Process -Id $procId -Force -ErrorAction Stop
            Write-Host "[OK] Stopped PID=$procId Name=$($proc.ProcessName)" -ForegroundColor Green
            $killed++
        } catch {
            # A child may exit between enumeration and Stop-Process. That is
            # success if it is now gone; access denied and other errors remain
            # failures and are checked again by the final port verification.
            if (-not (Get-Process -Id $procId -ErrorAction SilentlyContinue)) {
                Write-Host "[INFO] PID=$procId exited while stopping"
            } else {
                $stopErrors++
                Write-Host "[WARN] Cannot stop PID=$procId : $($_.Exception.Message)" -ForegroundColor Yellow
            }
        }
    } else {
        Write-Host "[INFO] PID=$procId already gone"
    }
}

$portsClosed = Wait-PortsClosed -Ports $managedPorts -TimeoutSeconds $ShutdownTimeoutSeconds
$remainingListenerIds = @(Get-ListenerIds -Ports $managedPorts)
if (-not $portsClosed) {
    $stopErrors++
    Write-Host "[ERROR] Ports still occupied after shutdown: $($managedPorts -join ', ')" -ForegroundColor Red
    foreach ($procId in $remainingListenerIds) {
        $inTree = $processTreeIds -contains $procId
        Write-Host "  PID=$procId InRecordedProcessTree=$inTree" -ForegroundColor Red
    }
    if ($hasValidPidEntries) {
        Write-Host "[ERROR] PID file preserved. Verify these listeners before killing them; unrelated workspace processes must not be stopped by name." -ForegroundColor Red
    }
}

if ($stopErrors -gt 0 -or -not $portsClosed) {
    Write-Host "[ERROR] DataPilot stop incomplete for workspace: $WorkspacePath" -ForegroundColor Red
    exit 1
}

if ($pidFileToRemove -and (Test-Path $pidFileToRemove)) {
    Remove-Item $pidFileToRemove -Force
    Write-Host "[INFO] PID file cleaned up: $pidFileToRemove"
}

if ($killed -eq 0) {
    Write-Host "[INFO] No running DataPilot processes stopped for workspace: $WorkspacePath" -ForegroundColor Green
} else {
    Write-Host "[INFO] Stopped $killed processes for workspace: $WorkspacePath" -ForegroundColor Green
}
exit 0
