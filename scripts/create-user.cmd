@echo off
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"
set "PYTHONUTF8=1"
if "%~1"=="" (
    echo ??:
    echo   scripts\create-user.cmd --username admin --role admin --tenant t1
    echo   scripts\create-user.cmd --username alice --role analyst --tenant t1
    echo ?? --password ??????
    exit /b 1
)
".venv\Scripts\python.exe" -m secops.platform.auth.cli create-user %*

