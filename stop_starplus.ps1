<#
.SYNOPSIS
    StarPlus 1.0 完整项目一键停止脚本（仅停止本项目进程与容器，严禁触碰外部服务）。
.EXAMPLE
    .\stop_starplus.ps1
    .\stop_starplus.ps1 -All
#>
[CmdletBinding()]
param(
    [int]$Port = 18765,
    [switch]$All
)

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ApiDir = Join-Path $RootDir "apps\api"
$PidFile = Join-Path $ApiDir "starplus_api.pid"
$ComposeFile = Join-Path $RootDir "compose.windows.yaml"

$stopped = $false
if (Test-Path -LiteralPath $PidFile) {
    $apiPid = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
    if ($apiPid) {
        $p = Get-Process -Id $apiPid -ErrorAction SilentlyContinue
        if ($p) {
            Write-Host "[StarPlus 1.0] 正在停止 FastAPI 进程 (PID=$apiPid)..." -ForegroundColor Cyan
            Stop-Process -Id $apiPid -Force -ErrorAction SilentlyContinue
            $stopped = $true
        }
    }
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
}

if (-not $stopped) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) {
        $isSelf = $false
        try {
            $hc = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/healthz" -TimeoutSec 2 -ErrorAction Stop
            if ($hc.protocol_version -eq "v2") { $isSelf = $true }
        } catch { }
        if ($isSelf) {
            Write-Host "[StarPlus 1.0] 正在停止监听端口 $Port 的 StarPlus 进程 (PID=$($conn.OwningProcess))..." -ForegroundColor Cyan
            Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
            $stopped = $true
        } else {
            Write-Host "[WARN] 端口 $Port 进程并非 StarPlus 实例，已跳过保护。" -ForegroundColor Yellow
        }
    }
}

if ($stopped) {
    Write-Host "[OK] StarPlus FastAPI 服务已停止。" -ForegroundColor Green
} else {
    Write-Host "[INFO] 未发现运行中的 StarPlus FastAPI 服务。" -ForegroundColor Gray
}

if ($All) {
    Write-Host "[StarPlus 1.0] 正在停止 PG16 与 Redis 7 容器 (starplus-win-*)..." -ForegroundColor Cyan
    docker compose -f $ComposeFile stop
    Write-Host "[OK] 数据库底座容器已停止。" -ForegroundColor Green
}
