<#
.SYNOPSIS
    一键构建 StarPlus V1.0-Dev Build (星奕辅导) Windows 离线安装包（零 Docker / 零 WSL2）。
    产出：dist\StarPlus-V1.0-Dev-Build-Installer-x64.exe
#>
[CmdletBinding()]
param(
    [switch]$SkipSeedExport,
    [switch]$SkipInnoCompile
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RootDir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$PackDir = Join-Path $RootDir "packaging"
$CacheDir = Join-Path $PackDir "cache"
$SeedDir = Join-Path $PackDir "seed"
$StageDir = Join-Path $PackDir "build\stage"
$DistDir = Join-Path $RootDir "dist"

function Write-Step([string]$Msg) {
    Write-Host "[Build] $Msg" -ForegroundColor Cyan
}

# 1. 校验缓存的第三方便携包
$pgZip = Join-Path $CacheDir "postgresql-16-win64-binaries.zip"
$pgvZip = Join-Path $CacheDir "vector.v1.0.0-pg16.zip"
$vcExe = Join-Path $CacheDir "vc_redist.x64.exe"
foreach ($f in @($pgZip, $pgvZip, $vcExe)) {
    if (-not (Test-Path $f)) {
        Write-Error "缺少必要缓存文件：$f"
        exit 1
    }
}

# 2. 导出脱敏种子库（如需）
$seedDump = Join-Path $SeedDir "starplus_seed.dump"
if (-not $SkipSeedExport -and -not (Test-Path $seedDump)) {
    Write-Step "1/6 导出脱敏种子数据库与错题原图..."
    & (Join-Path $PSScriptRoot "export_seed.ps1")
    if ($LASTEXITCODE -ne 0) { exit 1 }
} elseif (-not (Test-Path $seedDump)) {
    Write-Error "未找到种子库文件：$seedDump"
    exit 1
} else {
    Write-Step "1/6 使用已导出的种子数据库：$seedDump"
}

# 3. 清理并重建暂存目录
Write-Step "2/6 初始化暂存目录：$StageDir"
if (Test-Path $StageDir) { Remove-Item -Recurse -Force $StageDir }
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "app\apps\api") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "app\apps\web") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "runtime\pgsql") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "runtime\python") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "seed") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "launcher") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "assets") | Out-Null

# 4. 复制 StarPlus 应用前后端代码
Write-Step "3/6 复制 StarPlus 后端与前端代码..."
robocopy (Join-Path $RootDir "apps\api\app") (Join-Path $StageDir "app\apps\api\app") /E /XD __pycache__ .pytest_cache /XF *.pyc *.pyo /NFL /NDL /NJH /NJS /NC /NS | Out-Null
robocopy (Join-Path $RootDir "apps\api\migrations") (Join-Path $StageDir "app\apps\api\migrations") /E /XD __pycache__ /XF *.pyc /NFL /NDL /NJH /NJS /NC /NS | Out-Null
Copy-Item (Join-Path $RootDir "apps\api\alembic.ini") (Join-Path $StageDir "app\apps\api\alembic.ini") -Force
robocopy (Join-Path $RootDir "apps\web") (Join-Path $StageDir "app\apps\web") /E /NFL /NDL /NJH /NJS /NC /NS | Out-Null

# 复制种子库、错题原图、启动器、图标与安装指南
Copy-Item $seedDump (Join-Path $StageDir "seed\starplus_seed.dump") -Force
$seedMedia = Join-Path $SeedDir "media"
if (Test-Path $seedMedia) {
    robocopy $seedMedia (Join-Path $StageDir "seed\media") /E /NFL /NDL /NJH /NJS /NC /NS | Out-Null
}
Copy-Item (Join-Path $PackDir "launcher\starplus_launcher.py") (Join-Path $StageDir "launcher\starplus_launcher.py") -Force
Copy-Item (Join-Path $PackDir "assets\starplus.ico") (Join-Path $StageDir "assets\starplus.ico") -Force
Copy-Item (Join-Path $PackDir "README_INSTALL.txt") (Join-Path $StageDir "README_INSTALL.txt") -Force

# 5. 组装精简便携版 PostgreSQL 16 + pgvector
Write-Step "4/6 解压并组装精简便携版 PostgreSQL 16 + pgvector..."
$pgExtractTmp = Join-Path $PackDir "build\tmp_pg"
if (Test-Path $pgExtractTmp) { Remove-Item -Recurse -Force $pgExtractTmp }
Expand-Archive -Path $pgZip -DestinationPath $pgExtractTmp -Force

