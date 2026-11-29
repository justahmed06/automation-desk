param([string]$DistPath = 'dist')

$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python -m PyInstaller --noconfirm --onefile --name AutomationDesk --distpath $DistPath `
        --icon 'assets/automation-desk.ico' --add-data 'assets/automation-desk.ico:assets' `
        --add-data 'assets/automation-desk.png:assets' `
        --collect-submodules uvicorn --collect-data reportlab --collect-data googleapiclient desktop.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
}
finally {
    Pop-Location
}
