param(
    [string]$DistPath = 'dist',
    [string]$OAuthClientPath
)

$ErrorActionPreference = 'Stop'
$oauthArgs = @()
$oauthConfig = $null
if ($OAuthClientPath) {
    $clientFile = Get-Item -LiteralPath $OAuthClientPath
    $config = Get-Content -LiteralPath $clientFile.FullName -Raw | ConvertFrom-Json -ErrorAction Stop
    $allowedFields = @('client_id', 'project_id', 'auth_uri', 'token_uri', 'auth_provider_x509_cert_url', 'client_secret', 'redirect_uris')
    $extraFields = $config.installed.PSObject.Properties.Name | Where-Object { $_ -notin $allowedFields }
    if (($config.PSObject.Properties.Name -join ',') -cne 'installed' -or $extraFields -or
        $config.installed.client_id -notmatch '\.apps\.googleusercontent\.com$' -or
        $config.installed.client_secret -cnotmatch '^[-_A-Za-z0-9]+$' -or
        $config.installed.auth_uri -notin @('https://accounts.google.com/o/oauth2/auth', 'https://accounts.google.com/o/oauth2/v2/auth') -or
        $config.installed.token_uri -ne 'https://oauth2.googleapis.com/token') {
        throw 'Bundle only a Google Desktop OAuth client configuration. Do not bundle authorization tokens.'
    }
    $oauthConfig = @{ installed = @{
        client_id = [string]$config.installed.client_id
        client_secret = [string]$config.installed.client_secret
        auth_uri = [string]$config.installed.auth_uri
        token_uri = [string]$config.installed.token_uri
    } }
}
Push-Location $PSScriptRoot
$oauthStage = $null
try {
    if ($oauthConfig) {
        $oauthStage = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
        New-Item -ItemType Directory -Path $oauthStage | Out-Null
        $stagedClient = Join-Path $oauthStage 'gmail-oauth-client.json'
        $oauthConfig | ConvertTo-Json | Set-Content -LiteralPath $stagedClient -Encoding UTF8
        $oauthArgs = @('--add-data', "${stagedClient}:assets")
    }
    python -m PyInstaller --noconfirm --onefile --name AutomationDesk --distpath $DistPath `
        --icon 'assets/automation-desk.ico' --add-data 'assets/automation-desk.ico:assets' `
        --add-data 'assets/automation-desk.png:assets' `
        --collect-submodules uvicorn --collect-data reportlab --collect-data googleapiclient @oauthArgs desktop.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
}
finally {
    Pop-Location
    if ($oauthStage) {
        if (Test-Path -LiteralPath $stagedClient) { Remove-Item -LiteralPath $stagedClient }
        Remove-Item -LiteralPath $oauthStage
    }
}