$pgSrcRoot = Join-Path $pgExtractTmp "pgsql"
if (-not (Test-Path $pgSrcRoot)) {
    $pgSrcRoot = (Get-ChildItem $pgExtractTmp -Directory | Select-Object -First 1).FullName
}
# 只保留运行库必需的 bin / lib / share（剔除 pgAdmin 4、doc、StackBuilder、symbols 等大体积组件）
foreach ($sub in @("bin", "lib", "share")) {
    $srcSub = Join-Path $pgSrcRoot $sub
    if (Test-Path $srcSub) {
        robocopy $srcSub (Join-Path $StageDir "runtime\pgsql\$sub") /E /NFL /NDL /NJH /NJS /NC /NS | Out-Null
    }
}
# 解压并合并 pgvector
$pgvExtractTmp = Join-Path $PackDir "build\tmp_pgv"
if (Test-Path $pgvExtractTmp) { Remove-Item -Recurse -Force $pgvExtractTmp }
Expand-Archive -Path $pgvZip -DestinationPath $pgvExtractTmp -Force
$vecDll = Get-ChildItem $pgvExtractTmp -Recurse -Filter "vector.dll" | Select-Object -First 1
if (-not $vecDll) { Write-Error "在 pgvector 压缩包中未找到 vector.dll"; exit 1 }
Copy-Item $vecDll.FullName (Join-Path $StageDir "runtime\pgsql\lib\vector.dll") -Force
$extDst = Join-Path $StageDir "runtime\pgsql\share\extension"
New-Item -ItemType Directory -Force -Path $extDst | Out-Null
Get-ChildItem $pgvExtractTmp -Recurse -Include "vector.control","vector--*.sql" | ForEach-Object {
    Copy-Item $_.FullName (Join-Path $extDst $_.Name) -Force
}
Remove-Item -Recurse -Force $pgExtractTmp, $pgvExtractTmp

# 6. 组装独立便携版 Python 3.13 运行时（拷贝基础解释器 + .venv/Lib/site-packages，完全自包含）
Write-Step "5/6 组装独立便携版 Python 3.13 运行时..."
$pyvenvCfg = Get-Content (Join-Path $RootDir "apps\api\.venv\pyvenv.cfg")
$basePyHome = ($pyvenvCfg | Where-Object { $_ -match '^home\s*=' } | Select-Object -First 1) -replace '^home\s*=\s*', ''
$basePyHome = $basePyHome.Trim()
if (-not (Test-Path (Join-Path $basePyHome "python.exe"))) {
    Write-Error "未找到基础 Python 目录：$basePyHome"
    exit 1
}

$stagePy = Join-Path $StageDir "runtime\python"
# 复制基础 Python（排除 Doc、Tools、tcl、include、site-packages、Scripts 以控制体积）
robocopy $basePyHome $stagePy /E /XD Doc Tools tcl include Scripts site-packages __pycache__ /XF *.pdb /NFL /NDL /NJH /NJS /NC /NS | Out-Null
# 复制虚拟环境中的全部依赖包（仅排除 __pycache__，避免通配符误伤如 haystack/core/pipeline）
$venvSite = Join-Path $RootDir "apps\api\.venv\Lib\site-packages"
$stageSite = Join-Path $stagePy "Lib\site-packages"
New-Item -ItemType Directory -Force -Path $stageSite | Out-Null
robocopy $venvSite $stageSite /E /XD __pycache__ _pytest /XF *.pyc *.pyo starplus_api* /NFL /NDL /NJH /NJS /NC /NS | Out-Null

# 验证便携 Python 在隔离模式下能否正常导入核心依赖与 app.main
$stagePyExe = Join-Path $stagePy "python.exe"
$prevPyPath = $env:PYTHONPATH
$env:PYTHONPATH = (Join-Path $StageDir "app\apps\api")
& $stagePyExe -I -c "import sys; sys.path.insert(0, r'$($StageDir)\app\apps\api'); import fastapi, uvicorn, sqlalchemy, asyncpg, psycopg, pgvector, cv2, sympy, haystack, PIL, cryptography, alembic, app.main; print('PORTABLE_PYTHON_OK', sys.version.split()[0])"
$pyCheckCode = $LASTEXITCODE
$env:PYTHONPATH = $prevPyPath
if ($pyCheckCode -ne 0) {
    Write-Error "便携 Python 依赖导入校验失败！"
    exit 1
}

$stageMb = [math]::Round(((Get-ChildItem $StageDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "[OK] 暂存目录组装完成，未压缩总大小：$stageMb MB" -ForegroundColor Green

# 7. 调用 Inno Setup 6 编译单文件安装包
if ($SkipInnoCompile) {
    Write-Host "[Build] 已跳过 Inno Setup 编译（-SkipInnoCompile）。" -ForegroundColor Yellow
    exit 0
}

Write-Step "6/6 调用 Inno Setup 6 编译单文件安装包..."
$isccCandidates = @(
    "C:\Users\$env:USERNAME\AppData\Local\Programs\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    Write-Error "未找到 Inno Setup 6 (ISCC.exe)，请先运行: winget install JRSoftware.InnoSetup"
    exit 1
}
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
$issFile = Join-Path $PackDir "installer\starplus.iss"
& $iscc $issFile
if ($LASTEXITCODE -ne 0) {
    Write-Error "Inno Setup 编译失败！"
    exit 1
}

$outExe = Join-Path $DistDir "StarPlus-V1.0-Dev-Build-Installer-x64.exe"
$exeMb = [math]::Round((Get-Item $outExe).Length / 1MB, 1)
Write-Host "[DONE] 安装包构建成功：$outExe ($exeMb MB)" -ForegroundColor Green
