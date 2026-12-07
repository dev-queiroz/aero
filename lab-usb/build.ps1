$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$tools = Join-Path $root 'resultados\experimento-004\ferramentas-usb'
$out = Join-Path $root 'resultados\experimento-004\usb-build'
$sdk = Get-ChildItem (Join-Path $tools 'platform.zip-extraido') -Recurse -Filter android.jar | Select-Object -First 1
$aapt = Get-ChildItem (Join-Path $tools 'build.zip-extraido') -Recurse -Filter aapt2.exe | Select-Object -First 1
$build = $aapt.Directory.FullName
$classes = Join-Path $out 'classes'
$dex = Join-Path $out 'dex'
$assets = Join-Path $out 'assets'
New-Item -ItemType Directory -Force $out,$classes,$dex,$assets | Out-Null
function Native([string]$Exe) {
    & $Exe @args
    if ($LASTEXITCODE -ne 0) { throw "$Exe falhou com codigo $LASTEXITCODE." }
}
Push-Location $root
try {
    @'
from pathlib import Path
from simulador_aero import fragments
out = Path("resultados/experimento-004/usb-build/assets")
for i in (1, 2):
    (out / f"camera{i}.jpg").write_bytes(b"".join(p[8:] for p in fragments(1, i)))
'@ | & (Join-Path $root '.aero-venv\Scripts\python.exe') -
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao gerar imagens sinteticas.' }
}
finally { Pop-Location }
$sources = @(Get-ChildItem $PSScriptRoot -Recurse -Filter '*.java' |
             ForEach-Object FullName)
Native javac --release 11 -encoding UTF-8 -classpath $sdk.FullName -d $classes @sources
Native java -cp $classes local.aero.labusb.UdpPacketTest
$compiled = @(Get-ChildItem $classes -Recurse -Filter '*.class' |
              Where-Object Name -ne 'UdpPacketTest.class' | ForEach-Object FullName)
Native (Join-Path $build 'd8.bat') --min-api 26 --lib $sdk.FullName --output $dex @compiled
$base = Join-Path $out 'base.apk'
$manifest = Join-Path $PSScriptRoot 'AndroidManifest.xml'
Native $aapt.FullName link -I $sdk.FullName --manifest $manifest -A $assets -o $base
Native jar uf $base -C $dex 'classes.dex'
$aligned = Join-Path $out 'aligned.apk'
Native (Join-Path $build 'zipalign.exe') -f 4 $base $aligned
$keystore = Join-Path $out 'lab-local.jks'
if (!(Test-Path -LiteralPath $keystore)) {
    Native keytool -genkeypair -keystore $keystore -storepass android -keypass android -alias aero-lab -keyalg RSA -keysize 2048 -validity 3650 -dname 'CN=AERO Local Lab'
}
$apk = Join-Path $out 'AERO-Lab-USB.apk'
Native (Join-Path $build 'apksigner.bat') sign --ks $keystore --ks-pass pass:android --out $apk $aligned
Native (Join-Path $build 'apksigner.bat') verify --print-certs $apk
Get-FileHash -LiteralPath $apk
