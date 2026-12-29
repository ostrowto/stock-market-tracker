import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent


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
    """
    sym = (symbol or "").upper()
    m = (mic or "").upper()
    ex = (exchange or "").upper()
    cur = (currency or "").upper()

    if sym.endswith(".WA") or m == "XWAR" or cur == "PLN":
        return {
            "market": "GPW",
            "label": "Warszawa (GPW)",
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
            "label": "Niemcy (Xetra / Frankfurt)",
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

    # Default to US equities (NASDAQ / NYSE)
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
