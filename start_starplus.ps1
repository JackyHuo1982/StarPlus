<#
.SYNOPSIS
    StarPlus 1.0 完整项目一键启动脚本（Docker Desktop + PG16/pgvector + Redis 7 + FastAPI Web/Admin）。
.EXAMPLE
    .\start_starplus.ps1
    .\start_starplus.ps1 -Restart -OpenBrowser
    .\start_starplus.ps1 -MockMode
#>
[CmdletBinding()]
param(
    [int]$Port = 18765,
    [int]$PgPort = 55436,
    [int]$RedisPort = 56386,
    [switch]$MockMode,
    [switch]$Restart,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ApiDir = Join-Path $RootDir "apps\api"
$VenvPython = Join-Path $ApiDir ".venv\Scripts\python.exe"
$PidFile = Join-Path $ApiDir "starplus_api.pid"
$StdoutLog = Join-Path $ApiDir "starplus_api.log"
$StderrLog = Join-Path $ApiDir "starplus_api.err.log"
$ComposeFile = Join-Path $RootDir "compose.windows.yaml"
$EnvFile = Join-Path $RootDir ".env"

function Write-Step([string]$Msg) {
    Write-Host "[StarPlus 1.0] $Msg" -ForegroundColor Cyan
}

function Write-Ok([string]$Msg) {
    Write-Host "[OK] $Msg" -ForegroundColor Green
}

function Write-Warn([string]$Msg) {
    Write-Host "[WARN] $Msg" -ForegroundColor Yellow
}

# 1. 校验 Python 虚拟环境
if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Error "未找到 Python 虚拟环境：$VenvPython`n请先运行 scripts\install.cmd 安装依赖。"
    exit 1
}

function Test-DockerReady {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        cmd /c "docker info >nul 2>nul"
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $prev
    }
}

# 2. 检查并拉起 Docker Desktop
Write-Step "1/4 检查 Docker 引擎状态..."
$dockerReady = $false
if (Test-DockerReady) {
    $dockerReady = $true
} else {
    $dockerExe = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    if (-not (Test-Path -LiteralPath $dockerExe)) {
        Write-Error "Docker 未运行且未找到默认安装路径：$dockerExe，请先手动启动 Docker Desktop。"
        exit 1
    }
    Write-Step "Docker 未运行，正在拉起 Docker Desktop（最多等待 90 秒）..."
    Start-Process -FilePath $dockerExe | Out-Null
    for ($i = 0; $i -lt 45; $i++) {
        Start-Sleep -Seconds 2
        if (Test-DockerReady) {
            $dockerReady = $true
            break
        }
    }
}
if (-not $dockerReady) {
    Write-Error "Docker Desktop 启动超时，请检查 Docker Desktop 状态后重试。"
    exit 1
}
Write-Ok "Docker 引擎已就绪。"

# 3. 启动独立 PostgreSQL 16 (pgvector) + Redis 7 容器
Write-Step "2/4 启动持久化数据库底座 (PG16=$PgPort, Redis=$RedisPort)..."
$env:POSTGRES_PORT = "$PgPort"
$env:REDIS_PORT = "$RedisPort"
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
docker compose -f $ComposeFile up -d --wait
$composeExit = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($composeExit -ne 0) {
    Write-Error "docker compose 启动失败，请检查端口 $PgPort / $RedisPort 是否被占用。"
    exit 1
}
Write-Ok "PG16 + pgvector 与 Redis 7 容器已健康运行。"

# 4. 检查本机 API 端口与已有实例
Write-Step "3/4 检查 FastAPI 服务端口 ($Port)..."
$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listening) {
    $ownerPid = $listening.OwningProcess
    $recordedPid = $null
    if (Test-Path -LiteralPath $PidFile) {
        $recordedPid = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
    }
    $isSelf = $false
    try {
        $healthCheck = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/healthz" -TimeoutSec 2 -ErrorAction Stop
        if ($healthCheck.protocol_version -eq "v2") { $isSelf = $true }
    } catch { }

    if ($isSelf -and -not $Restart) {
        Write-Ok "检测到 StarPlus 1.0 API 已在端口 $Port 正常运行（PID=$ownerPid），无需重复启动。"
        Write-Host "  学生端  : http://127.0.0.1:$Port/" -ForegroundColor White
        Write-Host "  管理后台: http://127.0.0.1:$Port/admin" -ForegroundColor White
        Write-Host "  健康探针: http://127.0.0.1:$Port/healthz" -ForegroundColor White
        if ($OpenBrowser) { Start-Process "http://127.0.0.1:$Port/" }
        exit 0
    } elseif (($isSelf -or ($recordedPid -and "$ownerPid" -eq "$recordedPid")) -and $Restart) {
        Write-Warn "正在重启已有 StarPlus 1.0 进程 (PID=$ownerPid)..."
        Stop-Process -Id $ownerPid -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
    } else {
        Write-Error "端口 $Port 已被其他外部进程占用 (PID=$ownerPid)，为安全起见未强杀。请通过 -Port 指定其他端口。"
        exit 1
    }
}

