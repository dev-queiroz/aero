param(
    [switch]$AoVivo,
    [switch]$SemHelices,
    [string]$Captura,
    [string]$VerificarSessao
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.aero-venv\Scripts\python.exe'
$studio = Join-Path $PSScriptRoot 'aero_studio.py'

function Assert-AeroLive {
    . (Join-Path $PSScriptRoot 'identidade_aero.ps1')
    $wifi = @(Get-NetAdapter | Where-Object { $_.Status -eq 'Up' -and $_.InterfaceDescription -match 'Intel.*AX201' })
    if ($wifi.Count -ne 1) { throw 'AX201 ativa nao confirmada.' }
    $guid = [regex]::Escape(([guid]$wifi[0].InterfaceGuid).ToString('D'))
    $interfaces = [regex]::Split((netsh wlan show interfaces | Out-String), '(?im)^[ \t]*GUID[ \t]*:[ \t]*')
    $target = @($interfaces | Where-Object { $_ -match "^\{?$guid\}?[ \t]*\r?\n" })
    if ($target.Count -ne 1 -or
        $target[0] -cnotmatch "(?m)^[ \t]*SSID[ \t]*:[ \t]*${AeroSsid}[ \t]*\r?`$" -or
        $target[0] -notmatch "(?im)^[ \t]*(?:AP[ \t]+)?BSSID[ \t]*:[ \t]*${AeroBssid}[ \t]*\r?`$") {
        throw 'SSID e BSSID do T6 nao confirmados na AX201.'
    }
    $path = @(Find-NetRoute -RemoteIPAddress '192.168.4.153')
    if (!($path | Where-Object { $_.InterfaceIndex -eq $wifi[0].ifIndex -and $_.IPAddress -eq '192.168.4.100' }) -or
        !($path | Where-Object { $_.InterfaceIndex -eq $wifi[0].ifIndex -and $_.DestinationPrefix -eq '192.168.4.0/24' })) {
        throw 'Rota direta do T6 pela AX201 nao confirmada.'
    }
    $firewalls = @(Get-NetFirewallProfile -PolicyStore ActiveStore)
    if ($firewalls.Count -ne 3 -or @($firewalls | Where-Object {
        $_.Enabled -ne 'True' -or $_.AllowLocalFirewallRules -eq 'False'
    }).Count) { throw 'Firewall ou regras locais nao confirmados.' }
}

function Assert-AeroRules([string]$Session) {
    $state = Get-Content -LiteralPath $Session -Raw | ConvertFrom-Json
    foreach ($entry in @(@{Name=$state.udp; Protocol='UDP'}, @{Name=$state.tcp; Protocol='TCP'})) {
        $rule = Get-NetFirewallRule -PolicyStore ActiveStore -Name $entry.Name
        $address = $rule | Get-NetFirewallAddressFilter
        $ports = $rule | Get-NetFirewallPortFilter
        if ($rule.Enabled -ne 'True' -or $rule.Action -ne 'Block' -or $rule.Direction -ne 'Outbound' -or
            $address.RemoteAddress -notcontains '192.168.4.153' -or $ports.Protocol -ne $entry.Protocol) {
            throw "Regra de isolamento nao efetiva: $($entry.Name)."
        }
        if ($entry.Protocol -eq 'UDP' -and
            ($ports.RemotePort -notcontains '1-8079' -or $ports.RemotePort -notcontains '8081-65535')) {
            throw 'Escopo UDP de isolamento nao confirmado.'
        }
    }
}

if ($VerificarSessao) {
    Assert-AeroLive
    Assert-AeroRules $VerificarSessao
    return
}
if (!$AoVivo) {
    $arguments = @($studio)
    if ($Captura) { $arguments += @('--captura',$Captura) }
    & $python @arguments
    exit $LASTEXITCODE
}
if (!$SemHelices -or $Captura) { throw 'Ao vivo exige bancada supervisionada, sem helices.' }
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $argsElevated = @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"{0}"' -f $PSCommandPath),'-AoVivo','-SemHelices')
    $windowsPowerShell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $process = Start-Process $windowsPowerShell -ArgumentList $argsElevated -Verb RunAs -WindowStyle Normal -Wait -PassThru
    exit $process.ExitCode
}
Assert-AeroLive
$folder = New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot 'resultados\studio')
$id = [guid]::NewGuid().ToString('N')
$session = Join-Path $folder.FullName "sessao-$id.json"
$udp = "AERO-Studio-$id-UDP"
$tcp = "AERO-Studio-$id-TCP"
$created = [Collections.Generic.List[string]]::new()
try {
    New-NetFirewallRule -Name $udp -DisplayName $udp -Direction Outbound -Action Block -Profile Any -RemoteAddress '192.168.4.153' -Protocol UDP -RemotePort @('1-8079','8081-65535') | Out-Null
    $created.Add($udp)
    New-NetFirewallRule -Name $tcp -DisplayName $tcp -Direction Outbound -Action Block -Profile Any -RemoteAddress '192.168.4.153' -Protocol TCP | Out-Null
    $created.Add($tcp)
    @{udp=$udp;tcp=$tcp} | ConvertTo-Json | Set-Content -LiteralPath $session -Encoding UTF8
    Assert-AeroRules $session
    & $python $studio --sessao $session
    if ($LASTEXITCODE -ne 0) { throw "Studio terminou com codigo $LASTEXITCODE." }
}
finally {
    foreach ($rule in $created) { Remove-NetFirewallRule -Name $rule -ErrorAction Continue }
}
