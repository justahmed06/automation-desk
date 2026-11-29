@echo off
setlocal
cd /d "%~dp0"
if /i "%~1"=="--create-shortcut" goto create_shortcut
rem Keep the server console available for import progress and startup errors.
start "Automation Desk server" cmd /k python -u main.py
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 60;$i++){try { $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8765/' -TimeoutSec 1; if($r.StatusCode -eq 200){$ok=$true; break} } catch {}; Start-Sleep -Milliseconds 500}; if($ok){Start-Process 'http://127.0.0.1:8765/'} else {Write-Host 'Server did not start. Check the server window.'; exit 1}"
if errorlevel 1 pause
endlocal
exit /b

:create_shortcut
powershell -NoProfile -Command "$ErrorActionPreference = 'Stop'; $folder = (Get-Location).Path; $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $folder 'Automation Desk.lnk')); $shortcut.TargetPath = Join-Path $folder 'Launch Automation Desk.bat'; $shortcut.WorkingDirectory = $folder; $shortcut.IconLocation = (Join-Path $folder 'assets\automation-desk.ico') + ',0'; $shortcut.Description = 'Launch Automation Desk'; $shortcut.Save()"
exit /b %errorlevel%
