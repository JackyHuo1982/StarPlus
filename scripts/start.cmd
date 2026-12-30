@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "ROOT_DIR=%~dp0.."
set "API_DIR=%ROOT_DIR%\apps\api"
set "PID_FILE=%API_DIR%\starplus_api.pid"
set "PYTHON_EXE=%API_DIR%\.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    echo [错误] 未找到虚拟环境 %PYTHON_EXE%，请先执行 scripts\install.cmd
    exit /b 1
)

echo [StarPlus 1.0] 检查 Windows 底座容器 (PG 55436 / Redis 56386)...
docker compose -f "%ROOT_DIR%\compose.windows.yaml" up -d >nul 2>&1

echo [StarPlus 1.0] 启动本机 FastAPI 服务 (http://127.0.0.1:18765)...
pushd "%API_DIR%"
powershell -NoProfile -Command "$p = Start-Process -FilePath '%PYTHON_EXE%' -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','18765' -WorkingDirectory '%API_DIR%' -PassThru; Set-Content -Path '%PID_FILE%' -Value $p.Id"
popd

echo [StarPlus 1.0] 服务已启动：
echo   - 学生端: http://127.0.0.1:18765/
echo   - 管理端: http://127.0.0.1:18765/admin
echo   - 探针  : http://127.0.0.1:18765/healthz
echo [StarPlus 1.0] 如需停止请运行 scripts\stop.cmd
endlocal
