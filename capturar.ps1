param(
    [ValidateRange(5, 300)][int]$Segundos = 60,
    [switch]$Bancada,
    [switch]$HelicesRemovidas,
    [switch]$VideoUmaVez,
    [ValidateRange(1024, 65535)][int]$PortaVideoExistente
)

$ErrorActionPreference = 'Stop'
if ($VideoUmaVez -and (!$Bancada -or !$HelicesRemovidas)) {
    throw 'A janela de video exige bancada supervisionada e quatro helices retiradas.'
}
if ($PortaVideoExistente -and !$VideoUmaVez) { throw 'A troca exige janela de video com isolamento.' }
if ($Bancada) {
    if (!$HelicesRemovidas) { throw 'Confirme que as quatro helices foram retiradas com o T6 desligado.' }
    if (!$PSBoundParameters.ContainsKey('Segundos')) { $Segundos = 30 }
    if ($Segundos -gt 30) { throw 'O modo bancada aceita no maximo 30 segundos.' }
}

function Invoke-WindowsNative {
    param([string]$Executable, [string[]]$Arguments)

    # Use the same code page for the native program and PowerShell's pipe reader.
    $previousEncoding = [Console]::OutputEncoding
    try {
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        $ErrorActionPreference = 'Continue'
        $PSNativeCommandUseErrorActionPreference = $false
        $lines = @(& $Executable @Arguments 2>&1 | ForEach-Object { [string]$_ })
        [pscustomobject]@{ ExitCode = $LASTEXITCODE; Lines = $lines }
    }
    finally {
        [Console]::OutputEncoding = $previousEncoding
    }
}

function Test-EmptyPktMonFilters {
    param([string[]]$Lines)

    # PktMon exposes a text listing. Require the full empty-list response.
    $entries = @($Lines | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($entries.Count -eq 2) {
        return (($entries[0] -eq 'Filtros de Pacote:' -and $entries[1] -eq 'Nenhum') -or
                ($entries[0] -eq 'Packet Filters:' -and $entries[1] -eq 'None'))
    }

    return ($entries.Count -eq 1 -and
            $entries[0] -match '^(?:No (?:packet )?filters(?: (?:are )?configured)?|Nenhum filtro(?: de pacote)?)[.]?$')
}

function Test-AeroWlan {
    param([string[]]$Lines, [guid]$InterfaceGuid)

    # GUID, SSID and BSSID are stable labels on the supported Windows locales.
    $interfaces = [regex]::Split(($Lines -join "`n"), '(?im)^[ \t]*GUID[ \t]*:[ \t]*')
    $guid = [regex]::Escape($InterfaceGuid.ToString('D'))
    $selected = @($interfaces | Where-Object { $_ -match "^\{?$guid\}?[ \t]*\n" })
    if ($selected.Count -ne 1) { return $false }

    $ssid = "(?m)^[ \t]*SSID[ \t]*:[ \t]*${AeroSsid}[ \t]*`$"
    $bssid = "(?im)^[ \t]*(?:AP[ \t]+)?BSSID[ \t]*:[ \t]*${AeroBssid}[ \t]*`$"
    return ($selected[0] -cmatch $ssid -and $selected[0] -match $bssid)
}

function Invoke-PktMon {
    $result = Invoke-WindowsNative $pktmon $args
    $result.Lines | Add-Content -LiteralPath $log -Encoding UTF8
    if ($result.ExitCode -ne 0) {
        throw "PktMon falhou em $($args[0]) (codigo $($result.ExitCode)). Consulte $log."
    }
    $result.Lines
}

function Wait-AeroBench {
    param([int]$Duration, [string]$StopFile, [guid]$InterfaceGuid, [int]$InterfaceIndex)

    $timer = [Diagnostics.Stopwatch]::StartNew()
    $nextIdentityCheck = 0
    while ($timer.Elapsed.TotalSeconds -lt $Duration) {
        if (Test-Path -LiteralPath $StopFile) { return 'interrupcao_solicitada' }
        if ($timer.Elapsed.TotalSeconds -ge $nextIdentityCheck) {
            $current = @(Get-NetIPAddress -AddressFamily IPv4 -IPAddress '192.168.4.100' -ErrorAction SilentlyContinue)
            $network = Invoke-WindowsNative $netsh @('wlan', 'show', 'interfaces')
            if ($current.Count -ne 1 -or $current[0].InterfaceIndex -ne $InterfaceIndex -or
                $network.ExitCode -ne 0 -or !(Test-AeroWlan $network.Lines $InterfaceGuid)) {
                return 'identidade_da_rede_alterada'
            }
            $nextIdentityCheck = $timer.Elapsed.TotalSeconds + 2
        }
        Start-Sleep -Milliseconds 200
    }
    return 'tempo_limite'
}

. (Join-Path $PSScriptRoot 'identidade_aero.ps1')
$python = Join-Path $PSScriptRoot '.aero-venv\Scripts\python.exe'
$analyzer = Join-Path $PSScriptRoot 'aero.py'
$pktmon = Join-Path $env:SystemRoot 'System32\PktMon.exe'
$netsh = Join-Path $env:SystemRoot 'System32\netsh.exe'
& $python -c 'import PIL; import scapy'
if ($LASTEXITCODE -ne 0) { throw 'Ambiente Python indisponivel.' }

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Abra o PowerShell como administrador para usar o PktMon.'
}

