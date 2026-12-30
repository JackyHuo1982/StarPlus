$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
$env:JAVA_HOME=(Get-Item tools/jdk-17*).FullName
$env:Path="$env:JAVA_HOME\bin;$pwd\tools\android-15;$env:Path"
$android=(Resolve-Path tools/android-35/android.jar).Path
$vault="$env:LOCALAPPDATA\StarPlusAndroidPrivate"
New-Item -ItemType Directory -Force build/classes,build/dex,release,$vault|Out-Null
function Check-ExitCode {if ($LASTEXITCODE -ne 0){throw "build failed $LASTEXITCODE"}}
$key="$vault\sign.p12"
if(!(Test-Path $key)){
 $env:SP_SIGN=[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(36))
 [IO.File]::WriteAllText("$vault\sign.password",$env:SP_SIGN)
 keytool -genkeypair -keyalg RSA -keysize 3072 -validity 10000 -alias star -keystore $key -storepass:env SP_SIGN -dname 'CN=StarPlus Family'
 Check-ExitCode
}
$env:SP_SIGN=[IO.File]::ReadAllText("$vault\sign.password")
javac -encoding UTF-8 -source 8 -target 8 -bootclasspath "$pwd\tools\android-15\core-lambda-stubs.jar;$android" -d build/classes @(Get-ChildItem app/*.java | ForEach-Object {$_.FullName})
Check-ExitCode
jar cf build/program.jar -C build/classes .
Check-ExitCode
d8.bat --lib $android --min-api 29 --release --output build/dex build/program.jar
Check-ExitCode
aapt2 compile --dir app/res -o build/res.zip
Check-ExitCode
aapt2 link -I $android --manifest app/AndroidManifest.xml -A app/assets -0 mp3 -o build/base.apk build/res.zip
Check-ExitCode
try {
& 'C:/Program Files/StarPlus/runtime/python/python.exe' -X utf8 bundle_family.py
Check-ExitCode
jar uf build/base.apk -C build/dex classes.dex
Check-ExitCode
zipalign -f 4 build/base.apk build/aligned.apk
Check-ExitCode
$apk='release/StarPlus-Family-1.1.4.apk'
apksigner.bat sign --ks $key --ks-pass env:SP_SIGN --v4-signing-enabled false --out $apk build/aligned.apk
Check-ExitCode
apksigner.bat verify --verbose $apk
Check-ExitCode
Get-Item $apk|Select Name,Length



} finally {
 Remove-Item -LiteralPath 'build/base.apk','build/aligned.apk' -ErrorAction SilentlyContinue
 Remove-Item Env:SP_SIGN -ErrorAction SilentlyContinue
}

