@echo off
cd /d "%~dp0"
if not exist "site\.vitepress\dist\index.html" (
  echo Please run npm ci --ignore-scripts and npm run docs:build first.
  pause
  exit /b 1
)
python -X utf8 scripts\read.py
if errorlevel 1 pause
