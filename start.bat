@echo off
setlocal
cd /d "%~dp0"

echo [1/5] Sprawdzam MariaDB...
powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port 3306 -InformationLevel Quiet) { exit 0 } else { exit 1 }"
if errorlevel 1 (
    start "MariaDB Stock Tracker" "C:\Program Files\MariaDB 13.1\bin\mysqld.exe" --console --datadir="C:\Program Files\MariaDB 13.1\data" --port=3306
)

echo [2/5] Czekam na MariaDB...
set /a attempts=0
:wait_db
powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port 3306 -InformationLevel Quiet) { exit 0 } else { exit 1 }"
if not errorlevel 1 goto db_ready
set /a attempts+=1
if %attempts% GEQ 30 (
    echo ERROR: MariaDB nie odpowiada.
    pause
    exit /b 1
)
timeout /t 1 /nobreak >nul
goto wait_db

:db_ready
echo MariaDB OK.

echo [3/5] Przygotowuje cztery źródłowe bazy...
"C:\Program Files\MariaDB 13.1\bin\mariadb.exe" -u root -e "CREATE DATABASE IF NOT EXISTS stock_tracker CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE DATABASE IF NOT EXISTS stock_xetra CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE DATABASE IF NOT EXISTS stock_frankfurt CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE DATABASE IF NOT EXISTS stock_yahoo CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE DATABASE IF NOT EXISTS stock_tradingview CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER IF NOT EXISTS 'stock_tracker'@'localhost' IDENTIFIED BY 'change-me'; CREATE USER IF NOT EXISTS 'stock_tracker'@'127.0.0.1' IDENTIFIED BY 'change-me'; GRANT ALL PRIVILEGES ON stock_tracker.* TO 'stock_tracker'@'localhost'; GRANT ALL PRIVILEGES ON stock_tracker.* TO 'stock_tracker'@'127.0.0.1'; GRANT ALL PRIVILEGES ON stock_xetra.* TO 'stock_tracker'@'localhost'; GRANT ALL PRIVILEGES ON stock_xetra.* TO 'stock_tracker'@'127.0.0.1'; GRANT ALL PRIVILEGES ON stock_frankfurt.* TO 'stock_tracker'@'localhost'; GRANT ALL PRIVILEGES ON stock_frankfurt.* TO 'stock_tracker'@'127.0.0.1'; GRANT ALL PRIVILEGES ON stock_yahoo.* TO 'stock_tracker'@'localhost'; GRANT ALL PRIVILEGES ON stock_yahoo.* TO 'stock_tracker'@'127.0.0.1'; GRANT ALL PRIVILEGES ON stock_tradingview.* TO 'stock_tracker'@'localhost'; GRANT ALL PRIVILEGES ON stock_tradingview.* TO 'stock_tracker'@'127.0.0.1'; FLUSH PRIVILEGES;"

powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port 9222 -InformationLevel Quiet) { exit 0 } else { exit 1 }"
if errorlevel 1 (
    echo [4/5] Uruchamiam widoczny Chrome z trzema kartami...
    start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --no-first-run --no-default-browser-check --user-data-dir="C:\Users\ostro\ChromeStockProfile" "https://live.deutsche-boerse.com/equity/rheinmetall-ag?mic=XETR" "https://live.deutsche-boerse.com/equity/rheinmetall-ag?mic=XFRA" "https://finance.yahoo.com/quote/RHM.DE/" "https://pl.tradingview.com/symbols/XETR-RHM/"
) else (
    echo [4/5] Chrome port 9222 juz dziala.
)

echo Czekam na Chrome...
set /a chrome_attempts=0
:wait_chrome
powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port 9222 -InformationLevel Quiet) { exit 0 } else { exit 1 }"
if not errorlevel 1 goto chrome_ready
set /a chrome_attempts+=1
if %chrome_attempts% GEQ 30 (
    echo ERROR: Chrome nie udostepnia portu 9222.
    pause
    exit /b 1
)
timeout /t 1 /nobreak >nul
goto wait_chrome

:chrome_ready
echo Chrome OK.
echo [5/5] Uruchamiam aplikacje...
start "Stock Market Tracker" "C:\Users\ostro\AppData\Local\Programs\Python\Python313\python.exe" -B "Z:\Antigravity_Projekty_Dla_Kolegi\stock-market-tracker\app.py"

set /a app_attempts=0
:wait_app
powershell -NoProfile -Command "$r=Invoke-WebRequest -Uri 'http://127.0.0.1:5050/api/status' -UseBasicParsing -TimeoutSec 2 -ErrorAction SilentlyContinue; if ($r -and $r.StatusCode -eq 200) { exit 0 } else { exit 1 }"
if not errorlevel 1 goto app_ready
set /a app_attempts+=1
if %app_attempts% GEQ 30 (
    echo ERROR: aplikacja Flask nie odpowiada.
    pause
    exit /b 1
)
timeout /t 1 /nobreak >nul
goto wait_app

:app_ready
echo Aplikacja OK.
start "" "http://127.0.0.1:5050/"
timeout /t 3 /nobreak >nul
endlocal
