param([switch]$T6Desligado, [switch]$SomenteVerificar, [string]$Restaurar)

$ErrorActionPreference = 'Stop'
$adb = (Get-Command adb.exe -ErrorAction Stop).Source
$app = 'com.tzh.wifi.wificam.activity'
$helper = 'local.aero.labusb'
function Usb {
    $result = @(& $adb -d @args)
    if ($LASTEXITCODE -ne 0) { throw "ADB USB falhou em $($args[0]) ($LASTEXITCODE)." }
    $result
}
function Read-OptionalHelperFile([string]$Name) {
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    $lines = @(& $adb -d exec-out run-as $helper cat "files/$Name" 2>$null)
    if ($LASTEXITCODE -eq 0) { $lines }
}
function Restore-Radios($State) {
    if ((Usb get-serialno) -ne $State.serial) { throw 'O celular conectado diverge do estado salvo.' }
    Usb shell am force-stop $app | Out-Null
    Usb shell am force-stop $helper | Out-Null
    $airplane = if ($State.airplane -eq '1') { 'enable' } else { 'disable' }
    $wifi = if ($State.wifi -eq '1' -or $State.wifi -eq '2') { 'enabled' } else { 'disabled' }
    $bluetooth = if ($State.bluetooth -eq '1') { 'enable' } else { 'disable' }
    Usb shell cmd connectivity airplane-mode $airplane | Out-Null
    # MIUI may apply the radio transition after airplane-mode returns.
    Start-Sleep -Seconds 2
    Usb shell cmd wifi set-wifi-enabled $wifi | Out-Null
    $currentBt = Usb shell settings get global bluetooth_on
    if ($currentBt -ne $State.bluetooth) { Usb shell cmd bluetooth_manager $bluetooth | Out-Null }
    $deadline = [datetime]::UtcNow.AddSeconds(25)
    $retryAt = [datetime]::UtcNow.AddSeconds(8)
    do {
        $wifiStatus = (Usb shell cmd wifi status | Select-Object -First 1)
        $expectedWifi = if ($wifi -eq 'enabled') { 'Wifi is enabled' } else { 'Wifi is disabled' }
        if ((Usb shell settings get global airplane_mode_on) -eq $State.airplane -and
            $wifiStatus -eq $expectedWifi -and
            (Usb shell settings get global bluetooth_on) -eq $State.bluetooth) {
            Write-Host 'Estados de modo aviao, Wi-Fi e Bluetooth restaurados.'
            return
        }
        if ($wifiStatus -ne $expectedWifi -and [datetime]::UtcNow -ge $retryAt) {
            Usb shell cmd wifi set-wifi-enabled $wifi | Out-Null
            $retryAt = [datetime]::UtcNow.AddSeconds(8)
        }
        Start-Sleep -Milliseconds 600
    } while ([datetime]::UtcNow -lt $deadline)
    throw 'O Android nao confirmou todos os estados originais. Use -Restaurar com o arquivo da sessao.'
}
if ($Restaurar) {
    $saved = Get-Content -LiteralPath $Restaurar -Raw | ConvertFrom-Json
    Restore-Radios $saved
    if ($saved.helperInstalled -and (Usb shell cmd package list packages --user 0 $helper)) {
        Usb uninstall $helper | Out-Host
    }
    return
}
if (!$SomenteVerificar -and !$T6Desligado) { throw 'Mantenha o T6 desligado e confirme com -T6Desligado.' }
if ((Usb get-state) -ne 'device') { throw 'ADB USB indisponivel.' }
if ((Usb shell cmd package list packages --user 0 -i $app) -notmatch 'installer=com\.android\.vending$') {
    throw 'WiFi_CAM oficial nao encontrado no perfil principal.'
}
$vpn = @(Usb shell dumpsys vpn_management | Where-Object { $_ -match '^\s*0:\s+' })
if ($vpn.Count -ne 1 -or $vpn[0] -notmatch '^\s*0:\s+\[Legacy VPN\]\s*$' -or
    (Usb shell settings get secure always_on_vpn_app) -notin 'null','') {
    throw 'Nao foi possivel confirmar que o perfil Android esta sem outra VPN ou VPN permanente.'
}
$state = @{
    serial = Usb get-serialno
    airplane = Usb shell settings get global airplane_mode_on
    wifi = Usb shell settings get global wifi_on
    bluetooth = Usb shell settings get global bluetooth_on
    helperInstalled = $false
}
if ($state.airplane -notin '0','1' -or $state.wifi -notin '0','1','2','3' -or $state.bluetooth -notin '0','1') {
    throw 'Nao foi possivel ler os estados originais dos radios.'
}
$apk = Join-Path $PSScriptRoot 'resultados\experimento-004\usb-build\AERO-Lab-USB.apk'
if (!(Test-Path -LiteralPath $apk)) { throw 'APK auxiliar compilado nao encontrado.' }
if ($SomenteVerificar) { Write-Host 'ADB USB, app Google Play, ausencia de VPN existente e APK auxiliar verificados.'; return }

