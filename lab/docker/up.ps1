param(
    [switch]$Rebuild
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$image = 'wazuh-lab-manager:4.14.11'
docker image inspect $image *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "==> 本地没有 $image，从镜像源拉取（约 2.9GB，慢的话耐心等）"
    docker pull docker.1ms.run/wazuh/wazuh-manager:4.14.11
    if ($LASTEXITCODE -ne 0) { throw "拉取 manager 镜像失败" }
    docker tag docker.1ms.run/wazuh/wazuh-manager:4.14.11 $image
}

$agentDeb = Join-Path $PSScriptRoot 'packages\wazuh-agent_4.14.11-1_amd64.deb'
if (-not (Test-Path $agentDeb)) {
    Write-Host "==> 下载 wazuh-agent deb（约 13MB）"
    New-Item -ItemType Directory -Force (Split-Path $agentDeb) | Out-Null
    curl.exe -fsSL --http1.1 --retry 3 -o $agentDeb `
        'https://packages.wazuh.com/4.x/apt/pool/main/w/wazuh-agent/wazuh-agent_4.14.11-1_amd64.deb'
}

$composeArgs = @('compose', 'up', '-d')
if ($Rebuild) { $composeArgs += '--build' }

Write-Host "==> 启动 Wazuh 实验室（manager + web-01 + attacker）"
docker @composeArgs
if ($LASTEXITCODE -ne 0) { throw "docker compose 启动失败" }

Start-Sleep -Seconds 5
docker compose ps

Write-Host "`n==> 等待 web-01 注册（最多 90 秒）"
$registered = $false
for ($i = 0; $i -lt 30; $i++) {
    $agents = docker exec wazuh-manager /var/ossec/bin/agent_control -l 2>$null
    if ($agents -match 'web-01') { $registered = $true; break }
    Start-Sleep -Seconds 3
}

if ($registered) {
    docker exec wazuh-manager /var/ossec/bin/agent_control -l
    Write-Host "`nOK。下一步：.\round.ps1"
} else {
    Write-Warning "web-01 尚未注册。看日志：docker logs --tail 50 web-01"
}
