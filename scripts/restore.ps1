# DP-019 / BE-001 restore.ps1 - ASCII-only for Windows PowerShell 5.1
# Stop the backend before a real restore.
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts/restore.ps1 -BackupDir backup/20261205_xxx -DryRun
#   powershell -ExecutionPolicy Bypass -File scripts/restore.ps1 -BackupDir backup/20261205_xxx -Yes

[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)]
    [string]$BackupDir,
    [switch]$DryRun,
    [switch]$Yes
)

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$ImplScript = Join-Path $ScriptDir "backup_workspace.py"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $ImplScript)) {
    Write-Host "[ERROR] Restore entrypoint not found: $ImplScript" -ForegroundColor Red
    exit 1
}

if (-not [System.IO.Path]::IsPathRooted($BackupDir)) {
    $BackupDir = Join-Path $ProjectRoot $BackupDir
}
try {
    $BackupDir = (Resolve-Path -LiteralPath $BackupDir -ErrorAction Stop).Path
} catch {
    Write-Host "[ERROR] Backup directory not found: $BackupDir" -ForegroundColor Red
    exit 1
}

Write-Host "[INFO] Project root: $ProjectRoot"
Write-Host "[INFO] Backup dir: $BackupDir"

$CliArgs = @(
    $ImplScript,
    "--workspace-root", $ProjectRoot,
    "restore", $BackupDir
)

if ($DryRun) {
    $CliArgs += "--dry-run"
} else {
    Write-Host "[WARN] Stop the backend before restoring." -ForegroundColor Yellow
    Write-Host "[WARN] This overwrites files listed in the backup manifest under data/ uploads/ exports/." -ForegroundColor Yellow
    Write-Host "[WARN] Current persistent data will first be copied to a verified pre_restore_* backup." -ForegroundColor Yellow
    if (-not $Yes) {
        $confirm = Read-Host "Type 'y' to continue"
        if ($confirm -ne "y" -and $confirm -ne "Y") {
            Write-Host "[INFO] Cancelled. No data was changed."
            exit 0
        }
    }
    $CliArgs += "--yes"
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
        Write-Host "[ERROR] Restore failed with exit code $exitCode" -ForegroundColor Red
        exit $exitCode
    }
    if ($DryRun) {
        Write-Host "[OK] Dry run passed. No data was changed and no pre-restore backup was created." -ForegroundColor Green
    } else {
        Write-Host "[OK] Restore completed. Review pre_backup_path in the JSON output before restarting." -ForegroundColor Green
    }
} finally {
    Pop-Location
}
