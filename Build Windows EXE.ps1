$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python -m PyInstaller --noconfirm --onefile --name AutomationDesk `
        --collect-submodules uvicorn --collect-data reportlab --collect-data googleapiclient desktop.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
}
finally {
    Pop-Location
}
