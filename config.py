import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

BASE_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)


def load_env_file():
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


load_env_file()

MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = os.getenv("MYSQL_PORT", "3306")
MYSQL_USER = os.getenv("MYSQL_USER", "stock_tracker")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "stock_tracker")

FLASK_HOST = os.getenv("FLASK_HOST", "0.0.0.0")
FLASK_PORT = int(os.getenv("FLASK_PORT", "5050"))
REFRESH_SECONDS = max(15, int(os.getenv("REFRESH_SECONDS", "60")))
WINDOW_SIZE = max(5, int(os.getenv("WINDOW_SIZE", "60")))

# Collector modes:
#   auto   -> pulls directly from API unless Stock Clock One pushed data recently (zero double polling!)
#   pull   -> always pulls directly from API
#   ingest -> pure receiver/viewer mode (never calls external market APIs itself; waits for phone pushes)
COLLECTOR_MODE = os.getenv("COLLECTOR_MODE", "auto").strip().lower()
if COLLECTOR_MODE not in ("auto", "pull", "ingest"):
    COLLECTOR_MODE = "auto"

INGEST_TOKEN = os.getenv("INGEST_TOKEN", "").strip()
INGEST_PAUSE_SECONDS = max(60, int(os.getenv("INGEST_PAUSE_SECONDS", "180")))

# Application role:
#   full    -> everything enabled (default; ideal for laptop-only / friend package)
#   nas     -> autonomous 24/7 data collector + DB + light viewer (heavy compute UI/APIs grayed out)
#   compute -> laptop/Orange Pi logic node connecting to remote Synology MariaDB
APP_ROLE = os.getenv("APP_ROLE", "full").strip().lower()
if APP_ROLE not in ("full", "nas", "compute"):
    APP_ROLE = "full"
COMPUTE_ENABLED = APP_ROLE != "nas"

# Collector node identity ("orange_pi" on 24/7 SBC, "pc" on laptop/desktop)
COLLECTOR_NODE = os.getenv("COLLECTOR_NODE", "orange_pi" if APP_ROLE == "nas" else "pc").strip().lower()
if COLLECTOR_NODE not in ("orange_pi", "pc"):
    COLLECTOR_NODE = "orange_pi" if APP_ROLE == "nas" else "pc"

# Optional URL of the Orange Pi 24/7 collector (used for health/link display on compute laptop)
ORANGE_PI_URL = os.getenv("ORANGE_PI_URL", "").strip().rstrip("/")

# Optional override for disk-space & growth forecast reporting (e.g. /app/data or Z:\...)
STORAGE_REPORT_PATH = os.getenv("STORAGE_REPORT_PATH", "").strip()

# Retention policy (0 = keep forever)
RETENTION_DAYS_1M = int(os.getenv("RETENTION_DAYS_1M", "30"))
RETENTION_DAYS_5M = int(os.getenv("RETENTION_DAYS_5M", "90"))
RETENTION_DAYS_15M = int(os.getenv("RETENTION_DAYS_15M", "180"))
RETENTION_DAYS_1H = int(os.getenv("RETENTION_DAYS_1H", "0"))

TIMEFRAMES = ("1m", "5m", "15m", "1h")
TIMEFRAME_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
}

# Smart default rolling window sizes per timeframe (when user switches to Rolling mode)
DEFAULT_ROLLING_WINDOWS = {
    "1m": 60,   # 1 hour of 1-minute candles
    "5m": 60,   # 5 hours of 5-minute candles
    "15m": 32,  # 8 hours (≈1 regular session)
    "1h": 16,   # 16 hours (US pre+reg+post)
}

WARSAW_TZ = ZoneInfo("Europe/Warsaw")
NY_TZ = ZoneInfo("America/New_York")
BERLIN_TZ = ZoneInfo("Europe/Berlin")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)


def database_url(database=None):
    db_name = database or MYSQL_DATABASE
    return (
        f"mysql+pymysql://{quote_plus(MYSQL_USER)}:{quote_plus(MYSQL_PASSWORD)}"
        f"@{MYSQL_HOST}:{MYSQL_PORT}/{quote_plus(db_name)}?charset=utf8mb4"
    )


