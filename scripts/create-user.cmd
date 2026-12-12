@echo off
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"
set "PYTHONUTF8=1"
if "%~1"=="" (
    echo 用法:
    echo   scripts\create-user.cmd --username admin --role admin --tenant t1
    echo   scripts\create-user.cmd --username alice --role analyst --tenant t1
    echo 不填 --password 会交互输入。
    exit /b 1
)
".venv\Scripts\python.exe" -m secops.auth.cli create-user %*
