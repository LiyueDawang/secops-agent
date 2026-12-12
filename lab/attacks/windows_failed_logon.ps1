param(
    [string]$Target = "127.0.0.1",
    [int]$Count = 15
)

# 在 pc-07 上管理员 PowerShell 执行：制造 4625 登录失败事件。
# 前置：auditpol /set /subcategory:"Logon" /failure:enable

if ($Target -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|127\.0\.0\.1$)') {
    throw "只允许内网靶机，拒绝 $Target"
}

Write-Host "==> 对 $Target 制造 $Count 次失败登录"
for ($i = 1; $i -le $Count; $i++) {
    net use "\\$Target\IPC$" /user:".\svc_lab" "WrongPass!$i" 2>$null | Out-Null
    Start-Sleep -Milliseconds 300
}
net use "\\$Target\IPC$" /delete 2>$null | Out-Null

Write-Host "==> 完成。等 30–60 秒，在 Wazuh 里看 4625 / windows_security"
