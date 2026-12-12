$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
docker compose down
Write-Host "已停止。告警日志保留在 lab/docker/manager-logs/"
