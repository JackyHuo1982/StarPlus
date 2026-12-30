@echo off
setlocal
cd /d "%~dp0"
echo StarPlus multi-user http://127.0.0.1:8766/  Ctrl+C to stop
".venv\Scripts\python.exe" -B run_multi.py
if errorlevel 1 pause
