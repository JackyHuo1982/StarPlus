<#
.SYNOPSIS
    导出 StarPlus 1.0 脱敏种子数据库（含当前公共题库、考点星云、知识星河、8 道错题与 100 道草稿）及错题原图。
    会在导出副本中清空 model_configs.api_key_encrypted，避免将本机 DPAPI 密文带到新电脑引发解密报错。
#>
[CmdletBinding()]
param(
    [int]$PgPort = 55436,
    [string]$OutDir = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RootDir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $OutDir) {
    $OutDir = Join-Path $RootDir "packaging\seed"
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

# 1. 确保当前开发库容器在运行
$composeFile = Join-Path $RootDir "compose.windows.yaml"
$env:POSTGRES_PORT = "$PgPort"
$env:REDIS_PORT = "56386"

$cid = (docker ps --filter "publish=$PgPort" -q 2>$null | Select-Object -First 1)
if (-not $cid) {
    Write-Host "[Seed] 检测到开发库容器未运行，尝试拉起 PG16 容器 (端口 $PgPort)..." -ForegroundColor Cyan
    docker compose -f $composeFile up -d postgres --wait
    if ($LASTEXITCODE -ne 0) {
        Write-Error "无法启动开发库容器，请确认 Docker Desktop 正在运行。"
        exit 1
    }
    $cid = (docker ps --filter "publish=$PgPort" -q | Select-Object -First 1)
}
if (-not $cid) {
    Write-Error "未找到监听端口 $PgPort 的 PostgreSQL 容器。"
    exit 1
}

Write-Host "[Seed] 正在容器 $cid 中制作脱敏种子副本（不修改原开发库）..." -ForegroundColor Cyan

# 在容器内创建临时库 starplus_seed_tmp，复制 starplus 库数据，清空本机 DPAPI 密文后用 pg_dump 导出自定义压缩格式
$dumpInContainer = "/tmp/starplus_seed.dump"
$sqlSetup = @"
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'starplus_seed_tmp' AND pid <> pg_backend_pid();
DROP DATABASE IF EXISTS starplus_seed_tmp;
"@
$sqlSetup | docker exec -i $cid psql -U starplus -d postgres -v ON_ERROR_STOP=1 | Out-Null
if ($LASTEXITCODE -ne 0) { exit 1 }

# 创建临时库并通过 pg_dump | pg_restore 克隆（不锁定生产连接）
docker exec $cid sh -c "createdb -U starplus starplus_seed_tmp && pg_dump -U starplus -d starplus -Fc | pg_restore -U starplus -d starplus_seed_tmp --no-owner --no-privileges"
if ($LASTEXITCODE -ne 0) {
    Write-Error "克隆开发库到临时库失败。"
    exit 1
}

# 脱敏：清空本机 DPAPI 加密的模型 API Key（保留模型名、base_url 与角色配置，换机后家长只需在后台填 Key）
$sqlSanitize = @"
UPDATE model_configs SET api_key_encrypted = '';
SELECT 'questions_total=' || count(*) FROM questions;
SELECT 'exam_points_total=' || count(*) FROM exam_points;
SELECT 'knowledge_nodes_total=' || count(*) FROM knowledge_nodes;
SELECT 'user_mistakes_total=' || count(*) FROM user_mistakes;
SELECT 'model_configs_sanitized=' || count(*) FROM model_configs WHERE api_key_encrypted = '';
"@
$sqlSanitize | docker exec -i $cid psql -U starplus -d starplus_seed_tmp -t -v ON_ERROR_STOP=1
if ($LASTEXITCODE -ne 0) { exit 1 }

# 导出自定义压缩格式 dump（--no-owner --no-privileges 方便目标机任意本地角色恢复）
docker exec $cid pg_dump -U starplus -d starplus_seed_tmp -Fc --no-owner --no-privileges -f $dumpInContainer
if ($LASTEXITCODE -ne 0) {
    Write-Error "pg_dump 导出种子库失败。"
    exit 1
}

$dumpOut = Join-Path $OutDir "starplus_seed.dump"
docker cp "${cid}:${dumpInContainer}" $dumpOut
if ($LASTEXITCODE -ne 0) { exit 1 }

# 清理容器内临时库与临时文件
docker exec $cid sh -c "rm -f $dumpInContainer && dropdb -U starplus --if-exists starplus_seed_tmp" | Out-Null

# 2. 同步错题原图与媒体文件
$srcMedia = Join-Path $RootDir "apps\api\data\media"
$dstMedia = Join-Path $OutDir "media"
if (Test-Path $dstMedia) { Remove-Item -Recurse -Force $dstMedia }
New-Item -ItemType Directory -Force -Path $dstMedia | Out-Null
if (Test-Path $srcMedia) {
    Copy-Item -Path (Join-Path $srcMedia "*") -Destination $dstMedia -Recurse -Force -ErrorAction SilentlyContinue
}

$dumpMb = [math]::Round((Get-Item $dumpOut).Length / 1MB, 2)
$mediaCount = (Get-ChildItem $dstMedia -Recurse -File -ErrorAction SilentlyContinue | Measure-Object).Count
Write-Host "[OK] 种子库导出完成: $dumpOut ($dumpMb MB), 附带媒体文件 $mediaCount 个。" -ForegroundColor Green
