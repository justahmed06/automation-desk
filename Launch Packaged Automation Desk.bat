@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist "desk.db" (
    echo Place this launcher in your existing Automation Desk workspace with desk.db.
    pause
    exit /b 1
)
if not exist "dist\AutomationDesk.exe" (
    echo Build or place AutomationDesk.exe in the dist folder beside this launcher.
    pause
    exit /b 1
)
set "DESK_DB_PATH=%CD%\desk.db"
set "DESK_OUTPUT_ROOT=%CD%\output"
set "DESK_CREDENTIALS_DIR=%CD%\credentials"
start "" "%CD%\dist\AutomationDesk.exe"
