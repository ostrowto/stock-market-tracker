# Bezpieczny backup bazy MariaDB z laptopa bezpośrednio na udział Synology (Z:\...\logs\backups)
param(
    [string]$ProjectDir = "Z:\Antigravity_Projekty_Dla_Kolegi\stock-market-tracker",
    [string]$DumpExe = "C:\Program Files\MariaDB 13.1\bin\mariadb-dump.exe"
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $DumpExe)) {
    $DumpExe = "C:\Program Files\MariaDB 13.1\bin\mysqldump.exe"
}
if (-not (Test-Path $DumpExe)) {
    throw "Nie znaleziono mariadb-dump.exe ani mysqldump.exe!"
}

$envFile = Join-Path $ProjectDir ".env"
if (-not (Test-Path $envFile)) {
    throw "Brak pliku .env w $ProjectDir"
}

$cfg = @{}
Get-Content $envFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $parts = $line.Split("=", 2)
        $cfg[$parts[0].Trim()] = $parts[1].Trim()
    }
}

$backupDir = Join-Path $ProjectDir "logs\backups"
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$outFile = Join-Path $backupDir "stock_tracker_backup_$ts.sql"

$env:MYSQL_PWD = $cfg["MYSQL_PASSWORD"]
$args = @(
    "--host=$($cfg['MYSQL_HOST'])",
    "--port=$($cfg['MYSQL_PORT'])",
    "--user=$($cfg['MYSQL_USER'])",
    "--single-transaction",
    "--routines",
    "--triggers",
    "--default-character-set=utf8mb4",
    $cfg["MYSQL_DATABASE"]
)

Write-Host "Tworzenie backupu bazy do: $outFile ..."
& $DumpExe @args | Out-File -FilePath $outFile -Encoding utf8
$env:MYSQL_PWD = $null

$mb = [math]::Round((Get-Item $outFile).Length / 1MB, 2)
$tail = (Get-Content $outFile -Tail 2) -join " "
Write-Host "OK: $outFile ($mb MB)"
Write-Host "Stopka: $tail"
