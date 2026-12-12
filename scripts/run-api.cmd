@echo off
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"

if not "%~1"=="" set "SECOPS_DATABASE_URL=%~1"
if not "%~2"=="" set "SECOPS_TOOL_TRANSPORT=%~2"
set "PYTHONUTF8=1"

echo Starting SecOps approval console on http://127.0.0.1:8788
if defined SECOPS_DATABASE_URL (
    echo Database: %SECOPS_DATABASE_URL%
) else (
    echo Database: SQLite default data\api-store.db
)
if defined SECOPS_TOOL_TRANSPORT (
    echo Tools:    %SECOPS_TOOL_TRANSPORT%
) else (
    echo Tools:    local
)
".venv\Scripts\python.exe" -m secops.platform.api