# 5. 加载 .env（如存在）并设置默认运行环境变量（绝不硬编码上游模型 API Key）
if (Test-Path -LiteralPath $EnvFile) {
    Get-Content -LiteralPath $EnvFile -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $parts = $line.Split("=", 2)
            $k = $parts[0].Trim()
            $v = $parts[1].Trim().Trim('"').Trim("'")
            if ($k -and -not (Test-Path "Env:$k")) {
                Set-Item -Path "Env:$k" -Value $v
            }
        }
    }
}

$env:STARPLUS_PORT = "$Port"
$env:STARPLUS_MOCK_MODE = if ($MockMode) { "true" } else { "false" }
if (-not $env:STARPLUS_PERCEPTION_TIMEOUT_SEC) { $env:STARPLUS_PERCEPTION_TIMEOUT_SEC = "35.0" }
if (-not $env:STARPLUS_RETRIEVAL_TIMEOUT_SEC)  { $env:STARPLUS_RETRIEVAL_TIMEOUT_SEC  = "5.0" }
if (-not $env:STARPLUS_SOLVE_TIMEOUT_SEC)      { $env:STARPLUS_SOLVE_TIMEOUT_SEC      = "150.0" }
if (-not $env:STARPLUS_DATABASE_URL) {
    $env:STARPLUS_DATABASE_URL = "postgresql+asyncpg://starplus:starplus_dev_change_me@127.0.0.1:$PgPort/starplus"
}
if (-not $env:STARPLUS_DATABASE_SYNC_URL) {
    $env:STARPLUS_DATABASE_SYNC_URL = "postgresql+psycopg://starplus:starplus_dev_change_me@127.0.0.1:$PgPort/starplus"
}
if (-not $env:STARPLUS_REDIS_URL) {
    $env:STARPLUS_REDIS_URL = "redis://127.0.0.1:$RedisPort/0"
}
$env:STARPLUS_REDIS_FALLBACK_MEMORY = "false"
if (-not $env:STARPLUS_MEDIA_TTL_HOURS) { $env:STARPLUS_MEDIA_TTL_HOURS = "0" }
$env:STARPLUS_CORS_ORIGINS = "http://127.0.0.1:$Port,http://localhost:$Port"
if (-not $env:STARPLUS_ADMIN_TOKEN) { $env:STARPLUS_ADMIN_TOKEN = "starplus-dev-admin" }

# 6. 后台启动 FastAPI / Uvicorn 并轮询 /healthz
Write-Step "4/4 启动 StarPlus 1.0 FastAPI 服务 (http://127.0.0.1:$Port, mock_mode=$($env:STARPLUS_MOCK_MODE))..."
$proc = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port" `
    -WorkingDirectory $ApiDir `
    -RedirectStandardOutput $StdoutLog `
    -RedirectStandardError $StderrLog `
    -WindowStyle Hidden `
    -PassThru

Set-Content -LiteralPath $PidFile -Value $proc.Id -Encoding ASCII

$apiReady = $false
$health = $null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    if ($proc.HasExited) {
        Write-Error "FastAPI 进程意外退出 (ExitCode=$($proc.ExitCode))，请查看日志：$StderrLog"
        exit 1
    }
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/healthz" -TimeoutSec 2 -ErrorAction Stop
        if ($health.status -eq "ok") {
            $apiReady = $true
            break
        }
    } catch { }
}

if (-not $apiReady) {
    Write-Error "服务在 15 秒内未就绪，请检查日志：$StderrLog"
    exit 1
}

Write-Host ""
Write-Ok "StarPlus 1.0 完整项目已启动就绪！(PID=$($proc.Id))"
Write-Host "  学生端首页 : http://127.0.0.1:$Port/" -ForegroundColor White
Write-Host "  后台管理页 : http://127.0.0.1:$Port/admin" -ForegroundColor White
Write-Host "  健康检查   : http://127.0.0.1:$Port/healthz" -ForegroundColor White
Write-Host "  运行状态   : DB=$($health.db_dialect) (pgvector=$($health.pgvector)) | Redis=$($health.redis) | Mock=$($health.mock_mode)" -ForegroundColor Gray
Write-Host "  题库与考点 : 公共题 $($health.question_count) 道 | 标准考点 $($health.exam_point_count) 个" -ForegroundColor Gray
Write-Host "  运行日志   : $StdoutLog" -ForegroundColor Gray
Write-Host "  停止服务   : .\stop_starplus.ps1 (加 -All 同步停止容器)" -ForegroundColor Gray

if ($OpenBrowser) {
    Start-Process "http://127.0.0.1:$Port/"
}
