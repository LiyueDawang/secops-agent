# A2A HTTP 演示：起本地 API，curl 五端点（PowerShell）
#
# 用法（项目根目录）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\a2a-demo.ps1
#
# 演示内容：agent card → 建 task（高危）→ 查状态（input-required）→
#           resume 批准 → 拿到 artifact → 再建一个低危 task → 取消幂等。

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$port = 8788
$base = "http://127.0.0.1:$port"
$python = ".\.venv\Scripts\python.exe"
$log = Join-Path $env:TEMP "a2a-demo-api.log"

Write-Host "==> 启动 API（$base），日志：$log"
$proc = Start-Process -FilePath $python -ArgumentList "-m","secops.platform.api" `
    -PassThru -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError "$log.err"

try {
    for ($i = 0; $i -lt 40; $i++) {
        try { Invoke-RestMethod "$base/health" | Out-Null; break } catch { Start-Sleep -Milliseconds 500 }
    }

    $headers = @{ "X-Tenant-Id" = "t1"; "Content-Type" = "application/json" }

    $stamp = Get-Date -Format 'HHmmss'
    $highId = "A2A-DEMO-SSH-$stamp"
    $lowId = "A2A-DEMO-LOW-$stamp"

    Write-Host "`n==> 1) agent card"
    Invoke-RestMethod "$base/.well-known/agent-card.json" | ConvertTo-Json -Depth 6

    Write-Host "`n==> 2) 建高危 task（SSH 暴破）"
    $high = @{
        task_id = $highId
        alert = @{ rule = "ssh_bruteforce"; host = "web-01"; src_ip = "203.0.113.5"; severity_hint = "high"; frequency = 8 }
    } | ConvertTo-Json -Depth 5
    Invoke-RestMethod "$base/tasks" -Method Post -Headers $headers -Body $high | ConvertTo-Json -Depth 6

    Write-Host "`n==> 3) 查状态（应为 input-required，带审批动作）"
    Invoke-RestMethod "$base/tasks/$highId" -Headers $headers | ConvertTo-Json -Depth 6

    Write-Host "`n==> 4) resume 批准（任务变为 completed，artifact 含动作结果）"
    $resume = @{ approved = $true; approver = "demo"; note = "演示批准" } | ConvertTo-Json
    Invoke-RestMethod "$base/tasks/$highId/resume" -Method Post -Headers $headers -Body $resume | ConvertTo-Json -Depth 6

    Write-Host "`n==> 5) 低危 task + 取消幂等"
    $low = @{
        task_id = $lowId
        alert = @{ rule = "port_scan_internal"; host = "pc-07"; src_ip = "10.0.0.8"; severity_hint = "low" }
    } | ConvertTo-Json -Depth 5
    Invoke-RestMethod "$base/tasks" -Method Post -Headers $headers -Body $low | ConvertTo-Json -Depth 4
    Invoke-RestMethod "$base/tasks/$lowId/cancel" -Method Post -Headers $headers | ConvertTo-Json -Depth 4

    Write-Host "`n==> 演示完成：五端点全部走通（card / create / get / resume / cancel）"
}
finally {
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    Write-Host "==> API 已停止"
}
