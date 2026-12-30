param([switch]$Apply)
$ErrorActionPreference='Stop'
$repo='JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer'
$state=gh api "repos/$repo" | ConvertFrom-Json
if ($LASTEXITCODE -or !$state.private -or $state.full_name -ne $repo -or $state.default_branch -ne 'main'){throw 'Expected private main repository'}
$endpoint="repos/$repo/branches/main/protection"
$file=Join-Path $PSScriptRoot 'branch-protection.json'
if ($Apply) {
    gh api --method PUT $endpoint --input $file | Out-Null
    if ($LASTEXITCODE){throw 'Protection not applied'}
}
$result=gh api $endpoint | ConvertFrom-Json
if ($LASTEXITCODE -or !$result.enforce_admins.enabled -or !$result.required_status_checks.strict -or $result.allow_force_pushes.enabled -or $result.allow_deletions.enabled){throw 'Protection not verified'}
foreach ($check in (Get-Content -Raw $file | ConvertFrom-Json).required_status_checks.contexts) {
    if ($check -notin $result.required_status_checks.contexts){throw "Missing $check"}
}
Write-Output "Verified $repo main"
