# 启动本地测试 ERP、MCP、API 和前端；检查端口并记录本次进程。
[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$WithLocalSkillTopology,
    [switch]$OpenBrowser,
    [ValidateRange(1, 65535)][int]$ErpPort = 8081,
    [ValidateRange(1, 65535)][int]$McpPort = 9000,
    [ValidateRange(1, 65535)][int]$ApiPort = 8000,
    [ValidateRange(1, 65535)][int]$FrontendPort = 3000,
    [string]$DataRoot = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$DataRoot = if ($DataRoot) { [System.IO.Path]::GetFullPath($DataRoot) } else { Join-Path $ProjectRoot "data" }
$LogsRoot = Join-Path $DataRoot "logs"
$StatePath = Join-Path $DataRoot "local-dev-state.json"
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$NodeExe = (Get-Command node -ErrorAction Stop).Source
$NextCli = Join-Path $ProjectRoot "frontend\node_modules\next\dist\bin\next"
Import-Module (Join-Path $PSScriptRoot "local-launcher.psm1") -Force

function Write-LauncherMessage([string]$Message) {
    Write-Output "[local-dev] $Message"
}

function Get-ListeningProcess([int]$Port) {
    return Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

function Test-HttpEndpoint([string]$Url) {
    try {
        $request = [System.Net.WebRequest]::Create($Url)
        $request.Method = "GET"
        $request.Timeout = 3000
        $request.ReadWriteTimeout = 3000
        $response = $request.GetResponse()
        return [int]$response.StatusCode -ge 200 -and [int]$response.StatusCode -lt 300
    }
    catch {
        return $false
    }
    finally {
        if ($response) { $response.Dispose() }
    }
}

function Wait-ForService($Service, [int]$ProcessId, [string]$Stderr) {
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline) {
        if ($Service.HealthUrl) {
            if (Test-HttpEndpoint $Service.HealthUrl) {
                return
            }
        }
        elseif (Get-ListeningProcess $Service.Port) {
            return
        }
        if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) {
            throw "$($Service.Name) process exited before becoming ready. Check $Stderr."
        }
        Start-Sleep -Milliseconds 500
    }
    throw "$($Service.Name) did not become ready on port $($Service.Port). Check $LogsRoot."
}

function Set-ProcessEnvironment([hashtable]$Values) {
    $original = @{}
    foreach ($name in $Values.Keys) {
        $original[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
        [Environment]::SetEnvironmentVariable($name, [string]$Values[$name], "Process")
    }
    return $original
}

function Restore-ProcessEnvironment([hashtable]$Original) {
    foreach ($name in $Original.Keys) {
        [Environment]::SetEnvironmentVariable($name, $Original[$name], "Process")
    }
}

function Start-ManagedService($Service) {
    $stdout = Join-Path $LogsRoot ("{0}-{1}.out.log" -f $Service.Id, $Service.Port)
    $stderr = Join-Path $LogsRoot ("{0}-{1}.err.log" -f $Service.Id, $Service.Port)
    $originalEnvironment = Set-ProcessEnvironment $Service.Environment
    try {
        $process = Start-Process -FilePath $Service.Executable -ArgumentList $Service.Arguments `
            -WorkingDirectory $Service.WorkingDirectory -WindowStyle Hidden `
            -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
    }
    finally {
        Restore-ProcessEnvironment $originalEnvironment
    }
    return [PSCustomObject]@{
        name = $Service.Name
        id = $Service.Id
        pid = $process.Id
        listener_pid = $null
        port = $Service.Port
        stdout = $stdout
        stderr = $stderr
    }
}

function Assert-Prerequisites {
    if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot ".env"))) {
        throw "Missing .env in $ProjectRoot. Copy .env.example and configure local values first."
    }
    if (-not (Test-Path -LiteralPath $PythonExe)) {
        throw "Missing $PythonExe. Create the project virtual environment before starting services."
    }
    if (-not (Test-Path -LiteralPath $NextCli)) {
        throw "Missing frontend/node_modules. Run npm install in frontend before starting services."
    }
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker CLI is required for the Agent sandbox but was not found."
    }
    $previousErrorAction = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker inspect --format '{{.State.Running}}' erp-sandbox 2>$null | Out-Null
    $dockerExitCode = $LASTEXITCODE
    $ErrorActionPreference = $previousErrorAction
    if ($dockerExitCode -ne 0) {
        throw "Docker container erp-sandbox is not available. Start it before launching the Agent."
    }
}

