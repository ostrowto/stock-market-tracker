@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if /i "%~1"=="--console" goto console_mode

REM Silent mode by default: launches MariaDB + pythonw.exe without a black terminal window!
REM All live logs and heartbeat status appear directly in the browser top ticker bar.
start "" wscript.exe "%~dp0start_silent.vbs"
exit /b 0

:console_mode
echo [1/3] Checking MariaDB (port 3306)...
powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port 3306 -InformationLevel Quiet) { exit 0 } else { exit 1 }"
if errorlevel 1 (
    if exist "C:\Program Files\MariaDB 13.1\bin\mysqld.exe" (
        start "MariaDB Stock Tracker" "C:\Program Files\MariaDB 13.1\bin\mysqld.exe" --console --datadir="C:\Program Files\MariaDB 13.1\data" --port=3306
    ) else (
        echo ERROR: MariaDB not found on port 3306.
        pause
        exit /b 1
    )
)

echo [2/3] Checking port 5050...
powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port 5050 -InformationLevel Quiet) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
    echo App already running on port 5050. Opening browser...
    start "" "http://127.0.0.1:5050/"
    exit /b 0
)

set "PY=C:\Users\ostro\AppData\Local\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python"
echo [3/3] Starting Stock Market Tracker in console mode...
"%PY%" -B "%~dp0app.py"
endlocal
