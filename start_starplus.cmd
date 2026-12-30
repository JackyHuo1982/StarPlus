@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_starplus.ps1" -Restart -OpenBrowser %*
echo.
pause
