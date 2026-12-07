param(
    [string]$OutputPath = (Join-Path $PSScriptRoot 'resultados\rede-diagnostico\estado-atual.json'),
    [switch]$ProbeInternet
)

# Read-only inventory. This script never changes adapter, address, route, DNS, or metric settings.
$ErrorActionPreference = 'Stop'
$adapters = @(Get-NetAdapter | ForEach-Object {
    [pscustomobject]@{ Name = $_.Name; InterfaceDescription = $_.InterfaceDescription
        InterfaceIndex = $_.ifIndex; Status = [string]$_.Status; LinkSpeed = [string]$_.LinkSpeed
        MacAddress = $_.MacAddress }
})
$addresses = @(Get-NetIPAddress -ErrorAction SilentlyContinue | ForEach-Object {
    [pscustomobject]@{ InterfaceIndex = $_.InterfaceIndex; Family = [string]$_.AddressFamily
        Address = $_.IPAddress; PrefixLength = $_.PrefixLength; PrefixOrigin = [string]$_.PrefixOrigin
        State = [string]$_.AddressState }
})
$routes = @(Get-NetRoute -ErrorAction SilentlyContinue | Where-Object {
    $_.DestinationPrefix -in '0.0.0.0/0','::/0','192.168.4.0/24','192.168.4.153/32'
} | ForEach-Object {
    [pscustomobject]@{ InterfaceIndex = $_.InterfaceIndex; Prefix = $_.DestinationPrefix
        NextHop = $_.NextHop; RouteMetric = $_.RouteMetric; Protocol = [string]$_.Protocol }
})
$dns = @(Get-DnsClientServerAddress -ErrorAction SilentlyContinue | ForEach-Object {
    [pscustomobject]@{ InterfaceIndex = $_.InterfaceIndex; Family = [string]$_.AddressFamily
        Servers = @($_.ServerAddresses) }
})
$profiles = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | ForEach-Object {
    [pscustomobject]@{ InterfaceIndex = $_.InterfaceIndex; Name = $_.Name
        NetworkCategory = [string]$_.NetworkCategory; IPv4Connectivity = [string]$_.IPv4Connectivity
        IPv6Connectivity = [string]$_.IPv6Connectivity }
})
$probe = $null
if ($ProbeInternet) {
    $probe = Test-NetConnection -ComputerName 'www.microsoft.com' -Port 443 -InformationLevel Detailed
    $probe = [pscustomobject]@{ ComputerName = $probe.ComputerName; RemoteAddress = [string]$probe.RemoteAddress
        SourceAddress = [string]$probe.SourceAddress; InterfaceAlias = $probe.InterfaceAlias
        TcpTestSucceeded = $probe.TcpTestSucceeded }
}
$report = [pscustomobject]@{ GeneratedUtc = [datetime]::UtcNow.ToString('o')
    ReadOnly = $true; Adapters = $adapters; Addresses = $addresses; Routes = $routes
    Dns = $dns; Profiles = $profiles; InternetProbe = $probe }
$parent = Split-Path -Parent $OutputPath
if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
$report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $OutputPath -Encoding UTF8
Write-Output "Diagnostico somente leitura salvo em: $((Resolve-Path -LiteralPath $OutputPath).Path)"
