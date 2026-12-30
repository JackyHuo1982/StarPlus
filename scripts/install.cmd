@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "ROOT_DIR=%~dp0.."
set "API_DIR=%ROOT_DIR%\apps\api"

echo [StarPlus 1.0] 开始初始化 Windows 本机开发与验收环境...

if not exist "%ROOT_DIR%\.env" (
    copy "%ROOT_DIR%\.env.example" "%ROOT_DIR%\.env" >nul
    echo [StarPlus 1.0] 已从 .env.example 生成 .env（模型密钥请通过后台加密录入）
)

echo [StarPlus 1.0] 1/3 启动 PostgreSQL 16 (55436) 与 Redis 7 (56386)...
docker compose -f "%ROOT_DIR%\compose.windows.yaml" up -d
if errorlevel 1 (
    echo [警告] Docker Compose 启动失败，请确认 Docker Desktop (Linux 容器引擎) 正在运行。
)

echo [StarPlus 1.0] 2/3 创建 Python 3.13 虚拟环境并安装依赖...
pushd "%API_DIR%"
where uv >nul 2>&1
if %errorlevel%==0 (
    if not exist ".venv\Scripts\python.exe" (
        uv venv --python 3.13 .venv
    )
    uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
) else (
    if not exist ".venv\Scripts\python.exe" (
        python -m venv .venv
    )
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install -e ".[dev]"
)
if errorlevel 1 (
    popd
    echo [错误] Python 依赖安装失败。
    exit /b 1
)

echo [StarPlus 1.0] 3/3 执行数据库迁移与空库洁净初始化...
.venv\Scripts\alembic.exe upgrade head
if errorlevel 1 (
    echo [提示] Alembic 迁移未完成（如 PG 容器尚未就绪，可稍后重试 alembic upgrade head）。
)
.venv\Scripts\python.exe -c "import asyncio; from app.db.init_db import init_database; asyncio.run(init_database(create_tables=False))"
popd

echo [StarPlus V1.0-Dev Build] 初始化完成！运行 start_starplus.cmd 或 .\start_starplus.ps1 -OpenBrowser 启动本机 18765 服务。
endlocal
