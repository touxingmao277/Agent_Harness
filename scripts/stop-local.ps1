# 根据启动器保存的状态停止本项目服务，可选择同时停止 Skill 拓扑。
[CmdletBinding()]
param(
    [switch]$StopLocalSkillTopology,
    [string]$DataRoot = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$DataRoot = if ($DataRoot) { [System.IO.Path]::GetFullPath($DataRoot) } else { Join-Path $ProjectRoot "data" }
$StatePath = Join-Path $DataRoot "local-dev-state.json"

if (-not (Test-Path -LiteralPath $StatePath)) {
    Write-Output "[local-dev] No launcher state found; no managed services were stopped."
    if ($StopLocalSkillTopology) {
        & (Join-Path $PSScriptRoot "manage-local-skill-topology.ps1") -Action Stop
        exit $LASTEXITCODE
    }
    exit 0
}

$state = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
$remaining = @()
foreach ($service in @($state.services)) {
    $rootProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $($service.pid)" -ErrorAction SilentlyContinue
    $listenerPid = 0
    if ($service.PSObject.Properties.Name -contains "listener_pid" -and $service.listener_pid) {
        $listenerPid = [int]$service.listener_pid
    }
    $listeners = Get-NetTCPConnection -State Listen -LocalPort ([int]$service.port) -ErrorAction SilentlyContinue
    $listener = if ($listenerPid -gt 0) {
        $listeners | Where-Object { $_.OwningProcess -eq $listenerPid } | Select-Object -First 1
    }
    else {
        $listeners | Select-Object -First 1
    }
    if ($listener) {
        $listenerPid = [int]$listener.OwningProcess
    }
    if (-not $rootProcess -and -not $listener) {
        Write-Output "[local-dev] $($service.Name) process tree is already stopped."
        continue
    }

    if (-not $listener) {
        Write-Output "[local-dev] Skipped $($service.Name) PID $($service.pid): recorded listener no longer owns port $($service.port)."
        $remaining += $service
        continue
    }

    $ownedByRoot = $false
    $cursor = $listenerPid
    for ($depth = 0; $depth -lt 16 -and $cursor -gt 0; $depth++) {
        if ($cursor -eq [int]$service.pid) {
            $ownedByRoot = $true
            break
        }
        $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $cursor" -ErrorAction SilentlyContinue
        if (-not $processInfo) { break }
        $cursor = [int]$processInfo.ParentProcessId
    }
    if (-not $ownedByRoot) {
        Write-Output "[local-dev] Skipped $($service.Name): listener PID $listenerPid is not a child of recorded PID $($service.pid)."
        $remaining += $service
        continue
    }

    & taskkill.exe /PID $service.pid /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Output "[local-dev] Failed to stop $($service.Name) process tree."
        $remaining += $service
        continue
    }
    Write-Output "[local-dev] Stopped $($service.Name) process tree (listener PID $listenerPid)."
}

if ($remaining.Count -eq 0) {
    Remove-Item -LiteralPath $StatePath -Force
    Write-Output "[local-dev] Managed local services are stopped."
}
else {
    [PSCustomObject]@{ services = $remaining } | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath $StatePath -Encoding utf8
    Write-Output "[local-dev] Some entries were retained because their PIDs no longer matched the recorded ports."
    exit 1
}

if ($StopLocalSkillTopology) {
    & (Join-Path $PSScriptRoot "manage-local-skill-topology.ps1") -Action Stop
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}
