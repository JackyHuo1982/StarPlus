@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.13 -m venv .venv
if not exist ".venv\Scripts\python.exe" (
 echo Python 3.13 is required.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt -r requirements-app.txt -r requirements-storage.txt -r requirements-migrations.in
if errorlevel 1 (
 pause
 exit /b 1
)
