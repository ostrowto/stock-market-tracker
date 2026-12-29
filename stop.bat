@echo off
chcp 65001 >nul
setlocal
echo Zatrzymywanie Stock Market Tracker (port 5050)...
powershell -NoProfile -Command ^
  "$conns = Get-NetTCPConnection -LocalPort 5050 -State Listen -ErrorAction SilentlyContinue; " ^
  "if (-not $conns) { Write-Host 'Aplikacja nie dziala na porcie 5050.'; exit 0 }; " ^
  "foreach ($p in ($conns.OwningProcess | Select-Object -Unique)) { " ^
  "  Write-Host ('Zatrzymuje PID ' + $p + '...'); " ^
  "  Stop-Process -Id $p -Force -ErrorAction SilentlyContinue " ^
  "}; Write-Host 'Zatrzymano Stock Market Tracker. (MariaDB dziala dalej.)'"
timeout /t 2 /nobreak >nul
endlocal
