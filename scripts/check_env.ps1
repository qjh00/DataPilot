$ErrorActionPreference = "Stop"

function Get-KeyStatus {
    param([string]$Name)

    $processValue = [Environment]::GetEnvironmentVariable($Name, "Process")
    $userValue = [Environment]::GetEnvironmentVariable($Name, "User")
    $machineValue = [Environment]::GetEnvironmentVariable($Name, "Machine")

    if (-not [string]::IsNullOrWhiteSpace($processValue)) {
        return "已配置（当前进程）"
    }
    if (-not [string]::IsNullOrWhiteSpace($userValue)) {
        return "已配置（用户变量，需重开终端或 IDE）"
    }
    if (-not [string]::IsNullOrWhiteSpace($machineValue)) {
        return "已配置（系统变量，需重开终端或 IDE）"
    }
    return "未配置"
}

Write-Host "DataPilot 环境检查（只显示是否配置，不显示密钥值）"

foreach ($name in @("DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY")) {
    $status = Get-KeyStatus -Name $name
    Write-Host ("{0}: {1}" -f $name, $status)
}

Write-Host ("Python: " + (python --version 2>&1))
Write-Host ("uv: " + (uv --version 2>&1))
