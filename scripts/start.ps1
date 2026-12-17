# DP-019 / DP-129 start.ps1 - ASCII-safe PowerShell 5.1
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts/start.ps1
#   powershell -ExecutionPolicy Bypass -File scripts/start.ps1 -Port 8010 -FrontendPort 5180
#   powershell -ExecutionPolicy Bypass -File scripts/start.ps1 -WorkspaceRoot .dp096/workspace
#   powershell -ExecutionPolicy Bypass -File scripts/start.ps1 -FrontendHost 0.0.0.0
#
# Never add firewall rules or modify DATAPILOT_TRUSTED_ORIGINS automatically.

[CmdletBinding()]
param(
    [string]$BackendHost = "127.0.0.1",
    [string]$FrontendHost = "127.0.0.1",
    [int]$Port = 8000,
    [int]$FrontendPort = 5173,
    [string]$WorkspaceRoot = "",
    [ValidateRange(1, 600)]
    [int]$WaitSeconds = 45
)

$ErrorActionPreference = "Continue"

function Test-LoopbackHost {
    param([string]$HostValue)
    return ($HostValue -eq "127.0.0.1" -or $HostValue -eq "localhost" -or $HostValue -eq "::1")
}

function Get-LanUrl {
    param([int]$UrlPort)
    $ip = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object {
            $_.IPAddress -notlike "127.*" -and
            $_.IPAddress -notlike "169.254.*" -and
            $_.PrefixOrigin -ne "WellKnown"
        } |
        Sort-Object InterfaceIndex |
        Select-Object -First 1 -ExpandProperty IPAddress
    if ($ip) {
        return "http://${ip}:$UrlPort"
    }
    return "http://<LAN-IP>:$UrlPort"
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path

# Explicit -BackendHost wins. If it was omitted, preserve legacy
# DATAPILOT_HOST compatibility; otherwise the parameter default is loopback.
if ($PSBoundParameters.ContainsKey("BackendHost")) {
    if ([string]::IsNullOrWhiteSpace($BackendHost)) {
        Write-Host "[ERROR] -BackendHost cannot be empty." -ForegroundColor Red
        exit 1
    }
    $BindHost = $BackendHost.Trim()
} elseif (-not [string]::IsNullOrWhiteSpace($env:DATAPILOT_HOST)) {
    $BindHost = $env:DATAPILOT_HOST.Trim()
} else {
    $BindHost = $BackendHost.Trim()
}
if ([string]::IsNullOrWhiteSpace($FrontendHost)) {
    Write-Host "[ERROR] -FrontendHost cannot be empty." -ForegroundColor Red
    exit 1
}
$FrontendBindHost = $FrontendHost.Trim()

if ([string]::IsNullOrWhiteSpace($WorkspaceRoot)) {
    $WorkspacePath = $ProjectRoot
} elseif ([System.IO.Path]::IsPathRooted($WorkspaceRoot)) {
    $WorkspacePath = [System.IO.Path]::GetFullPath($WorkspaceRoot)
} else {
    $WorkspacePath = [System.IO.Path]::GetFullPath((Join-Path $ProjectRoot $WorkspaceRoot))
}
$RuntimeDir = Join-Path $WorkspacePath "runtime"
$LogDir = Join-Path $WorkspacePath "logs"
if ($WorkspacePath -eq $ProjectRoot) {
    # Keep the legacy ignored PID path for the default development workspace.
    $PidFile = Join-Path $WorkspacePath ".dp-pids.json"
} else {
    $PidFile = Join-Path $RuntimeDir "dp-pids.json"
    New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
}
New-Item -ItemType Directory -Force -Path $WorkspacePath | Out-Null
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$HealthHost = if ($BindHost -eq "0.0.0.0") { "127.0.0.1" } else { $BindHost }
$HealthUrlHost = if ($HealthHost.Contains(":")) { "[$HealthHost]" } else { $HealthHost }
$ProxyUrlHost = $HealthUrlHost
$FrontendHealthHost = if ($FrontendBindHost -eq "0.0.0.0") { "127.0.0.1" } else { $FrontendBindHost }
$FrontendHealthUrlHost = if ($FrontendHealthHost.Contains(":")) { "[$FrontendHealthHost]" } else { $FrontendHealthHost }

Write-Host "[INFO] Project root: $ProjectRoot"
Write-Host "[INFO] Workspace root: $WorkspacePath"
Write-Host "[INFO] PID file: $PidFile"

# Port checks. Only the selected backend/frontend ports are inspected.
$existing = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue -State Listen
if ($existing) {
    Write-Host "[WARN] Backend port $Port is occupied. Run stop.ps1 with the same WorkspaceRoot first." -ForegroundColor Yellow
    foreach ($c in $existing) {
        Write-Host "  PID=$($c.OwningProcess)"
    }
    exit 1
}
$existingFrontend = Get-NetTCPConnection -LocalPort $FrontendPort -ErrorAction SilentlyContinue -State Listen
if ($existingFrontend) {
    Write-Host "[WARN] Frontend port $FrontendPort is occupied." -ForegroundColor Yellow
    foreach ($c in $existingFrontend) {
        Write-Host "  PID=$($c.OwningProcess)"
    }
    exit 1
}

# Check .venv
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[INFO] No .venv - running uv sync..."
    Push-Location $ProjectRoot
    uv sync
    Pop-Location
}

$PyExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PyExe)) {
    Write-Host "[ERROR] No .venv python at $PyExe" -ForegroundColor Red
    exit 1
}

# Start backend. Workspace is explicit; .env remains loaded from ProjectRoot
# because uvicorn's working directory is the code repository.
Write-Host "[INFO] Starting backend (uvicorn, host=$BindHost, port=$Port)..."
$backendLogOut = Join-Path $LogDir "backend.out.log"
$backendLogErr = Join-Path $LogDir "backend.err.log"
$previousWorkspace = $env:DATAPILOT_WORKSPACE_ROOT
$previousBackendHost = $env:DATAPILOT_HOST
$previousBackendPort = $env:DATAPILOT_PORT
$previousViteHost = $env:DATAPILOT_VITE_HOST
$previousVitePort = $env:DATAPILOT_VITE_PORT
$previousViteProxy = $env:DATAPILOT_VITE_PROXY_TARGET
# Never leak Vite-only settings into the backend Settings parser.
Remove-Item Env:DATAPILOT_VITE_HOST -ErrorAction SilentlyContinue
Remove-Item Env:DATAPILOT_VITE_PORT -ErrorAction SilentlyContinue
Remove-Item Env:DATAPILOT_VITE_PROXY_TARGET -ErrorAction SilentlyContinue
$env:DATAPILOT_WORKSPACE_ROOT = $WorkspacePath
$env:DATAPILOT_HOST = $BindHost
$env:DATAPILOT_PORT = "$Port"
try {
    $backendProc = Start-Process `
        -FilePath $PyExe `
        -ArgumentList @("-m", "uvicorn", "datapilot.app:create_app", "--factory", "--host", "$BindHost", "--port", "$Port", "--no-proxy-headers") `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput $backendLogOut `
        -RedirectStandardError $backendLogErr `
        -PassThru
} finally {
    if ($null -eq $previousWorkspace) {
        Remove-Item Env:DATAPILOT_WORKSPACE_ROOT -ErrorAction SilentlyContinue
    } else {
        $env:DATAPILOT_WORKSPACE_ROOT = $previousWorkspace
    }
    if ($null -eq $previousBackendHost) {
        Remove-Item Env:DATAPILOT_HOST -ErrorAction SilentlyContinue
    } else {
        $env:DATAPILOT_HOST = $previousBackendHost
    }
    if ($null -eq $previousBackendPort) {
        Remove-Item Env:DATAPILOT_PORT -ErrorAction SilentlyContinue
    } else {
        $env:DATAPILOT_PORT = $previousBackendPort
    }
    if ($null -eq $previousViteHost) {
        Remove-Item Env:DATAPILOT_VITE_HOST -ErrorAction SilentlyContinue
    } else {
        $env:DATAPILOT_VITE_HOST = $previousViteHost
    }
    if ($null -eq $previousVitePort) {
        Remove-Item Env:DATAPILOT_VITE_PORT -ErrorAction SilentlyContinue
    } else {
        $env:DATAPILOT_VITE_PORT = $previousVitePort
    }
    if ($null -eq $previousViteProxy) {
        Remove-Item Env:DATAPILOT_VITE_PROXY_TARGET -ErrorAction SilentlyContinue
    } else {
        $env:DATAPILOT_VITE_PROXY_TARGET = $previousViteProxy
    }
}
if (-not $backendProc) {
    Write-Host "[ERROR] Failed to start backend" -ForegroundColor Red
    exit 1
}
Write-Host "[INFO] Backend PID=$($backendProc.Id), stdout/stderr logs: $LogDir"

# Start frontend if exists. Vite-only variables are set only for this child
# process; the backend Settings model rejects unknown DATAPILOT_* variables.
$FrontendDir = Join-Path $ProjectRoot "frontend"
$frontendProc = $null
if (Test-Path $FrontendDir) {
    Write-Host "[INFO] Starting frontend (host=$FrontendBindHost, port=$FrontendPort)..."
    $env:DATAPILOT_VITE_HOST = $FrontendBindHost
    $env:DATAPILOT_VITE_PORT = "$FrontendPort"
    $env:DATAPILOT_VITE_PROXY_TARGET = "http://${ProxyUrlHost}:$Port"
    $frontendLogOut = Join-Path $LogDir "frontend.out.log"
    $frontendLogErr = Join-Path $LogDir "frontend.err.log"
    try {
        $frontendProc = Start-Process `
            -FilePath "npm.cmd" `
            -ArgumentList @("run", "dev", "--", "--strictPort") `
            -WorkingDirectory $FrontendDir `
            -RedirectStandardOutput $frontendLogOut `
            -RedirectStandardError $frontendLogErr `
            -PassThru
    } finally {
        if ($null -eq $previousViteHost) { Remove-Item Env:DATAPILOT_VITE_HOST -ErrorAction SilentlyContinue } else { $env:DATAPILOT_VITE_HOST = $previousViteHost }
        if ($null -eq $previousVitePort) { Remove-Item Env:DATAPILOT_VITE_PORT -ErrorAction SilentlyContinue } else { $env:DATAPILOT_VITE_PORT = $previousVitePort }
        if ($null -eq $previousViteProxy) { Remove-Item Env:DATAPILOT_VITE_PROXY_TARGET -ErrorAction SilentlyContinue } else { $env:DATAPILOT_VITE_PROXY_TARGET = $previousViteProxy }
    }
    if (-not $frontendProc) {
        Write-Host "[ERROR] Failed to start frontend; stopping backend PID=$($backendProc.Id)" -ForegroundColor Red
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
        exit 1
    }
    Write-Host "[INFO] Frontend PID=$($frontendProc.Id), stdout/stderr logs: $LogDir"
}

# Save PIDs in the selected workspace, never in another instance's directory.
$pidObj = [ordered]@{
    workspace_root = $WorkspacePath
    backend = $backendProc.Id
    frontend = if ($frontendProc) { $frontendProc.Id } else { $null }
    backend_host = $BindHost
    backend_port = $Port
    frontend_host = $FrontendBindHost
    frontend_port = $FrontendPort
}
$pidObj | ConvertTo-Json | Out-File -FilePath $PidFile -Encoding utf8

if (-not (Test-LoopbackHost $FrontendBindHost)) {
    if ($FrontendBindHost -ne "0.0.0.0") {
        $lanFrontendUrl = "http://${FrontendBindHost}:$FrontendPort"
    } else {
        $lanFrontendUrl = Get-LanUrl -UrlPort $FrontendPort
    }
    Write-Host ""
    Write-Host "[WARN] HTTP plaintext risk: frontend is bound to $FrontendBindHost." -ForegroundColor Yellow
    Write-Host "       Passwords and session cookies can be sniffed on an untrusted LAN." -ForegroundColor Yellow
    Write-Host "       LAN URL: $lanFrontendUrl" -ForegroundColor Yellow
    Write-Host "       No firewall rule or trusted Origin was added automatically." -ForegroundColor Yellow
    Write-Host "       Add the exact browser Origin to DATAPILOT_TRUSTED_ORIGINS if login returns CSRF_REJECTED." -ForegroundColor Yellow
    Write-Host "       Do not expose this service to the public Internet. Stop with: .\scripts\stop.ps1 -WorkspaceRoot `"$WorkspacePath`"" -ForegroundColor Yellow
}
if (-not (Test-LoopbackHost $BindHost)) {
    Write-Host "[WARN] Backend is also non-loopback ($BindHost); prefer 127.0.0.1 behind the Vite proxy." -ForegroundColor Yellow
}

