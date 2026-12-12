# 启动审批台：http://127.0.0.1:8788
param(
    [string]$DatabaseUrl = ""
)

$project = Split-Path -Parent $PSScriptRoot
Set-Location $project
if ($DatabaseUrl) { $env:SECOPS_DATABASE_URL = $DatabaseUrl }
$env:PYTHONUTF8 = '1'
& .\.venv\Scripts\python.exe -m uvicorn secops.platform.api.main:app --host 127.0.0.1 --port 8788 --reload

