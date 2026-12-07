param(
    [ValidateSet('Diagnosticar','Aplicar','Restaurar')][string]$Modo = 'Diagnosticar',
    [string]$Estado
)
$ErrorActionPreference = 'Stop'
$base = Join-Path $PSScriptRoot 'resultados\rede-dupla'
New-Item -ItemType Directory -Force $base | Out-Null
$stamp = [datetime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ')
Start-Transcript -Path (Join-Path $base "$Modo-$stamp.txt") | Out-Null
try {
    if ($Modo -ne 'Diagnosticar') {
        $principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
        if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
            throw 'A alteracao de rotas e DNS exige PowerShell elevado.'
        }
    }
    function Set-AeroAddress([int]$Index, [bool]$Dhcp) {
        $arguments = @('interface','ipv4','set','address',"name=$Index",'store=active')
        if ($Dhcp) { $arguments += 'source=dhcp' }
        else { $arguments += @('source=static','address=192.168.4.100/24','gateway=none') }
        netsh.exe @arguments | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "netsh falhou ao configurar o IPv4 da AX201 ($LASTEXITCODE)." }
    }
    function Restore-Configuration($Snapshot) {
        $adapter = @(Get-NetAdapter | Where-Object { [guid]$_.InterfaceGuid -eq [guid]$Snapshot.wifiGuid })
        if ($adapter.Count -ne 1) { throw 'Interface original nao encontrada.' }
        $index = $adapter[0].ifIndex
        if ($Snapshot.useDhcp) { Set-AeroAddress $index $true }
        foreach ($family in $Snapshot.families) {
            Set-NetIPInterface -InterfaceIndex $index -AddressFamily $family.family -IgnoreDefaultRoutes $family.ignore
        }
        $dns = Get-DnsClientServerAddress -InterfaceIndex $index -AddressFamily IPv4
        if (@($Snapshot.manualDns).Count -gt 0 -and $Snapshot.manualDns[0]) {
            Set-DnsClientServerAddress -InputObject $dns -ServerAddresses @($Snapshot.manualDns)
        } else {
            Set-DnsClientServerAddress -InputObject $dns -ResetServerAddresses
        }
        Get-NetIPInterface -InterfaceIndex $index | Format-Table AddressFamily,IgnoreDefaultRoutes
        Get-DnsClientServerAddress -InterfaceIndex $index | Format-Table AddressFamily,ServerAddresses
    }
    if ($Modo -eq 'Restaurar') {
        if (!$Estado) { throw 'Informe -Estado com o JSON gerado na aplicacao.' }
        Restore-Configuration (Get-Content -LiteralPath $Estado -Raw | ConvertFrom-Json)
        return
    }

    . (Join-Path $PSScriptRoot 'identidade_aero.ps1')
    $wifiCandidates = @(Get-NetAdapter | Where-Object { $_.Status -eq 'Up' -and $_.InterfaceDescription -match 'Intel.*AX201' })
    if ($wifiCandidates.Count -ne 1) { throw 'AX201 ativa nao identificada de forma inequivoca.' }
    $wifi = $wifiCandidates[0]
    $guid = [regex]::Escape(([guid]$wifi.InterfaceGuid).ToString('D'))
    $wlan = netsh wlan show interfaces | Out-String
    $blocks = [regex]::Split($wlan, '(?im)^[ \t]*GUID[ \t]*:[ \t]*')
    $selected = @($blocks | Where-Object { $_ -match "^\{?$guid\}?[ \t]*\r?\n" })
    if ($selected.Count -ne 1 -or
        $selected[0] -cnotmatch "(?m)^[ \t]*SSID[ \t]*:[ \t]*${AeroSsid}[ \t]*\r?`$" -or
        $selected[0] -notmatch "(?im)^[ \t]*(?:AP[ \t]+)?BSSID[ \t]*:[ \t]*${AeroBssid}[ \t]*\r?`$") {
        throw 'SSID e BSSID do T6 nao confirmados na Intel AX201.'
    }
    $ip = @(Get-NetIPAddress -InterfaceIndex $wifi.ifIndex -AddressFamily IPv4 -IPAddress '192.168.4.100' -ErrorAction SilentlyContinue)
    if ($ip.Count -ne 1 -or $ip[0].PrefixLength -ne 24) { throw 'Wi-Fi sem o IPv4 esperado /24.' }
    $usbCandidates = @(Get-CimInstance Win32_NetworkAdapter | Where-Object {
        $_.PNPDeviceID -like 'USB\*' -and $_.Name -match 'Remote NDIS|RNDIS' -and $_.NetConnectionStatus -eq 2
    })
    if ($usbCandidates.Count -ne 1) { throw 'Adaptador USB RNDIS conectado nao identificado de forma inequivoca.' }
    $usb = $usbCandidates[0].InterfaceIndex
    if (@(Get-NetRoute -InterfaceIndex $usb -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).Count -ne 1) {
        throw 'Tethering USB sem rota padrao IPv4 inequivoca.'
    }
    $usbDns = @((Get-DnsClientServerAddress -InterfaceIndex $usb -AddressFamily IPv4).ServerAddresses |
                Where-Object { $_ -and $_ -ne '0.0.0.0' -and $_ -notlike '192.168.4.*' })
    if (!$usbDns.Count) { throw 'DNS IPv4 do tethering indisponivel ou sobreposto a rede do T6.' }
    foreach ($server in $usbDns) {
        if (!(Find-NetRoute -RemoteIPAddress $server | Where-Object InterfaceIndex -eq $usb)) {
            throw 'O Windows nao encaminha o DNS do Android pelo USB.'
        }
    }
    $families = @(Get-NetIPInterface -InterfaceIndex $wifi.ifIndex)
    if (@(Get-NetIPInterface -InterfaceIndex @($wifi.ifIndex,$usb) | Where-Object Forwarding -ne Disabled).Count) {
        throw 'Encaminhamento habilitado em uma interface alvo. Revise antes de prosseguir.'
    }
    if ((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters' -Name IPEnableRouter -ErrorAction SilentlyContinue).IPEnableRouter -eq 1) {
        throw 'Roteamento IPv4 global habilitado. Revise antes de prosseguir.'
    }
    function Report-Paths {
        Get-NetIPInterface -InterfaceIndex @($wifi.ifIndex,$usb) |
            Format-Table InterfaceIndex,AddressFamily,InterfaceMetric,AutomaticMetric,Forwarding,IgnoreDefaultRoutes | Out-Host
        Get-NetRoute -InterfaceIndex @($wifi.ifIndex,$usb) |
            Where-Object DestinationPrefix -in '0.0.0.0/0','::/0','192.168.4.0/24','192.168.4.153/32' |
            Format-Table InterfaceIndex,DestinationPrefix,NextHop,RouteMetric | Out-Host
        Get-DnsClientServerAddress -InterfaceIndex @($wifi.ifIndex,$usb) |
            Format-Table InterfaceIndex,AddressFamily,ServerAddresses | Out-Host
        Find-NetRoute -RemoteIPAddress '192.168.4.153' | Format-List IPAddress,InterfaceIndex,DestinationPrefix,NextHop | Out-Host
        $processes = @(Get-Process | Where-Object ProcessName -match 'codex|chatgpt' | Select-Object -ExpandProperty Id)
        Get-NetTCPConnection -State Established | Where-Object { $_.OwningProcess -in $processes -and $_.RemotePort -eq 443 } |
            Format-Table LocalAddress,RemoteAddress,OwningProcess | Out-Host
        Get-NetFirewallProfile | Format-Table Name,Enabled | Out-Host
        $curlArgs = @('--ipv4','--noproxy','*','--fail','--silent','--show-error','--max-time','12',
                      '--output','NUL','--write-out','%{local_ip} %{http_code}\n','https://www.microsoft.com/')
        $test = curl.exe @curlArgs
        if ($LASTEXITCODE -ne 0) { throw 'Falha no HTTPS de verificacao.' }
        "HTTPS local e status: $test"
        $testIp = ($test -split '\s+')[0]
        if (!(Get-NetIPAddress -InterfaceIndex $usb -AddressFamily IPv4 -IPAddress $testIp -ErrorAction SilentlyContinue)) {
            throw 'O HTTPS nao saiu pelo endereco do USB.'
        }
        $path = @(Find-NetRoute -RemoteIPAddress '192.168.4.153')
        if (@($path | Where-Object { $_.InterfaceIndex -ne $wifi.ifIndex }).Count -or
            !($path | Where-Object IPAddress -eq '192.168.4.100')) { throw 'A rota do T6 nao esta vinculada ao Wi-Fi.' }
    }
    if ($Modo -eq 'Diagnosticar') { Report-Paths; return }

    $allWifiV4 = @(Get-NetIPAddress -InterfaceIndex $wifi.ifIndex -AddressFamily IPv4)
    if ($allWifiV4.Count -ne 1 -or $ip[0].PrefixOrigin -ne 'Dhcp' -or
        (Get-NetIPInterface -InterfaceIndex $wifi.ifIndex -AddressFamily IPv4).Dhcp -ne 'Enabled') {
        throw 'O modo Aplicar requer o IPv4 original obtido por DHCP e sem enderecos adicionais.'
    }
    if (@((Get-DnsClientServerAddress -InterfaceIndex $wifi.ifIndex -AddressFamily IPv6).ServerAddresses | Where-Object { $_ }).Count) {
        throw 'Wi-Fi possui DNS IPv6 preexistente. Revise antes de substituir o DNS.'
    }
    $reg = 'HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\' + ([guid]$wifi.InterfaceGuid).ToString('B')
    $manual = @(((Get-ItemProperty -LiteralPath $reg).NameServer -split '[,\s]+') | Where-Object { $_ })
    $snapshot = [pscustomobject]@{
        wifiGuid = [string]$wifi.InterfaceGuid
        useDhcp = $true
        families = @($families | ForEach-Object {
            @{ family = [string]$_.AddressFamily; ignore = [string]$_.IgnoreDefaultRoutes }
        })
        manualDns = $manual
    }
    $backup = Join-Path $base "estado-$stamp.json"
    $snapshot | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $backup -Encoding UTF8
    "Estado original: $backup"
    try {
        Set-AeroAddress $wifi.ifIndex $false
        foreach ($family in $snapshot.families) {
            Set-NetIPInterface -InterfaceIndex $wifi.ifIndex -AddressFamily $family.family -IgnoreDefaultRoutes Enabled
        }
        $dns = Get-DnsClientServerAddress -InterfaceIndex $wifi.ifIndex -AddressFamily IPv4
        Set-DnsClientServerAddress -InputObject $dns -ServerAddresses $usbDns
        $deadline = [datetime]::UtcNow.AddSeconds(12)
        do {
            $ready = @(Get-NetIPAddress -InterfaceIndex $wifi.ifIndex -IPAddress '192.168.4.100' -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                       Where-Object AddressState -eq Preferred).Count -eq 1 -and
                     (Find-NetRoute -RemoteIPAddress '192.168.4.153' | Where-Object {
                         $_.InterfaceIndex -eq $wifi.ifIndex -and $_.DestinationPrefix -eq '192.168.4.0/24'
                     })
            if (!$ready) { Start-Sleep -Milliseconds 600 }
        } while (!$ready -and [datetime]::UtcNow -lt $deadline)
        if (!$ready) { throw 'O endereco Wi-Fi e a rota local nao ficaram prontos.' }
        $wifiDefault = @(Get-NetRoute -InterfaceIndex $wifi.ifIndex | Where-Object DestinationPrefix -in '0.0.0.0/0','::/0')
        if ($wifiDefault.Count) { throw 'Ainda existe rota padrao na interface Wi-Fi.' }
        Report-Paths
        'Configuracao verificada.'
    }
    catch {
        Write-Warning "Falha na aplicacao: $_. Restaurando $backup."
        Restore-Configuration $snapshot
        throw
    }
}
finally {
    Stop-Transcript | Out-Null
}
