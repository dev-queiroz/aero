$AeroIdentityPath = Join-Path $PSScriptRoot 'aero-rede.local.json'
if (!(Test-Path -LiteralPath $AeroIdentityPath -PathType Leaf)) {
    throw 'Crie aero-rede.local.json conforme aero-rede.example.json.'
}
$AeroIdentity = Get-Content -LiteralPath $AeroIdentityPath -Raw | ConvertFrom-Json
if ($AeroIdentity.ssid -isnot [string] -or [string]::IsNullOrWhiteSpace($AeroIdentity.ssid) -or
    $AeroIdentity.bssid -isnot [string] -or $AeroIdentity.bssid -notmatch '^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$') {
    throw 'SSID ou BSSID invalido em aero-rede.local.json.'
}
$AeroSsid = [regex]::Escape($AeroIdentity.ssid)
$AeroBssid = [regex]::Escape($AeroIdentity.bssid)