$services = @(
    [PSCustomObject]@{
        Name = "ERP"; Id = "erp"; Port = $ErpPort; HealthUrl = "http://127.0.0.1:$ErpPort/docs"
        Executable = $PythonExe; WorkingDirectory = $ProjectRoot
        Arguments = @("-m", "uvicorn", "src.test_erp.app:app", "--host", "127.0.0.1", "--port", "$ErpPort")
        Environment = @{}
    },
    [PSCustomObject]@{
        Name = "MCP"; Id = "mcp"; Port = $McpPort; HealthUrl = "http://127.0.0.1:$McpPort/sse"
        Executable = $PythonExe; WorkingDirectory = $ProjectRoot
        Arguments = @("-m", "src.mcp_server.server_main")
        Environment = @{ ERP_BASE_URL = "http://127.0.0.1:$ErpPort"; MCP_HOST = "127.0.0.1"; MCP_PORT = "$McpPort"; PYTHONUTF8 = "1" }
    },
    [PSCustomObject]@{
        Name = "API"; Id = "api"; Port = $ApiPort; HealthUrl = "http://127.0.0.1:$ApiPort/health/ready"
        Executable = $PythonExe; WorkingDirectory = $ProjectRoot
        Arguments = @("-m", "uvicorn", "src.api_view.web_main:app", "--host", "127.0.0.1", "--port", "$ApiPort", "--workers", "1")
        Environment = @{ ERP_BASE_URL = "http://127.0.0.1:$ErpPort"; MCP_SERVER_URL = "http://127.0.0.1:$McpPort" }
    },
    [PSCustomObject]@{
        Name = "Frontend"; Id = "frontend"; Port = $FrontendPort; HealthUrl = "http://127.0.0.1:$FrontendPort/"
        Executable = $NodeExe; WorkingDirectory = (Join-Path $ProjectRoot "frontend")
        Arguments = @($NextCli, "dev", "-p", "$FrontendPort")
        Environment = @{ NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:$ApiPort/api" }
    }
)

Write-LauncherMessage "Project root: $ProjectRoot"
Write-LauncherMessage "Local services bind to 127.0.0.1."
if ($CheckOnly) {
    Write-LauncherMessage "CHECK ONLY - no service will be started."
    foreach ($service in $services) {
        $listener = Get-ListeningProcess $service.Port
        $state = if ($listener) { "occupied by PID $($listener.OwningProcess)" } else { "available" }
        Write-LauncherMessage ("{0} :{1} {2}" -f $service.Name, $service.Port, $state)
    }
    Push-Location $ProjectRoot
    try {
        $runtimeDiagnostics = & $PythonExe -c "import json; from src.agent.config import get_local_skill_runtime_diagnostics; print(json.dumps(get_local_skill_runtime_diagnostics()))"
        if ($LASTEXITCODE -eq 0) {
            Write-LauncherMessage "Local Skill configuration diagnostics: $runtimeDiagnostics"
        }
        else {
            Write-LauncherMessage "Local Skill configuration diagnostics unavailable."
        }
    }
    finally {
        Pop-Location
    }
    exit 0
}

Assert-Prerequisites
New-Item -ItemType Directory -Force -Path $LogsRoot | Out-Null

if ($WithLocalSkillTopology) {
    Write-LauncherMessage "Starting managed Local Skill topology."
    & (Join-Path $PSScriptRoot "manage-local-skill-topology.ps1") -Action Start
    if ($LASTEXITCODE -ne 0) {
        throw "Local Skill topology did not become ready; application services were not started."
    }
}

if (Test-Path -LiteralPath $StatePath) {
    throw "Launcher state already exists at $StatePath. Run scripts/stop-local.ps1 before starting another managed set of services."
}

$started = @()
try {
    foreach ($service in $services) {
        $listener = Get-ListeningProcess $service.Port
        if ($listener) {
            if ($service.HealthUrl -and (Test-HttpEndpoint $service.HealthUrl)) {
                Write-LauncherMessage ("Reusing healthy {0} on :{1}." -f $service.Name, $service.Port)
                continue
            }
            throw ("Port {0} for {1} is already occupied by PID {2}; refusing to replace an existing process." -f $service.Port, $service.Name, $listener.OwningProcess)
        }

        Write-LauncherMessage ("Starting {0} on :{1}." -f $service.Name, $service.Port)
        $record = Start-ManagedService $service
        $started += $record
        Wait-ForService $service $record.pid $record.stderr
        $listener = Get-ListeningProcess $service.Port
        if (-not $listener) {
            throw "$($service.Name) stopped listening immediately after startup."
        }
        $record.listener_pid = [int]$listener.OwningProcess
    }

    if ($started.Count -gt 0) {
        [PSCustomObject]@{
            started_at = (Get-Date).ToString("o")
            project_root = $ProjectRoot
            services = $started
        } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $StatePath -Encoding utf8
    }

    Write-LauncherMessage "Ready: http://localhost:$FrontendPort"
    Write-LauncherMessage "Logs: $LogsRoot"
    if ($OpenBrowser) {
        Start-Process "http://localhost:$FrontendPort"
    }
}
catch {
    foreach ($record in $started) {
        Stop-StartedProcessTree -Pid $record.pid
    }
    throw
}
