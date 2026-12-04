param(
    [string]$DistPath = 'dist',
    [string]$OAuthClientPath
)

$ErrorActionPreference = 'Stop'
$oauthArgs = @()
if ($OAuthClientPath) {
    $clientFile = Get-Item -LiteralPath $OAuthClientPath
    if ($clientFile.Name -cne 'gmail-oauth-client.json') {
        throw 'Name the Google Desktop OAuth client file gmail-oauth-client.json before bundling it.'
    }
    $config = Get-Content -LiteralPath $clientFile.FullName -Raw | ConvertFrom-Json
    $allowedFields = @('client_id', 'project_id', 'auth_uri', 'token_uri', 'auth_provider_x509_cert_url', 'client_secret', 'redirect_uris')
    $extraFields = $config.installed.PSObject.Properties.Name | Where-Object { $_ -notin $allowedFields }
    if (($config.PSObject.Properties.Name -join ',') -cne 'installed' -or $extraFields -or
        $config.installed.client_id -notmatch '\.apps\.googleusercontent\.com$' -or
        $config.installed.auth_uri -notin @('https://accounts.google.com/o/oauth2/auth', 'https://accounts.google.com/o/oauth2/v2/auth') -or
        $config.installed.token_uri -ne 'https://oauth2.googleapis.com/token') {
        throw 'Bundle only a Google Desktop OAuth client configuration. Do not bundle authorization tokens.'
    }
    $oauthArgs = @('--add-data', "$($clientFile.FullName):assets")
}
Push-Location $PSScriptRoot
try {
    python -m PyInstaller --noconfirm --onefile --name AutomationDesk --distpath $DistPath `
        --icon 'assets/automation-desk.ico' --add-data 'assets/automation-desk.ico:assets' `
        --add-data 'assets/automation-desk.png:assets' `
        --collect-submodules uvicorn --collect-data reportlab --collect-data googleapiclient @oauthArgs desktop.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
}
finally {
    Pop-Location
}
