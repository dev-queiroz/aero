param(
    [Parameter(Mandatory)][ValidatePattern('^/sdcard/[a-zA-Z0-9_ .()/+-]+\.(pcap|pcapng)$')][string]$Arquivo,
    [Parameter(Mandatory)][ipaddress]$AndroidIp
)
$ErrorActionPreference = 'Stop'
$peer = $AndroidIp.IPAddressToString
if ($AndroidIp.AddressFamily -ne 'InterNetwork' -or $peer -eq '192.168.4.153') {
    throw 'Informe o IPv4 do Android registrado durante a captura.'
}
$adb = (Get-Command adb.exe).Source
$installed = & $adb -d shell cmd package list packages --user 0 -i com.tzh.wifi.wificam.activity
if ($LASTEXITCODE -ne 0 -or $installed -notmatch 'installer=com\.android\.vending$') {
    throw 'ADB USB ou instalacao oficial do WiFi_CAM nao confirmados.'
}
$stamp = [datetime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ')
$folder = (New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot "resultados\android-video-$stamp")).FullName
$pcap = Join-Path $folder ([IO.Path]::GetFileName($Arquivo))
& $adb -d pull $Arquivo $pcap
if ($LASTEXITCODE -ne 0) { throw 'Falha ao copiar captura existente do Android.' }
Get-FileHash -LiteralPath $pcap | Format-List | Out-String |
    Set-Content -LiteralPath (Join-Path $folder 'sha256.txt') -Encoding UTF8
$python = Join-Path $PSScriptRoot '.aero-venv\Scripts\python.exe'
& $python (Join-Path $PSScriptRoot 'aero_bancada.py') $pcap (Join-Path $folder 'bancada') --peer $peer
if ($LASTEXITCODE -ne 0) { throw "Falha na analise. Captura preservada em $pcap." }
Write-Host "Evidencias em $folder"
