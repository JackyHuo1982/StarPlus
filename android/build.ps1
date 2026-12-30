[CmdletBinding()]
param(
 [ValidateSet('Clean','Family')] [string]$Mode='Clean',
 [string]$ToolsRoot="$PSScriptRoot/tools",
 [string]$Vault,
 [switch]$InitializeSigning,
 [switch]$HomeEdition,
 [string]$Python='python',
 [string]$Snapshot="$PSScriptRoot/build/mobile112.spx",
 [string]$ExpectedCertSHA256
)
$ErrorActionPreference='Stop'
function Check-ExitCode {if($LASTEXITCODE -ne 0){throw "Build failed ($LASTEXITCODE)"}}
if($HomeEdition -and $Mode -ne 'Clean'){throw 'Home Edition requires clean mode'}
if(!$Vault){$Vault=Join-Path $env:LOCALAPPDATA $(if($Mode -eq 'Clean'){'StarPlusAndroidCleanPrivate'}else{'StarPlusAndroidPrivate'})}
$Vault=[IO.Path]::GetFullPath($Vault,$pwd.Path)
$key="$Vault/sign.p12"
$password="$Vault/sign.password"
if($InitializeSigning){
 if($Mode -ne 'Clean' -or (Test-Path -LiteralPath $Vault)){throw 'InitializeSigning requires Clean mode and a new, unused vault directory.'}
}elseif(!(Test-Path -LiteralPath $key -PathType Leaf) -or !(Test-Path -LiteralPath $password -PathType Leaf)){
 throw 'Missing original signing material. Restore it before building. No replacement was created.'
}
if($Mode -eq 'Family'){
 if(!$ExpectedCertSHA256){throw 'Family requires -ExpectedCertSHA256 from the installed APK or trusted backup.'}
 $Snapshot=(Resolve-Path -LiteralPath $Snapshot).Path
}
$ToolsRoot=(Resolve-Path -LiteralPath $ToolsRoot).Path
$jdk=@(Get-Item "$ToolsRoot/jdk-17*" -ErrorAction Stop)
if($jdk.Count -ne 1){throw 'Expected one JDK 17'}
$sdk="$ToolsRoot/android-15"
$android=(Resolve-Path -LiteralPath "$ToolsRoot/android-35/android.jar").Path
$manifest="$PSScriptRoot/app/AndroidManifest.xml"
$meta=([xml](Get-Content -Raw $manifest)).manifest
$apk="$PSScriptRoot/release/StarPlus-$Mode-$($meta.versionName)-code$($meta.versionCode).apk"
$work="$PSScriptRoot/build/job-$([Guid]::NewGuid().ToString('N'))"
$oldHome=$env:JAVA_HOME
$oldPath=$env:Path
$oldPass=$env:SP_SIGN
try {
 $env:JAVA_HOME=$jdk[0].FullName
 $env:Path="$env:JAVA_HOME\bin;$sdk;$env:Path"
 if($InitializeSigning){
  New-Item -ItemType Directory -Path $Vault|Out-Null
  $env:SP_SIGN=[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(36))
  [IO.File]::WriteAllText($password,$env:SP_SIGN)
  keytool -genkeypair -keyalg RSA -keysize 3072 -validity 10000 -alias star -keystore $key -storepass:env SP_SIGN -dname 'CN=StarPlus Clean'
  Check-ExitCode
 }
 New-Item -ItemType Directory -Force "$work/classes","$work/dex","$work/assets","$PSScriptRoot/release"|Out-Null
 $env:SP_SIGN=[IO.File]::ReadAllText($password)
 keytool -exportcert -alias star -keystore $key -storepass:env SP_SIGN -file "$work/cert.der"
 Check-ExitCode
 $cert=(Get-FileHash "$work/cert.der" -Algorithm SHA256).Hash
 if($ExpectedCertSHA256 -and ($ExpectedCertSHA256 -replace ':','') -ne $cert){throw 'Unexpected signing certificate.'}
 $env:SP_SIGN=$null
 Copy-Item -LiteralPath "$PSScriptRoot/../LICENSE" -Destination "$work/assets/StarPlus.LICENSE"
 foreach($name in Get-Content "$PSScriptRoot/assets.list"){
  if($name -notmatch '^(fonts/)?[a-zA-Z0-9_.-]+\.(js|css|html|woff2|svg|mp3|LICENSE)$|^(prompts|legacy-points)\.json$'){throw "Unexpected asset $name"}
  $dest=if($name.StartsWith("fonts/")){"$work/teaching/assets/$name"}else{"$work/assets/$name"}
  New-Item -ItemType Directory -Force (Split-Path -Parent $dest)|Out-Null
  Copy-Item -LiteralPath "$PSScriptRoot/app/assets/$name" -Destination $dest
 }
 if($HomeEdition){
  # Windows aapt2 emits backslashes for nested assets. jar preserves APK paths.
  New-Item -ItemType Directory -Force "$work/teaching/assets"|Out-Null
  & $Python -B "$PSScriptRoot/../packaging/catalog.py" "$work/teaching/assets/catalog"
  Check-ExitCode
  $apk="$PSScriptRoot/release/StarPlus-V1.1.0-HomeEdition-Android.apk"
  $manifest="$work/AndroidManifest.xml"
  $edition=Get-Content -Raw "$PSScriptRoot/../release/edition.json" | ConvertFrom-Json
  if($edition.version -ne $meta.versionName -or $edition.android_code -le 12){throw 'Invalid edition release'}
  & $Python -B "$PSScriptRoot/catalog_release.py" "$work/teaching/assets/catalog" "$work/assets/catalog.properties"
  Check-ExitCode
  [void]$meta.SetAttribute('versionCode','http://schemas.android.com/apk/res/android',[string]$edition.android_code)
  [IO.File]::WriteAllText("$work/assets/legacy-points.json",'{}')
  $meta.OwnerDocument.Save($manifest)
  $js="$work/assets/app.js"
  $content=[IO.File]::ReadAllText($js).Replace('1.1.0（8）',"$($edition.version)（$($edition.android_code)）")
  [IO.File]::WriteAllText($js,$content)
 }
 javac -sourcepath "$work/classes" -encoding UTF-8 -source 8 -target 8 -bootclasspath "$sdk/core-lambda-stubs.jar;$android" -d "$work/classes" @(Get-ChildItem "$PSScriptRoot/app/*.java" | ForEach-Object {$_.FullName})
 Check-ExitCode
 jar cf "$work/program.jar" -C "$work/classes" .
 Check-ExitCode
 d8.bat --lib $android --min-api 29 --release --output "$work/dex" "$work/program.jar"
 Check-ExitCode
 aapt2 compile --dir "$PSScriptRoot/app/res" -o "$work/res.zip"
 Check-ExitCode
 aapt2 link -I $android --manifest $manifest -A "$work/assets" -0 mp3 -o "$work/base.apk" "$work/res.zip"
 Check-ExitCode
 if($Mode -eq 'Family'){
  & $Python -X utf8 "$PSScriptRoot/bundle_family.py" $Vault $Snapshot "$work/base.apk"
  Check-ExitCode
 }
 jar uf "$work/base.apk" -C "$work/teaching" assets/fonts
 Check-ExitCode
 if($HomeEdition){
  jar uf "$work/base.apk" -C "$work/teaching" assets/catalog
  Check-ExitCode
 }
 jar uf "$work/base.apk" -C "$work/dex" classes.dex
 Check-ExitCode
 zipalign -f 4 "$work/base.apk" "$work/aligned.apk"
 Check-ExitCode
 $env:SP_SIGN=[IO.File]::ReadAllText($password)
 apksigner.bat sign --ks $key --ks-key-alias star --ks-pass env:SP_SIGN --v4-signing-enabled false --out "$work/signed.apk" "$work/aligned.apk"
 Check-ExitCode
 $env:SP_SIGN=$null
 $report=apksigner.bat verify --verbose --print-certs "$work/signed.apk"
 Check-ExitCode
 if(!($report -match "certificate SHA-256 digest: $cert")){throw 'Signed APK certificate mismatch.'}
 Copy-Item -LiteralPath "$work/signed.apk" -Destination $apk
 Get-Item $apk|Select-Object Name,Length
 Write-Output "Certificate SHA256 $cert"
} finally {
 $env:SP_SIGN=$oldPass
 $env:JAVA_HOME=$oldHome
 $env:Path=$oldPath
 if(Test-Path -LiteralPath $work){
  $folder=(Resolve-Path -LiteralPath $work).Path
  if((Split-Path -Parent $folder) -eq (Join-Path $PSScriptRoot 'build') -and (Split-Path -Leaf $folder) -match '^job-[a-f0-9]{32}$'){
   Remove-Item -LiteralPath $folder -Recurse -Force
  }
 }
}
