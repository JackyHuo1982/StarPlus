@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "ROOT_DIR=%~dp0.."
set "API_DIR=%ROOT_DIR%\apps\api"
set "PID_FILE=%API_DIR%\starplus_api.pid"

if exist "%PID_FILE%" (
    set /p API_PID=<"%PID_FILE%"
    if not "!API_PID!"=="" (
        echo [StarPlus 1.0] 正在停止 FastAPI 进程 (PID=!API_PID!)...
        taskkill /PID !API_PID! /T /F >nul 2>&1
    )
    del /q "%PID_FILE%" >nul 2>&1
) else (
    echo [StarPlus 1.0] 未找到 PID 文件，尝试清理监听 18765 端口的本机进程...
    powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 18765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
)

if /i "%1"=="--all" (
    echo [StarPlus 1.0] 同步停止 Windows 底座容器 (PG / Redis)...
    docker compose -f "%ROOT_DIR%\compose.windows.yaml" stop
)

echo [StarPlus 1.0] 已停止。
endlocal
