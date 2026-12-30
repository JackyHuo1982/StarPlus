<#
.SYNOPSIS
    导出星奕辅导（StarPlus V1.0-Dev Build）脱敏种子数据库。
    默认导出【纯净公开种子】：仅保留公共题库、标准考点、知识图谱与教材目录，清空所有个人错题、做题记录、原图资产、任务发件箱与加密 API Key。
    仅在显式传入 -IncludePrivate 开关时，才会保留当前本机的个人错题本、原图与草稿数据（仅供自用家庭备份，严禁对外公开分发）。
#>
[CmdletBinding()]
param(
    [int]$PgPort = 55436,
    [string]$OutDir = "",
    [switch]$IncludePrivate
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

# 脱敏处理：默认清理全部个人数据与 API 密钥；仅 -IncludePrivate 模式保留本机错题与原图
if ($IncludePrivate) {
    Write-Host "[Seed] 已开启 -IncludePrivate（家庭自用备份模式）：保留错题本与原图，仅清空 API Key 密文。" -ForegroundColor Yellow
    $sqlSanitize = @"
UPDATE model_configs SET api_key_encrypted = '';
SELECT 'questions_total=' || count(*) FROM questions;
SELECT 'exam_points_total=' || count(*) FROM exam_points;
SELECT 'knowledge_nodes_total=' || count(*) FROM knowledge_nodes;
SELECT 'user_mistakes_total=' || count(*) FROM user_mistakes;
SELECT 'model_configs_sanitized=' || count(*) FROM model_configs WHERE api_key_encrypted = '';
"@
} else {
    Write-Host "[Seed] 纯净公开模式：清空个人错题、做题记录、原图记录、发件箱及 API Key 密文..." -ForegroundColor Cyan
    $sqlSanitize = @"
UPDATE model_configs SET api_key_encrypted = '';
UPDATE questions SET import_batch_id = NULL;
DELETE FROM mistake_attempts;
DELETE FROM user_mistakes;
DELETE FROM whole_feedback_tickets;
DELETE FROM step_feedback_logs;
DELETE FROM step_explanations;
DELETE FROM model_calls;
DELETE FROM solve_snapshots;
DELETE FROM solve_runs;
DELETE FROM media_assets;
DELETE FROM deletion_audit_log;
DELETE FROM index_outbox;
DELETE FROM question_import_batches;
DELETE FROM users;
SELECT 'questions_total=' || count(*) FROM questions;
SELECT 'exam_points_total=' || count(*) FROM exam_points;
SELECT 'knowledge_nodes_total=' || count(*) FROM knowledge_nodes;
SELECT 'user_mistakes_total=' || count(*) FROM user_mistakes;
SELECT 'media_assets_total=' || count(*) FROM media_assets;
SELECT 'index_outbox_total=' || count(*) FROM index_outbox;
SELECT 'model_configs_sanitized=' || count(*) FROM model_configs WHERE api_key_encrypted = '';
"@
}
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

# 2. 媒体目录处理（仅 -IncludePrivate 模式才拷贝个人错题原图）
$srcMedia = Join-Path $RootDir "apps\api\data\media"
$dstMedia = Join-Path $OutDir "media"
if (Test-Path $dstMedia) { Remove-Item -Recurse -Force $dstMedia }
New-Item -ItemType Directory -Force -Path $dstMedia | Out-Null
if ($IncludePrivate -and (Test-Path $srcMedia)) {
    Copy-Item -Path (Join-Path $srcMedia "*") -Destination $dstMedia -Recurse -Force -ErrorAction SilentlyContinue
}

$dumpMb = [math]::Round((Get-Item $dumpOut).Length / 1MB, 2)
$mediaCount = (Get-ChildItem $dstMedia -Recurse -File -ErrorAction SilentlyContinue | Measure-Object).Count
$modeLabel = if ($IncludePrivate) { "家庭私有备份" } else { "纯净公开" }
Write-Host "[OK] 种子库导出完成（$modeLabel 模式）: $dumpOut ($dumpMb MB), 附带媒体文件 $mediaCount 个。" -ForegroundColor Green
