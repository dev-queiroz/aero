param(
    [Parameter(Mandatory)][string]$Ssid,
    [Parameter(Mandatory)][ipaddress]$AndroidIp,
    [switch]$T6Desligado,
    [switch]$SomenteVerificar
)

$ErrorActionPreference = 'Stop'
if (!$T6Desligado) { throw 'Confirme fisicamente que o T6 esta desligado antes de usar -T6Desligado.' }
if ([string]::IsNullOrWhiteSpace($Ssid) -or $Ssid -match '^(WIFI_8K_|FLOW[-_]WIFI)') {
    throw 'Informe o SSID exclusivo do laboratorio. SSIDs de drone sao recusados.'
}
$peer = $AndroidIp.IPAddressToString
if ($peer -notmatch '^192\.168\.4\.\d{1,3}$' -or $peer -in '192.168.4.0','192.168.4.153','192.168.4.255') {
    throw 'Use o IPv4 dedicado do Android na rede 192.168.4.0/24.'
}

$adb = (Get-Command adb.exe -ErrorAction Stop).Source
$package = 'com.tzh.wifi.wificam.activity'
function Invoke-AdbUsb {
    $result = @(& $adb -d @args)
    if ($LASTEXITCODE -ne 0) { throw "ADB por USB falhou: $($args -join ' ')." }
    $result
}
if ((Invoke-AdbUsb get-state) -ne 'device') { throw 'ADB por USB indisponivel.' }
$installed = (Invoke-AdbUsb shell cmd package list packages --user 0 -i $package) -join ' '
if ($installed -notmatch '^package:com\.tzh\.wifi\.wificam\.activity\s+installer=com\.android\.vending$') {
    throw 'Instalacao pelo Google Play nao confirmada no perfil principal.'
}
if ((Invoke-AdbUsb shell settings get global airplane_mode_on) -ne '1') {
    throw 'Ative modo aviao no Android e religue apenas o Wi-Fi do laboratorio.'
}
$androidWifi = (Invoke-AdbUsb shell cmd wifi status) -join [Environment]::NewLine
$escapedSsid = [regex]::Escape($Ssid)
if ($androidWifi -cnotmatch ('(?m)^Wifi is connected to "' + $escapedSsid + '"\s*$') -or
    $androidWifi -notmatch ('\bIP:\s*/?' + [regex]::Escape($peer) + '(?:[,\s]|$)')) {
    throw 'O Android deve estar na rede de laboratorio e possuir o IPv4 informado.'
}

$localIp = @(Get-NetIPAddress -AddressFamily IPv4 -IPAddress '192.168.4.153' -ErrorAction SilentlyContinue)
if ($localIp.Count -ne 1 -or $localIp[0].PrefixLength -ne 24) {
    throw 'O Windows precisa do IPv4 laboratorio 192.168.4.153/24.'
}
$ifIndex = $localIp[0].InterfaceIndex
$adapter = Get-NetAdapter -InterfaceIndex $ifIndex
if (@(Get-NetRoute -InterfaceIndex $ifIndex -ErrorAction SilentlyContinue |
      Where-Object { $_.DestinationPrefix -in '0.0.0.0/0','::/0' }).Count) {
    throw 'A interface de laboratorio tem uma rota padrao. Remova o gateway nessa interface.'
}
$guid = [regex]::Escape(([guid]$adapter.InterfaceGuid).ToString('D'))
. (Join-Path $PSScriptRoot 'identidade_aero.ps1')
$wlan = (netsh wlan show interfaces | Out-String)
$blocks = [regex]::Split($wlan, '(?im)^[ \t]*GUID[ \t]*:[ \t]*')
$selected = @($blocks | Where-Object { $_ -match "^\{?$guid\}?[ \t]*\r?\n" })
if ($selected.Count -ne 1 -or
    $selected[0] -cnotmatch "(?m)^[ \t]*SSID[ \t]*:[ \t]*$escapedSsid[ \t]*\r?$" -or
    $selected[0] -match "(?im)^[ \t]*(?:AP[ \t]+)?BSSID[ \t]*:[ \t]*${AeroBssid}[ \t]*\r?`$") {
    throw 'SSID/BSSID do laboratorio nao confirmados na interface do IPv4 192.168.4.153.'
}
if ($SomenteVerificar) {
    Write-Host 'Pre-verificacao do laboratorio aprovada. O app continua fechado.'
    return
}

