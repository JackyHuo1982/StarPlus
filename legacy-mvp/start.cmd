@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call install.cmd
if not exist ".venv\Scripts\python.exe" exit /b 1
".venv\Scripts\python.exe" -c "import importlib.util as u; assert all(u.find_spec(n) for n in ('psycopg','psycopg_pool','alembic','haystack','haystack_integrations','redis'))" 2>nul
if errorlevel 1 call install.cmd
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" run.py --open
if errorlevel 1 pause