# Wait for readiness with a deadline. A process created successfully is not
# the same as a healthy backend; failure must be visible to automation.
$healthUrl = "http://${HealthUrlHost}:$Port/healthz"
$deadline = (Get-Date).AddSeconds($WaitSeconds)
$healthy = $false
$lastHealthError = ""
Write-Host "[INFO] Waiting up to ${WaitSeconds}s for backend health..."
while ((Get-Date) -lt $deadline) {
    $backendProc.Refresh()
    if ($backendProc.HasExited) {
        $lastHealthError = "backend exited with code $($backendProc.ExitCode)"
        break
    }
    try {
        $resp = Invoke-WebRequest -Uri $healthUrl -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -eq 200) {
            $healthy = $true
            break
        }
        $lastHealthError = "HTTP $($resp.StatusCode)"
    } catch {
        $lastHealthError = $_.Exception.Message
    }
    $remaining = [int][Math]::Max(0, ($deadline - (Get-Date)).TotalMilliseconds)
    if ($remaining -le 0) { break }
    Start-Sleep -Milliseconds ([Math]::Min(500, $remaining))
}

if (-not $healthy) {
    Write-Host "[ERROR] Backend did not become healthy within ${WaitSeconds}s: $lastHealthError" -ForegroundColor Red
    Write-Host "[ERROR] Logs: $backendLogOut ; $backendLogErr" -ForegroundColor Red
    Write-Host "[INFO] Cleaning up this failed start..."
    & (Join-Path $ScriptDir "stop.ps1") -WorkspaceRoot $WorkspacePath -BackendPort $Port -FrontendPort $FrontendPort -AllowUnmanagedPortStop
    exit 1
}
Write-Host "[OK] Backend healthy: $healthUrl (bind=$BindHost)" -ForegroundColor Green