$addresses = @(Get-NetIPAddress -AddressFamily IPv4 -IPAddress '192.168.4.100' -ErrorAction SilentlyContinue)
if ($addresses.Count -ne 1) { throw 'IPv4 esperado do notebook nao confirmado.' }
$adapter = Get-NetAdapter -InterfaceIndex $addresses[0].InterfaceIndex
$wlan = Invoke-WindowsNative $netsh @('wlan', 'show', 'interfaces')
if ($wlan.ExitCode -ne 0 -or !(Test-AeroWlan $wlan.Lines $adapter.InterfaceGuid)) {
    $wlan.Lines | Out-Host
    throw 'SSID/BSSID nao confirmados na interface do IPv4 esperado. Verifique a rede e a permissao de localizacao do Windows para o netsh.'
}

$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ', [Globalization.CultureInfo]::InvariantCulture)
$folder = New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot "resultados\captura-$stamp")
$log = Join-Path $folder.FullName 'sessao.txt'
$etl = Join-Path $folder.FullName 'rede.etl'
$pcap = Join-Path $folder.FullName 'rede.pcapng'
$wlan.Lines | Set-Content -LiteralPath $log -Encoding UTF8
$addresses | Format-List | Out-String | Add-Content -LiteralPath $log -Encoding UTF8

$status = @(Invoke-PktMon status)
$status | Out-Host
if ($Bancada -and (($status -join ' ').Trim() -notmatch
    '^(?:O Monitor de Pacotes n.o est. em execu..o|The Packet Monitor is not running|Packet Monitor is not running)\.?$')) {
    throw 'O estado inativo do PktMon nao foi confirmado. Consulte sessao.txt.'
}
$filters = @(Invoke-PktMon filter list)
if (!(Test-EmptyPktMonFilters $filters)) {
    $filters | Out-Host
    throw 'Nao foi possivel confirmar que a lista de filtros PktMon esta vazia. Consulte sessao.txt.'
}

