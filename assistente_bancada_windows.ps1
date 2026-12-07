<#
.SYNOPSIS
    Assistente passivo para coleta de evidências da bancada Windows do AERO.
.DESCRIPTION
    Inventaria interfaces e câmeras por consultas somente leitura, salva um manifesto
    local e pode abrir o AERO Studio para uma captura gravada. Não configura rede,
    não abre sockets e não inicia o modo ao vivo.
#>
[CmdletBinding()]
param(
    [ValidateSet('Diagnostico','Coletar','StudioGravado')]
    [string]$Modo = 'Diagnostico',
    [string]$PastaEvidencias = (Join-Path $PSScriptRoot ('resultados\bancada-windows\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))),
    [string]$Captura
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Get-AeroAdapterInventory {
    # Apenas consulta. Não usa netsh com verbos de configuração, nem cmdlets Set/New/Remove.
    if (Get-Command Get-NetAdapter -ErrorAction SilentlyContinue) {
        return @(Get-NetAdapter | Select-Object Name, InterfaceDescription, ifIndex, Status, LinkSpeed, MacAddress)
    }
    return @(Get-CimInstance Win32_NetworkAdapter -ErrorAction SilentlyContinue |
        Where-Object { $_.PhysicalAdapter -or $_.NetEnabled } |
        Select-Object @{n='Name';e={$_.NetConnectionID}}, @{n='InterfaceDescription';e={$_.Name}},
            @{n='ifIndex';e={$_.InterfaceIndex}}, @{n='Status';e={$_.NetConnectionStatus}},
            @{n='LinkSpeed';e={$_.Speed}}, @{n='MacAddress';e={$_.MACAddress}})
}

function Get-AeroCameraInventory {
    $devices = @()
    if (Get-Command Get-PnpDevice -ErrorAction SilentlyContinue) {
        $devices = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
            Where-Object { $_.Class -in @('Camera','Image') -or $_.FriendlyName -match '(?i)camera|webcam|c[aâ]mera|imag(e|ing)' } |
            Select-Object @{n='Name';e={$_.FriendlyName}}, Class, Status, InstanceId)
    }
    if ($devices.Count -eq 0) {
        $devices = @(Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '(?i)camera|webcam|c[aâ]mera|imag(e|ing)' } |
            Select-Object @{n='Name';e={$_.Name}}, PNPClass,
                @{n='Status';e={$_.Status}}, @{n='InstanceId';e={$_.PNPDeviceID}})
    }
    return $devices
}

function Save-AeroReadOnlyDiagnostics([string]$Destination) {
    $scriptPath = Join-Path $PSScriptRoot 'diagnosticar_rede_windows.ps1'
    if (!(Test-Path -LiteralPath $scriptPath -PathType Leaf)) {
        throw "Diagnóstico de rede somente leitura não encontrado: $scriptPath"
    }
    # O script existente não recebe -ProbeInternet: sem sondagem externa.
    & $scriptPath -OutputPath (Join-Path $Destination 'diagnostico-rede.json') | Out-File -FilePath (Join-Path $Destination 'diagnostico-rede.log') -Encoding utf8
}

function Add-OperatorEvidence([string]$Destination) {
    Write-Host ''
    Write-Host 'Selecione arquivos existentes para anexar (logs, capturas de tela, vídeos ou imagens de calibração).'
    Write-Host 'Deixe vazio para pular cada categoria. Os originais não serão alterados.'
    $categories = @(
        @{ Key='screenshots'; Prompt='Caminho de screenshot (Enter para pular)' },
        @{ Key='recordings'; Prompt='Caminho de gravação de vídeo (Enter para pular)' },
        @{ Key='calibration'; Prompt='Caminho de imagem do tabuleiro de calibração (Enter para pular)' },
        @{ Key='logs'; Prompt='Caminho de log ou relatório (Enter para pular)' }
    )
    foreach ($category in $categories) {
        $selected = Read-Host $category.Prompt
        if ([string]::IsNullOrWhiteSpace($selected)) { continue }
        $source = (Resolve-Path -LiteralPath $selected).Path
        if (!(Test-Path -LiteralPath $source -PathType Leaf)) { throw "Evidência não é um arquivo: $source" }
        $folder = Join-Path $Destination $category.Key
        New-Item -ItemType Directory -Force -Path $folder | Out-Null
        $target = Join-Path $folder ([IO.Path]::GetFileName($source))
        if (Test-Path -LiteralPath $target) {
            $stem = [IO.Path]::GetFileNameWithoutExtension($source)
            $extension = [IO.Path]::GetExtension($source)
            $target = Join-Path $folder ("{0}-{1}{2}" -f $stem, [guid]::NewGuid().ToString('N').Substring(0,8), $extension)
        }
        Copy-Item -LiteralPath $source -Destination $target
        Write-Host "Anexado: $target"
    }
}

if ($Modo -eq 'StudioGravado' -and [string]::IsNullOrWhiteSpace($Captura)) {
    throw 'StudioGravado exige -Captura com uma pasta de captura previamente gravada.'
}
if ($Modo -eq 'StudioGravado' -and !(Test-Path -LiteralPath $Captura -PathType Container)) {
    throw "Pasta de captura não encontrada: $Captura"
}

if ((Test-Path -LiteralPath $PastaEvidencias -PathType Container) -and
    @(Get-ChildItem -LiteralPath $PastaEvidencias -Force).Count -gt 0) {
    throw "A pasta de evidências não está vazia; escolha uma pasta nova para preservar os arquivos existentes: $PastaEvidencias"
}
New-Item -ItemType Directory -Force -Path $PastaEvidencias | Out-Null
$destination = (Resolve-Path -LiteralPath $PastaEvidencias).Path
$manifest = [ordered]@{
    Schema = 'aero-bench-evidence-v1'
    CreatedUtc = [datetime]::UtcNow.ToString('o')
    Hostname = $env:COMPUTERNAME
    PowerShell = $PSVersionTable.PSVersion.ToString()
    Mode = $Modo
    PhysicalOperation = $false
    MotorCommandsEnabled = $false
    NetworkConfigurationChanged = $false
    Adapters = @(Get-AeroAdapterInventory)
    Cameras = @(Get-AeroCameraInventory)
    Evidence = [ordered]@{
        VideoSource = 'Não testado por este assistente'
        Recording = 'Não testado por este assistente'
        Calibration = 'Não testado por este assistente'
        OperatorNotes = ''
    }
}
$manifestPath = Join-Path $destination 'manifesto.json'
$manifest | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $manifestPath -Encoding utf8
Write-Host "Manifesto de inventário salvo em: $manifestPath"
Write-Host ("Adaptadores encontrados: {0}; câmeras encontradas: {1}" -f $manifest.Adapters.Count, $manifest.Cameras.Count)

if ($Modo -in @('Diagnostico','Coletar')) {
    Save-AeroReadOnlyDiagnostics $destination
}

if ($Modo -eq 'Coletar') {
    Add-OperatorEvidence $destination
    $manifest.Evidence.OperatorNotes = Read-Host 'Observações da bancada (Enter para nenhuma)'
    $manifest | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $manifestPath -Encoding utf8
}

if ($Modo -eq 'StudioGravado') {
    $studioCmd = Join-Path $PSScriptRoot 'AERO-Studio.cmd'
    if (!(Test-Path -LiteralPath $studioCmd -PathType Leaf)) { throw "Lançador do AERO Studio não encontrado: $studioCmd" }
    # Intencionalmente sem -AoVivo: somente a pasta de mídia já gravada é aberta.
    Start-Process -FilePath $studioCmd -ArgumentList @('-Captura', ('"{0}"' -f (Resolve-Path -LiteralPath $Captura).Path)) -Wait
    $manifest.Evidence.VideoSource = 'Pasta de gravação aberta no AERO Studio; revisão do operador necessária'
    $manifest | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $manifestPath -Encoding utf8
}

Write-Host 'Concluído. O assistente não altera interfaces, endereços, rotas, DNS, métricas ou firewall.'
Write-Host 'O modo ao vivo não é iniciado. Não há teste de motores nem afirmação de telemetria física.'