$stamp = [datetime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ')
$folder = (New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot "resultados\experimento-004\usb-$stamp")).FullName
$stateFile = Join-Path $folder 'estado-android.json'
$state | ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding UTF8
function Phase($Name) {
    $now = [datetimeoffset]::FromUnixTimeMilliseconds([long](Usb shell date +%s%3N))
    @{ phase=$Name; utc=$now.ToString('o'); unix=$now.ToUnixTimeMilliseconds()/1000 } |
        ConvertTo-Json -Compress | Add-Content -LiteralPath (Join-Path $folder 'fases.jsonl') -Encoding UTF8
}
$previousHelper = @(Usb shell cmd package list packages --user 0 $helper)
if ($previousHelper.Count) { throw 'Ja existe um auxiliar AERO instalado. Remova-o antes para preservar a instalacao anterior.' }
$installed = $false
$radiosChanged = $false
$logPath = Join-Path $folder 'servidor.jsonl'
try {
    Usb install -t $apk | Out-Host
    if (!(Usb shell cmd package list packages --user 0 $helper)) { throw 'Instalacao do auxiliar nao confirmada.' }
    $installed = $true
    $state.helperInstalled = $true
    $state | ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding UTF8
    $radiosChanged = $true
    Usb shell am force-stop $app | Out-Null
    Usb shell cmd connectivity airplane-mode enable | Out-Null
    Usb shell cmd wifi set-wifi-enabled disabled | Out-Null
    if ((Usb shell settings get global bluetooth_on) -eq '1') {
        Usb shell cmd bluetooth_manager disable | Out-Null
    }
    $deadline = [datetime]::UtcNow.AddSeconds(15)
    do {
        $isolated = (Usb shell settings get global airplane_mode_on) -eq '1' -and
                    (Usb shell cmd wifi status | Select-Object -First 1) -eq 'Wifi is disabled' -and
                    (Usb shell settings get global bluetooth_on) -eq '0'
        if (!$isolated) { Start-Sleep -Milliseconds 750 }
    } while (!$isolated -and [datetime]::UtcNow -lt $deadline)
    if (!$isolated) { throw 'Modo aviao, Wi-Fi e Bluetooth desligados nao confirmados.' }
    Phase 'radios_isolados'
    Usb shell am start -n "$helper/.ConsentActivity" | Out-Host
    Write-Host 'No telefone, autorize a VPN local AERO. Aguardando por ate 75 segundos.'
    $deadline = [datetime]::UtcNow.AddSeconds(75)
    do {
        $ready = @(Read-OptionalHelperFile 'pronto') -contains 'ready'
        if (!$ready) { Start-Sleep -Milliseconds 900 }
    } while (!$ready -and [datetime]::UtcNow -lt $deadline)
    if (!$ready) { throw 'VPN local nao ficou pronta. A captura do WiFi_CAM nao foi iniciada.' }
    Phase 'menu'
    Usb shell am start --user 0 -n "$app/.SplashActivity" | Out-Host
    Write-Host 'Aguarde 10 s na tela inicial.'
    Start-Sleep -Seconds 10
    Phase 'janela_visualizacao'
    Write-Host 'Toque apenas em visualizacao. Aguarde 20 s.'
    Start-Sleep -Seconds 20
    Phase 'janela_seletor'
    Write-Host 'Se habilitado, toque uma vez no seletor de camera. Aguarde 10 s.'
    Start-Sleep -Seconds 10
    Phase 'janela_sair'
    Write-Host 'Volte normalmente para a tela inicial. Aguarde 8 s.'
    Start-Sleep -Seconds 8
    Phase 'fim'
    Usb exec-out run-as $helper cat files/servidor.jsonl |
        Set-Content -LiteralPath $logPath -Encoding UTF8
}
finally {
    try {
        if ($installed -and !(Test-Path -LiteralPath $logPath)) {
            $partial = @(Read-OptionalHelperFile 'servidor.jsonl')
            if ($partial.Count) { $partial | Set-Content -LiteralPath $logPath -Encoding UTF8 }
        }
    }
    finally {
        try { if ($radiosChanged) { Restore-Radios $state } }
        finally { if ($installed) { Usb uninstall $helper | Out-Host } }
    }
}
& (Join-Path $PSScriptRoot '.aero-venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'aero_dinamica.py') lab $logPath (Join-Path $folder 'dinamica.json') --phases (Join-Path $folder 'fases.jsonl')
if ($LASTEXITCODE -ne 0) { throw "Analise falhou. Evidencias em $folder." }
Write-Host "Evidencias em $folder"
