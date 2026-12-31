@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Uruchamiam procedure diagnostyki Stock Market Tracker...
python scripts\run_health_check.py script
echo.
pause
