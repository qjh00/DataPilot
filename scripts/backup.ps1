# DP-019 / BE-001 backup.ps1 - ASCII-only for Windows PowerShell 5.1
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts/backup.ps1
#   powershell -ExecutionPolicy Bypass -File scripts/backup.ps1 -Name pre-deploy

[CmdletBinding()]
param(
    [string]$Name = "",
    [string]$BackupDir = ""
)

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$ImplScript = Join-Path $ScriptDir "backup_workspace.py"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $ImplScript)) {
    Write-Host "[ERROR] Backup entrypoint not found: $ImplScript" -ForegroundColor Red
    exit 1
}

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $ProjectRoot "backup"
} elseif (-not [System.IO.Path]::IsPathRooted($BackupDir)) {
    $BackupDir = Join-Path $ProjectRoot $BackupDir
}
$BackupFull = [System.IO.Path]::GetFullPath($BackupDir)
$AllowedRoot = [System.IO.Path]::GetFullPath((Join-Path $ProjectRoot "backup"))
$AllowedPrefix = $AllowedRoot.TrimEnd('\') + '\'
if (
    -not $BackupFull.Equals($AllowedRoot, [System.StringComparison]::OrdinalIgnoreCase) -and
    -not $BackupFull.StartsWith($AllowedPrefix, [System.StringComparison]::OrdinalIgnoreCase)
) {
    Write-Host "[ERROR] Backup dir must be inside workspace backup/: $BackupFull" -ForegroundColor Red
    exit 1
}

Write-Host "[INFO] Project root: $ProjectRoot"
Write-Host "[INFO] Backup dir: $BackupFull"

$CliArgs = @($ImplScript, "--workspace-root", $ProjectRoot, "--backup-dir", $BackupFull, "create")
if (-not [string]::IsNullOrWhiteSpace($Name)) {
    $CliArgs += @("--name", $Name)
}

Push-Location $ProjectRoot
try {
    if (Test-Path -LiteralPath $Python) {
        & $Python @CliArgs
    } elseif (Get-Command uv -ErrorAction SilentlyContinue) {
        uv run python @CliArgs
    } else {
        Write-Host "[ERROR] Neither .venv Python nor uv is available." -ForegroundColor Red
        exit 1
    }
    if ($null -eq $LASTEXITCODE) {
        Write-Host "[ERROR] Python did not produce an exit code." -ForegroundColor Red
        exit 1
    }
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        Write-Host "[ERROR] Backup failed with exit code $exitCode" -ForegroundColor Red
        exit $exitCode
    }
    Write-Host "[OK] Backup completed and self-verified. See JSON above for path and file count." -ForegroundColor Green
} finally {
    Pop-Location
}
