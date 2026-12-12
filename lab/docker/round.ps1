param(
    [int]$Failures = 20,
    [int]$Success = 3,
    [int]$WaitSeconds = 25
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$py = Join-Path $project '.venv\Scripts\python.exe'
$alertsJson = Join-Path $PSScriptRoot 'manager-logs\alerts\alerts.json'
$dataset = Join-Path $project 'lab\dataset'
$alertsJsonl = Join-Path $dataset 'alerts.jsonl'
$rawJsonl = Join-Path $dataset 'raw.jsonl'
$stateJson = Join-Path $dataset 'state.json'
$labels = Join-Path $dataset 'labels.jsonl'

Write-Host "==> 1/4 SSH 失败登录 $Failures 次（爆破）"
docker exec attacker /attacks/ssh_bruteforce.sh web-01 $Failures

Write-Host "==> 2/4 正常登录 $Success 次（良性噪音）"
docker exec attacker /attacks/normal_login.sh web-01 $Success

Write-Host "==> 3/4 改 /etc/hosts（FIM）"
docker exec web-01 bash -c "echo '# lab tamper' >> /etc/hosts"

Write-Host "==> 等待 Wazuh 写告警（${WaitSeconds}s）"
Start-Sleep -Seconds $WaitSeconds

if (-not (Test-Path $alertsJson)) {
    Write-Warning "还没有 $alertsJson"
    docker logs --tail 30 wazuh-manager
    exit 1
}

Write-Host "==> 4/4 增量采集"
& $py -m secops.ingest.cli `
    --source file --input $alertsJson `
    --out $alertsJsonl --raw-out $rawJsonl --state $stateJson

if ((Test-Path $labels) -and ((Get-Item $labels).Length -gt 0)) {
    Write-Host "==> 回放 + 评测"
    & $py -m secops.ingest.replay `
        --input $alertsJsonl `
        --store (Join-Path $project 'data\lab-replay.db') `
        --checkpoints (Join-Path $project 'data\lab-replay-ckpt.db') `
        --predictions-out (Join-Path $project 'data\lab-predictions.jsonl') `
        --auto-approve
    & $py -m secops.eval.cli `
        --labels $labels `
        --predictions (Join-Path $project 'data\lab-predictions.jsonl')
} else {
    Write-Host ""
    Write-Host "还没有标注。先看 $alertsJsonl，把 50 条写进 $labels，再跑："
    Write-Host "  python -m secops.ingest.replay ... --auto-approve"
    Write-Host "  python -m secops.eval.cli --labels ... --predictions ..."
}