$root = Join-Path $PSScriptRoot 'resultados\experimento-004'
$stamp = [datetime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ', [Globalization.CultureInfo]::InvariantCulture)
$folder = (New-Item -ItemType Directory -Path (Join-Path $root "lab-$stamp")).FullName
$serverFolder = Join-Path $folder 'udp'
$python = Join-Path $PSScriptRoot '.aero-venv\Scripts\python.exe'
$script = Join-Path $PSScriptRoot 'simulador_aero.py'
$analysis = Join-Path $PSScriptRoot 'aero_dinamica.py'
$phases = Join-Path $folder 'fases.jsonl'
function Write-Phase([string]$Name) {
    $now = [datetimeoffset]::UtcNow
    @{ phase = $Name; utc = $now.ToString('o'); unix = $now.ToUnixTimeMilliseconds() / 1000 } |
        ConvertTo-Json -Compress | Add-Content -LiteralPath $phases -Encoding UTF8
}
Invoke-AdbUsb shell dumpsys package $package | Select-String 'versionName=|versionCode=|installerPackageName=' |
    ForEach-Object { $_.Line } | Set-Content -LiteralPath (Join-Path $folder 'app.txt') -Encoding UTF8
"SSID: $Ssid; host: 192.168.4.153; Android: $peer; T6 desligado confirmado pelo operador" |
    Set-Content -LiteralPath (Join-Path $folder 'rede.txt') -Encoding UTF8
$processArgs = @{
    FilePath = $python
    ArgumentList = @('-u', ('"{0}"' -f $script), 'serve', ('"{0}"' -f $serverFolder),
                     '--isolated-peer', $peer, '--seconds', '90')
    PassThru = $true
    WindowStyle = 'Hidden'
    RedirectStandardOutput = Join-Path $folder 'servidor-stdout.txt'
    RedirectStandardError = Join-Path $folder 'servidor-stderr.txt'
}
$server = Start-Process @processArgs
try {
    $deadline = [datetime]::UtcNow.AddSeconds(8)
    do {
        if ($server.HasExited) { throw "Simulador encerrou. Consulte $folder." }
        Start-Sleep -Milliseconds 250
        $ports = @(Get-NetUDPEndpoint -OwningProcess $server.Id -LocalAddress '192.168.4.153' -ErrorAction SilentlyContinue |
                   Where-Object { $_.LocalPort -in 8080,8090 })
    } while ($ports.Count -ne 2 -and [datetime]::UtcNow -lt $deadline)
    if ($ports.Count -ne 2) { throw 'As duas portas UDP do simulador nao ficaram prontas.' }
    Write-Phase 'servidor_pronto'
    Start-Sleep -Seconds 5
    Write-Phase 'abrir_menu'
    Invoke-AdbUsb shell am start --user 0 -n "$package/.SplashActivity"
    Write-Host 'Aguarde 10 s na tela inicial do aplicativo.'
    Start-Sleep -Seconds 10
    Write-Phase 'janela_tocar_visualizacao'
    Write-Host 'Agora toque somente na opcao de visualizacao. Aguarde 20 s.'
    Start-Sleep -Seconds 20
    Write-Phase 'janela_seletor'
    Write-Host 'Se o seletor de camera estiver habilitado, toque uma vez. Aguarde 10 s.'
    Start-Sleep -Seconds 10
    Write-Phase 'janela_sair'
    Write-Host 'Agora volte normalmente para a tela inicial. Aguarde 8 s.'
    Start-Sleep -Seconds 8
    Write-Phase 'fim_observacao'
    if (!$server.WaitForExit(45000)) { throw 'Simulador nao encerrou no prazo.' }
    if ($server.ExitCode -ne 0) { throw "Simulador falhou. Consulte $folder." }
    & $python $analysis lab (Join-Path $serverFolder 'servidor.jsonl') (Join-Path $folder 'dinamica.json') --phases $phases
    if ($LASTEXITCODE -ne 0) { throw "Analise falhou. Evidencias preservadas em $folder." }
}
finally {
    if (!$server.HasExited) { Stop-Process -Id $server.Id }
}
Write-Host "Evidencias em $folder"