if ($frontendProc) {
    $frontendUrl = "http://${FrontendHealthUrlHost}:$FrontendPort/"
    $frontendDeadline = (Get-Date).AddSeconds($WaitSeconds)
    $frontendHealthy = $false
    $lastFrontendError = ""
    Write-Host "[INFO] Waiting up to ${WaitSeconds}s for frontend ready..."
    while ((Get-Date) -lt $frontendDeadline) {
        try {
            $frontendResponse = Invoke-WebRequest -Uri $frontendUrl -UseBasicParsing -TimeoutSec 2
            if ($frontendResponse.StatusCode -eq 200) {
                $frontendHealthy = $true
                break
            }
            $lastFrontendError = "HTTP $($frontendResponse.StatusCode)"
        } catch {
            $lastFrontendError = $_.Exception.Message
        }
        $remainingMs = [int][Math]::Max(0, ($frontendDeadline - (Get-Date)).TotalMilliseconds)
        if ($remainingMs -le 0) { break }
        Start-Sleep -Milliseconds ([Math]::Min(500, $remainingMs))
    }
    if (-not $frontendHealthy) {
        Write-Host "[ERROR] Frontend did not become ready within ${WaitSeconds}s: $lastFrontendError" -ForegroundColor Red
        Write-Host "[ERROR] Logs: $frontendLogOut ; $frontendLogErr" -ForegroundColor Red
        & (Join-Path $ScriptDir "stop.ps1") -WorkspaceRoot $WorkspacePath -BackendPort $Port -FrontendPort $FrontendPort -AllowUnmanagedPortStop
        exit 1
    }
    Write-Host "[OK] Frontend ready: $frontendUrl" -ForegroundColor Green
}

Write-Host ""
Write-Host "============================================"
Write-Host "  DataPilot started"
Write-Host "  Workspace: $WorkspacePath"
Write-Host "  Backend:   http://${HealthUrlHost}:$Port (bind=$BindHost)"
Write-Host "  Swagger:   http://${HealthUrlHost}:$Port/docs"
if ($frontendProc) {
    Write-Host "  Frontend:  http://${FrontendHealthUrlHost}:$FrontendPort (bind=$FrontendBindHost)"
}
Write-Host "  Stop:      .\scripts\stop.ps1 -WorkspaceRoot `"$WorkspacePath`""
Write-Host "============================================"
exit 0
