[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Start", "Status", "Stop", "Reset")]
    [string]$Action,
    [switch]$VerifyPublicEgress
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Python virtual environment is unavailable. Create .venv before managing Local Skill topology."
}

$arguments = @("-m", "src.agent.skills.topology", "--action", $Action, "--json")
if ($VerifyPublicEgress) {
    $arguments += "--verify-public-egress"
}
Push-Location $projectRoot
try {
    & $python @arguments
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
