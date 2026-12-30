# Run only on an ephemeral GitHub-hosted Windows runner.
param([Parameter(Mandatory)][string]$Installer,[Parameter(Mandatory)][string]$Update,
      [Parameter(Mandatory)][string]$Previous)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:STARPLUS_TEST_RUNNER -ne 'github-hosted') {
    throw 'Requires a disposable GitHub-hosted runner.'
}
$app = Join-Path $env:LOCALAPPDATA 'Programs\StarPlus'
$profilePath = Join-Path $env:LOCALAPPDATA 'StarPlus'
$env:STARPLUS_DATA_ROOT = $profilePath
$env:PYTHONDONTWRITEBYTECODE = '1'
$python = Join-Path $app 'runtime\python\python.exe'
$edition = Get-Content -Raw "$PSScriptRoot/../release/edition.json" | ConvertFrom-Json
if ((Get-FileHash -LiteralPath $Previous).Hash -ne $edition.previous_installer) {throw 'Unreviewed base'}
if ((Test-Path -LiteralPath $app) -or (Test-Path -LiteralPath $profilePath)) {throw 'Not a clean runner'}
function Invoke-Installer([string]$Binary, [string]$Action='UPDATE') {
    $params = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /ACTION=$Action"
    $result = Start-Process -FilePath $Binary -WindowStyle Hidden -ArgumentList $params -Wait -PassThru
    if ($result.ExitCode) {
        if (Test-Path "$profilePath/home-update.log") {Get-Content "$profilePath/home-update.log"}
        throw "Setup failed with exit $($result.ExitCode)"
    }
}
function Assert-TestProfile([string]$Mode) {
    & $python -B -X utf8 "$PSScriptRoot/home_upgrade.py" $Mode
    if ($LASTEXITCODE) {throw "Profile check failed for $Mode"}
}
Invoke-Installer $Installer
& $python -B -X utf8 "$PSScriptRoot/installed_home.py"
if ($LASTEXITCODE) {throw 'Fresh start failed'}
Invoke-Installer "$app\unins000.exe"
for ($i=0;$i -lt 20 -and (Test-Path -LiteralPath $app);$i++) {Start-Sleep -Seconds 1}
if ((Test-Path -LiteralPath $app) -or (Test-Path -LiteralPath $profilePath)) {throw 'Unexpected residue'}
Invoke-Installer $Previous
New-Item -Path $profilePath -ItemType Directory | Out-Null
New-Item -Path "$profilePath/.starplus-ci-disposable" -ItemType File | Out-Null
$account = whoami
icacls $profilePath /grant "$($account):(OI)(CI)F"
if ($LASTEXITCODE) {throw 'Failed to assign transient test account'}
Assert-TestProfile 'prepare'
Invoke-Installer $Update
Assert-TestProfile 'upgrade'
Invoke-Installer $Update 'ROLLBACK'
Assert-TestProfile 'rollback'
Invoke-Installer $Update
Assert-TestProfile 'upgrade'