def utc_now_naive():
    """Consistent naive UTC datetime for all DB storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def floor_to_bucket(dt, timeframe):
    """Floor a naive UTC datetime to its timeframe bucket boundary."""
    step = TIMEFRAME_SECONDS[timeframe]
    epoch = int(dt.replace(tzinfo=timezone.utc).timestamp())
    floored = (epoch // step) * step
    return datetime.fromtimestamp(floored, tz=timezone.utc).replace(tzinfo=None)


def to_iso_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="seconds") + "Z"


def to_warsaw(dt_utc_naive):
    if dt_utc_naive is None:
        return None
    return dt_utc_naive.replace(tzinfo=timezone.utc).astimezone(WARSAW_TZ)


def make_candle_uid(bucket_utc_naive, venue_or_mic, symbol, timeframe):
    """
    Deterministic, human-readable unique candle signature based on:
    UTC Date-Time + Exchange/MIC + Symbol + Timeframe.
    Example: 20261229-1530-XNAS-HELP-1m
    """
    dt_part = bucket_utc_naive.strftime("%Y%m%d-%H%M")
    venue = "".join(ch for ch in (venue_or_mic or "MKT").upper() if ch.isalnum())[:12] or "MKT"
    sym = "".join(ch for ch in (symbol or "SYM").upper() if ch.isalnum() or ch in (".", ":"))[:24] or "SYM"
    sym = sym.replace(":", "-")
    return f"{dt_part}-{venue}-{sym}-{timeframe}"


def resolve_market_profile(symbol, mic=None, exchange=None, currency=None):
    """
    Determine market session timezone, hours (local exchange time), and benchmark index.
    Supports US, GPW, DE (XETRA/XFRA), Crypto 24/7, Japan (TSE), Korea (KRX),
    Hong Kong / China (HKEX/SSE/SZSE), and Saudi Arabia (Tadawul).
    """
    sym = (symbol or "").upper()
    m = (mic or "").upper()
    ex = (exchange or "").upper()
    cur = (currency or "").upper()

    if sym.endswith(("-USD", "-EUR", "-USDT")) or m in ("CRYPTO", "CCC") or ex in ("CRYPTO", "CCC"):
        return {
            "market": "CRYPTO",
            "label": "Crypto (24/7 UTC)",
            "tz": timezone.utc,
            "tz_name": "UTC",
            "pre_range": None,
            "reg_range": "00:00–24:00 UTC (24/7)",
            "post_range": None,
            "expected_hours": 24,
            "index_symbol": "BTC-USD",
            "index_name": "Bitcoin",
            "secondary_index": "ETH-USD",
            "secondary_index_name": "Ethereum",
        }

    if sym.endswith("=F") or m in ("CMX", "NYM", "COMEX", "NYMEX", "CBT", "ICE") or ex in ("CMX", "NYM", "COMEX", "NYMEX"):
        return {
            "market": "COMMODITIES",
            "label": "Commodities (Gold / Oil)",
            "tz": NY_TZ,
            "tz_name": "America/New_York",
            "pre_range": None,
            "reg_range": "Futures (COMEX / NYMEX · ET)",
            "post_range": None,
            "expected_hours": 23,
            "index_symbol": "GC=F",
            "index_name": "Gold Futures",
            "secondary_index": "CL=F",
            "secondary_index_name": "WTI Crude Oil",
        }

    if sym.endswith(".WA") or m == "XWAR" or cur == "PLN":
        return {
            "market": "GPW",
            "label": "Warsaw (GPW)",
            "tz": WARSAW_TZ,
            "tz_name": "Europe/Warsaw",
            "pre_range": None,
            "reg_range": "09:00–17:00 CET",
            "post_range": None,
            "expected_hours": 8,
            "index_symbol": "WIG20.WA",
            "index_name": "WIG20",
            "secondary_index": "^GDAXI",
            "secondary_index_name": "DAX",
        }

    if sym.endswith((".DE", ".F")) or m in ("XETR", "XFRA") or ex in ("GER", "FRA", "XETR", "XFRA") or sym.startswith(("XETR:", "XFRA:")):
        return {
            "market": "DE",
            "label": "Germany (Xetra / Frankfurt)",
            "tz": BERLIN_TZ,
            "tz_name": "Europe/Berlin",
            "pre_range": "08:00–09:00 CET",
            "reg_range": "09:00–17:30 CET",
            "post_range": "17:30–22:00 CET",
            "expected_hours": 14,
            "index_symbol": "^GDAXI",
            "index_name": "DAX",
            "secondary_index": "^IXIC",
            "secondary_index_name": "NASDAQ",
        }

    if sym.endswith(".T") or m == "XTKS" or ex in ("TSE", "JPX") or cur == "JPY":
        return {
            "market": "ASIA",
            "label": "Tokyo (TSE)",
            "tz": ZoneInfo("Asia/Tokyo"),
            "tz_name": "Asia/Tokyo",
            "pre_range": None,
            "reg_range": "09:00–15:30 JST (01:00–07:30 PL)",
            "post_range": None,
            "expected_hours": 6,
            "index_symbol": "^N225",
            "index_name": "Nikkei 225",
            "secondary_index": "^IXIC",
            "secondary_index_name": "NASDAQ",
        }

    if sym.endswith((".KS", ".KQ")) or m == "XKRX" or ex in ("KRX", "KSC") or cur == "KRW":
        return {
            "market": "ASIA",
            "label": "Seoul (KRX)",
            "tz": ZoneInfo("Asia/Seoul"),
            "tz_name": "Asia/Seoul",
            "pre_range": None,
            "reg_range": "09:00–15:30 KST (01:00–07:30 PL)",
            "post_range": None,
            "expected_hours": 6,
            "index_symbol": "^KS11",
            "index_name": "KOSPI",
            "secondary_index": "^N225",
            "secondary_index_name": "Nikkei 225",
        }

    if sym.endswith(".HK") or m == "XHKG" or ex in ("HKEX", "HKG") or cur == "HKD":
        return {
            "market": "ASIA",
            "label": "Hong Kong (HKEX)",
            "tz": ZoneInfo("Asia/Hong_Kong"),
            "tz_name": "Asia/Hong_Kong",
            "pre_range": None,
            "reg_range": "09:30–16:00 HKT (02:30–09:00 PL)",
            "post_range": None,
            "expected_hours": 6,
            "index_symbol": "^HSI",
            "index_name": "Hang Seng",
            "secondary_index": "^IXIC",
            "secondary_index_name": "NASDAQ",
        }

    if sym.endswith((".SS", ".SZ")) or m in ("XSHG", "XSHE") or ex in ("SSE", "SHH", "SZSE") or cur == "CNY":
        return {
            "market": "ASIA",
            "label": "China (SSE / SZSE)",
            "tz": ZoneInfo("Asia/Shanghai"),
            "tz_name": "Asia/Shanghai",
            "pre_range": None,
            "reg_range": "09:30–15:00 CST (02:30–08:00 PL)",
            "post_range": None,
            "expected_hours": 5,
            "index_symbol": "000001.SS",
            "index_name": "SSE Composite",
            "secondary_index": "^HSI",
            "secondary_index_name": "Hang Seng",
        }

    if sym.endswith(".SR") or m == "XSAU" or ex in ("TADAWUL", "SAU") or cur == "SAR":
        return {
            "market": "ME",
            "label": "Riyadh (Tadawul)",
            "tz": ZoneInfo("Asia/Riyadh"),
            "tz_name": "Asia/Riyadh",
            "pre_range": None,
            "reg_range": "10:00–15:00 AST (Sun–Thu)",
            "post_range": None,
            "expected_hours": 5,
            "index_symbol": "^TASI.SR",
            "index_name": "TASI",
            "secondary_index": "^GSPC",
            "secondary_index_name": "S&P 500",
        }

    # Default to US equities & ETFs (NASDAQ / NYSE)
    return {
        "market": "US",
        "label": "USA (NASDAQ / NYSE)",
        "tz": NY_TZ,
        "tz_name": "America/New_York",
        "pre_range": "04:00–09:30 ET (10:00–15:30 PL)",
        "reg_range": "09:30–16:00 ET (15:30–22:00 PL)",
        "post_range": "16:00–20:00 ET (22:00–02:00 PL)",
        "expected_hours": 16,
        "index_symbol": "^IXIC",
        "index_name": "NASDAQ",
        "secondary_index": "^GSPC",
        "secondary_index_name": "S&P 500",
    }
