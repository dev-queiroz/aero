$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'capturar.ps1'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$errors)
if ($errors) { throw ($errors | Out-String) }
foreach ($name in 'Test-EmptyPktMonFilters','Test-AeroWlan','Invoke-WindowsNative','Wait-AeroBench') {
    $fn = $ast.Find({param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name},$false)
    if (!$fn) { throw "Funcao ausente: $name" }
    . ([scriptblock]::Create($fn.Extent.Text))
}

function Assert-Equal($actual, $expected, $label) {
    if ($actual -ne $expected) { throw "$label. Esperado: $expected. Recebido: $actual" }
    Write-Output "OK $label"
}

Assert-Equal (Test-EmptyPktMonFilters @('Filtros de Pacote:', '    Nenhum')) $true 'Lista vazia pt-BR'
Assert-Equal (Test-EmptyPktMonFilters @('Packet Filters:', '    None')) $true 'Lista vazia en-US'
Assert-Equal (Test-EmptyPktMonFilters @('No packet filters.')) $true 'Formato antigo'
Assert-Equal (Test-EmptyPktMonFilters @('Filtros de Pacote:', '    Nenhum', '    SessaoAlheia')) $false 'Recusa filtros adicionais'
Assert-Equal (Test-EmptyPktMonFilters @('Filters:', '    Nenhum')) $false 'Recusa formato desconhecido'
Assert-Equal (Test-EmptyPktMonFilters @('Erro: nenhum filtro de pacote foi especificado.')) $false 'Recusa mensagem de erro'
Assert-Equal (Test-EmptyPktMonFilters @()) $false 'Recusa resposta ausente'

$guid = [guid]'11111111-2222-3333-4444-555555555555'
$other = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
$AeroSsid = 'WIFI_8K_Exemplo'
$AeroBssid = '02:00:00:00:00:01'
$ssid = '    SSID : WIFI_8K_Exemplo'
$bssid = '    AP BSSID : 02:00:00:00:00:01'
Assert-Equal (Test-AeroWlan @("GUID : $guid", $ssid, $bssid) $guid) $true 'SSID e BSSID na interface do IP'
Assert-Equal (Test-AeroWlan @("GUID : $guid", $ssid, "GUID : $other", $bssid) $guid) $false 'Recusa dados de interfaces diferentes'
Assert-Equal (Test-AeroWlan @("GUID : $other", $ssid, $bssid) $guid) $false 'Recusa interface sem IP esperado'

$pktmon = Join-Path $env:SystemRoot 'System32\PktMon.exe'
$before = [Console]::OutputEncoding.CodePage
$result = Invoke-WindowsNative $pktmon @('start','help')
Assert-Equal $result.ExitCode 0 'PktMon nativo em modo ajuda'
if ((Get-UICulture).Name -eq 'pt-BR' -or ($result.Lines -join ' ') -match 'Iniciar a captura') {
    Assert-Equal (($result.Lines -join ' ') -match ('contadores-s' + [char]0xF3)) $true 'Acento real do PktMon'
}
$result = Invoke-WindowsNative (Join-Path $env:SystemRoot 'System32\cmd.exe') @('/d','/c','exit 17')
Assert-Equal $result.ExitCode 17 'Codigo de falha nativo preservado'
Assert-Equal ([Console]::OutputEncoding.CodePage) $before 'Codificacao do console restaurada'

$logTest = New-TemporaryFile
try {
    Assert-Equal (Wait-AeroBench 30 $logTest.FullName $guid 8) 'interrupcao_solicitada' 'Bancada respeita parada antes de consultar a rede'
    $accented = 'execu' + [char]0xE7 + [char]0xE3 + 'o'
    'inicio' | Set-Content -LiteralPath $logTest.FullName -Encoding UTF8
    $accented | Add-Content -LiteralPath $logTest.FullName -Encoding UTF8
    Assert-Equal (([IO.File]::ReadAllLines($logTest.FullName, [Text.Encoding]::UTF8))[-1]) $accented 'Log UTF-8 preserva acentos'
}
finally {
    Remove-Item -LiteralPath $logTest.FullName
}

# Exercise the live-loop branches using local stubs, without querying or changing a network.
function Get-NetIPAddress { [pscustomobject]@{ InterfaceIndex = 9 } }
function Invoke-WindowsNative { [pscustomobject]@{ ExitCode = 0; Lines = @() } }
Assert-Equal (Wait-AeroBench 30 $logTest.FullName $guid 8) 'identidade_da_rede_alterada' 'Bancada encerra ao mudar de interface'
Assert-Equal (Wait-AeroBench 0 $logTest.FullName $guid 8) 'tempo_limite' 'Bancada encerra ao expirar a janela'
