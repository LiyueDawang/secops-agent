# 启动一个本地 Postgres（开发/集成测试用），并跑 Alembic 迁移。
$ErrorActionPreference = 'Stop'
$name = 'secops-postgres'
$port = 55432
$url = "postgresql+psycopg2://secops:secops@127.0.0.1:$port/secops"

docker rm -f $name *> $null
docker run -d --name $name `
    -e POSTGRES_USER=secops `
    -e POSTGRES_PASSWORD=secops `
    -e POSTGRES_DB=secops `
    -p "${port}:5432" `
    postgres:16-alpine | Out-Null

Write-Host "==> 等待 Postgres 就绪"
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    docker exec $name pg_isready -U secops *> $null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Seconds 1
}
if (-not $ready) { throw "Postgres 没起来：docker logs $name" }

$project = Split-Path -Parent $PSScriptRoot
Set-Location $project
$env:SECOPS_DATABASE_URL = $url
$env:PYTHONUTF8 = '1'
Write-Host "==> Alembic upgrade head"
& .\.venv\Scripts\python.exe -m alembic upgrade head

Write-Host ""
Write-Host "Postgres 就绪：$url"
Write-Host "集成测试："
Write-Host "  `$env:SECOPS_TEST_POSTGRES = '$url'"
Write-Host "  .\.venv\Scripts\python.exe -m pytest tests\test_postgres.py -q"
