# scripts

Windows PowerShell 5.1 默认可能是 `Restricted`，直接运行 `.ps1` 会报：

```
SecurityError: ... cannot be loaded because running scripts is disabled on this system
```

三个办法（推荐前两个，不改系统设置）：

| 方式 | 命令 |
|---|---|
| `.cmd` 包装（推荐） | `.\scripts\run-api.cmd` |
| Python 模块入口 | `.\.venv\Scripts\python.exe -m secops.platform.api` |
| 单次绕过策略 | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-api.ps1` |
| 永久放开（可选） | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |

`start-postgres` 同理：`.\scripts\start-postgres.cmd`。