$filterAdded = $false
$started = $false
$isolationRules = [Collections.Generic.List[string]]::new()
$fileSize = if ($Bancada) { 512 } else { 256 }
try {
    if ($VideoUmaVez) {
        $firewalls = @(Get-NetFirewallProfile -PolicyStore ActiveStore)
        if ($firewalls.Count -ne 3 -or @($firewalls | Where-Object {
            $_.Enabled -ne 'True' -or $_.AllowLocalFirewallRules -eq 'False'
        }).Count) { throw 'Nao foi possivel confirmar o firewall e a aplicacao das regras locais.' }
        $rule = "AERO-$stamp-UDP"
        New-NetFirewallRule -Name $rule -DisplayName $rule -Enabled True -Direction Outbound -Action Block -Profile Any -RemoteAddress '192.168.4.153' -Protocol UDP -RemotePort @('1-8079','8081-65535') | Out-Null
        $isolationRules.Add($rule)
        $rule = "AERO-$stamp-TCP"
        New-NetFirewallRule -Name $rule -DisplayName $rule -Enabled True -Direction Outbound -Action Block -Profile Any -RemoteAddress '192.168.4.153' -Protocol TCP | Out-Null
        $isolationRules.Add($rule)
        foreach ($name in $isolationRules) {
            $activeRule = Get-NetFirewallRule -PolicyStore ActiveStore -Name $name
            if ($activeRule.Enabled -ne 'True' -or $activeRule.Action -ne 'Block' -or $activeRule.Direction -ne 'Outbound') {
                throw "Regra efetiva nao confirmada: $name."
            }
            $activeRule | Format-List Name,Direction,Action,Enabled | Out-String | Add-Content -LiteralPath $log -Encoding UTF8
            $activeRule | Get-NetFirewallPortFilter | Format-List Protocol,RemotePort | Out-String | Add-Content -LiteralPath $log -Encoding UTF8
        }
        if ($PortaVideoExistente) {
            $rule = "AERO-$stamp-VideoEntrada"
            $videoInbound = @{
                Name = $rule; DisplayName = $rule; Enabled = 'True'; Direction = 'Inbound'; Action = 'Allow'
                Profile = 'Any'; InterfaceAlias = $adapter.Name; Protocol = 'UDP'
                LocalAddress = '192.168.4.100'; LocalPort = $PortaVideoExistente
                RemoteAddress = '192.168.4.153'; RemotePort = 8080
            }
            New-NetFirewallRule @videoInbound | Out-Null
            $isolationRules.Add($rule)
            $activeRule = Get-NetFirewallRule -PolicyStore ActiveStore -Name $rule
            if ($activeRule.Enabled -ne 'True' -or $activeRule.Action -ne 'Allow' -or $activeRule.Direction -ne 'Inbound') {
                throw 'Regra efetiva de entrada do fluxo existente nao confirmada.'
            }
            $activeRule | Get-NetFirewallPortFilter | Format-List Protocol,LocalPort,RemotePort | Out-String |
                Add-Content -LiteralPath $log -Encoding UTF8
        }
    }
    Invoke-PktMon filter add AeroT6 -i 192.168.4.153 192.168.4.100
    $filterAdded = $true
    Invoke-PktMon start --capture --comp nics --pkt-size 0 --file-name $etl --file-size $fileSize
    $started = $true
    "UTC inicio $([DateTime]::UtcNow.ToString('o'))" | Add-Content -LiteralPath $log -Encoding UTF8
    Write-Host "Captura passiva por $Segundos segundos."
    if ($VideoUmaVez) {
        $stopFile = Join-Path $folder.FullName 'parar.flag'
        Write-Host "Interrupcao: crie o arquivo $stopFile em outro terminal."
        $now = Invoke-WindowsNative $netsh @('wlan', 'show', 'interfaces')
        $path = @(Find-NetRoute -RemoteIPAddress '192.168.4.153')
        if ($now.ExitCode -ne 0 -or !(Test-AeroWlan $now.Lines $adapter.InterfaceGuid) -or
            !($path | Where-Object { $_.InterfaceIndex -eq $addresses[0].InterfaceIndex -and $_.IPAddress -eq '192.168.4.100' })) {
            throw 'Rota ou identidade mudou antes da inicializacao.'
        }
        $receiverArgs = @($folder.FullName, '--janela-supervisionada')
        if ($PortaVideoExistente) { $receiverArgs += @('--porta-existente', $PortaVideoExistente) }
        & $python (Join-Path $PSScriptRoot 'aero_inicio_video.py') @receiverArgs
        if ($LASTEXITCODE -ne 0) { throw 'O receptor de janela unica falhou.' }
    } elseif ($Bancada) {
        $stopFile = Join-Path $folder.FullName 'parar.flag'
        Write-Host "Interrupcao: crie o arquivo $stopFile em outro terminal."
        $reason = Wait-AeroBench $Segundos $stopFile $adapter.InterfaceGuid $addresses[0].InterfaceIndex
        "Bancada fim: $reason" | Add-Content -LiteralPath $log -Encoding UTF8
    } else {
        Start-Sleep -Seconds $Segundos
    }
}
finally {
    try {
        if ($started) { Invoke-PktMon stop }
    }
    finally {
        try {
            if ($filterAdded) { Invoke-PktMon filter remove }
        }
        finally {
            foreach ($name in $isolationRules) { Remove-NetFirewallRule -Name $name -ErrorAction Continue }
            "UTC fim $([DateTime]::UtcNow.ToString('o'))" | Add-Content -LiteralPath $log -Encoding UTF8
        }
    }
}

Invoke-PktMon etl2pcap $etl --out $pcap
Get-FileHash -LiteralPath $etl,$pcap | Format-List | Out-String | Add-Content -LiteralPath $log -Encoding UTF8
if ($Bancada) {
    & $python (Join-Path $PSScriptRoot 'aero_bancada.py') $pcap (Join-Path $folder.FullName 'bancada')
} else {
    & $python $analyzer --pcap $pcap --output (Join-Path $folder.FullName 'analise')
}
if ($LASTEXITCODE -ne 0) { throw "Analise falhou. Captura preservada em $pcap." }
Write-Host "Evidencias em $($folder.FullName)"
