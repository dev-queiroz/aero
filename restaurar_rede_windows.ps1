param(
    [Parameter(Mandatory = $true)][ValidateNotNullOrEmpty()][string]$Snapshot
)

# Explicit recovery wrapper; no implicit snapshot discovery or automatic execution.
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath $Snapshot -PathType Leaf)) {
    throw "Snapshot de rede não encontrado: $Snapshot"
}
$restoreScript = Join-Path $PSScriptRoot 'rede_aero.ps1'
& $restoreScript -Modo Restaurar -Estado (Resolve-Path -LiteralPath $Snapshot).Path
