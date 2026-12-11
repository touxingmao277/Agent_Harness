# 构建并校验本地 Skill 运行时和出网代理所需的固定镜像。
[CmdletBinding()]
param(
    [string]$RuntimeImage = $env:LOCAL_SKILL_RUNTIME_IMAGE,
    [string]$BaseImage = $env:LOCAL_SKILL_IMAGE_BASE_IMAGE,
    [string]$RegistryImage = $env:LOCAL_SKILL_IMAGE_REGISTRY_IMAGE,
    [string]$ProxyRepository = $env:LOCAL_SKILL_PROXY_REPOSITORY
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Python virtual environment is unavailable. Create .venv before preparing Local Skill images."
}

& $python -m src.agent.skills.image_preparation `
    --runtime-image $RuntimeImage `
    --base-image $BaseImage `
    --registry-image $RegistryImage `
    --proxy-repository $ProxyRepository
exit $LASTEXITCODE
