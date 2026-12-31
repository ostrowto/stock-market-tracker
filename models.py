import hashlib
import hmac
import json
import os
import secrets
from datetime import timedelta

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import declarative_base, sessionmaker

from config import (
    RETENTION_DAYS_15M,
    RETENTION_DAYS_1H,
    RETENTION_DAYS_1M,
    RETENTION_DAYS_5M,
    database_url,
    make_candle_uid,
    utc_now_naive,
)

Base = declarative_base()

LEGACY_SOURCE_DBS = (
    "stock_xetra",
    "stock_frankfurt",
    "stock_yahoo",
    "stock_tradingview",
)


class Instrument(Base):
    __tablename__ = "instruments"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    symbol = Column(String(50), nullable=False)
    isin = Column(String(20))
    url = Column(String(500))
    mic = Column(String(20))
    exchange = Column(String(40))
    source = Column(String(50), nullable=False)  # yahoo | deutsche_boerse | tradingview | stockclockone
    currency = Column(String(10))
    active = Column(Integer, default=1, nullable=False)
    main_view = Column(Integer, default=1, nullable=False)
    is_default = Column(Integer, default=0, nullable=False)
    pinned = Column(Integer, default=0, nullable=False)
    sort_order = Column(Integer, default=0, nullable=False)
    last_ingest_at = Column(DateTime)  # Last push received from Stock Clock One
    created_at = Column(DateTime)
    updated_at = Column(DateTime)
    deleted_at = Column(DateTime)

    def canonical_group_key(self):
        """
        Group the same company across different sources for /compare:
        Prefer ISIN when known, else normalized base ticker.
        """
        if self.isin:
            return self.isin.upper()
        sym = (self.symbol or "").upper()
        if ":" in sym:
            sym = sym.split(":", 1)[1]
        for suffix in (".DE", ".F", ".WA"):
            if sym.endswith(suffix):
                sym = sym[: -len(suffix)]
        return sym

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "symbol": self.symbol,
            "isin": self.isin,
            "group_key": self.canonical_group_key(),
            "url": self.url,
            "mic": self.mic,
            "exchange": self.exchange,
            "source": self.source,
            "currency": self.currency,
            "active": bool(self.active),
            "main_view": bool(self.main_view),
            "is_default": bool(self.is_default),
            "pinned": bool(self.pinned),
            "sort_order": int(self.sort_order or 0),
            "last_ingest_at": self.last_ingest_at.isoformat(timespec="seconds") + "Z" if self.last_ingest_at else None,
            "created_at": self.created_at.isoformat(timespec="seconds") + "Z" if self.created_at else None,
            "updated_at": self.updated_at.isoformat(timespec="seconds") + "Z" if self.updated_at else None,
            "deleted_at": self.deleted_at.isoformat(timespec="seconds") + "Z" if self.deleted_at else None,
        }


class Candle(Base):
    __tablename__ = "candles"
    __table_args__ = (
        UniqueConstraint("instrument_id", "timeframe", "bucket_start", name="uq_candle_inst_tf_ts"),
        Index("ix_candle_lookup", "instrument_id", "timeframe", "bucket_start"),
        Index("ix_candle_uid", "candle_uid"),
    )

    id = Column(Integer, primary_key=True)
    candle_uid = Column(String(100))  # Unique readable signature: YYYYMMDD-HHMM-MIC-SYMBOL-TF
    instrument_id = Column(Integer, nullable=False)
    source = Column(String(50), nullable=False)
    symbol = Column(String(50), nullable=False)
    timeframe = Column(String(10), nullable=False)  # 1m | 5m | 15m | 1h
    bucket_start = Column(DateTime, nullable=False)  # UTC naive
    open = Column(Float)
    high = Column(Float)
    low = Column(Float)
    close = Column(Float)
    volume = Column(Float)       # candle volume (NULL when unavailable — never faked as 0)
    cum_volume = Column(Float)   # cumulative daily volume reported by exchange API
    prev_close = Column(Float)   # session previous close reported by source
    day_low = Column(Float)
    day_high = Column(Float)
    direction = Column(Integer)  # 2=up (close>open), 1=down (close<open), 0=flat
    change_abs = Column(Float)
    change_pct = Column(Float)
    session_tag = Column(String(40))
    currency = Column(String(10))
    ingest_origin = Column(String(30), default="pull")  # pull | stockclockone
    status = Column(String(20), nullable=False, default="ok")
    google_ref_at = Column(DateTime)
    updated_at = Column(DateTime, nullable=False)


class Log(Base):
    __tablename__ = "logs"

    id = Column(Integer, primary_key=True)
    log_no_day = Column(Integer, nullable=False)
    occurred_at = Column(DateTime, nullable=False)  # UTC naive
    session_id = Column(String(80), nullable=False)
    source = Column(String(50), nullable=False)
    description = Column(Text, nullable=False)
    info = Column(Text)
    status = Column(String(20), nullable=False)
    tone = Column(String(20), default="neutral")


def hash_pin(pin: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return f"pbkdf2${salt}${dk.hex()}"


def verify_pin(pin: str, stored_hash: str) -> bool:
    if not pin or not stored_hash or not stored_hash.startswith("pbkdf2$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    _, salt, hex_dk = parts
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return hmac.compare_digest(dk.hex(), hex_dk)


GLOBAL_BROKERS = [
    # USA
    {"code": "IBKR", "name": "Interactive Brokers", "region": "Global / USA"},
    {"code": "SCHWAB", "name": "Charles Schwab", "region": "USA"},
    {"code": "FIDELITY", "name": "Fidelity Investments", "region": "USA"},
    {"code": "VANGUARD", "name": "Vanguard", "region": "USA"},
    {"code": "ROBINHOOD", "name": "Robinhood", "region": "USA"},
    {"code": "WEBULL", "name": "Webull", "region": "USA"},
    {"code": "MORGAN", "name": "Morgan Stanley / E*TRADE", "region": "USA"},
    {"code": "TASTY", "name": "tastytrade", "region": "USA"},
    # Europe
    {"code": "XTB", "name": "XTB", "region": "Europe / Poland"},
    {"code": "DEGIRO", "name": "DEGIRO (flatexDEGIRO)", "region": "Europe"},
    {"code": "TR", "name": "Trade Republic", "region": "Europe / Germany"},
    {"code": "SCALABLE", "name": "Scalable Capital", "region": "Europe / Germany"},
    {"code": "SAXO", "name": "Saxo Bank", "region": "Europe / Global"},
    {"code": "ETORO", "name": "eToro", "region": "Europe / Global"},
    {"code": "COMDIRECT", "name": "comdirect", "region": "Germany"},
    {"code": "CONSORS", "name": "Consorsbank", "region": "Germany"},
    {"code": "IG", "name": "IG Group", "region": "Europe / UK"},
    {"code": "T212", "name": "Trading 212", "region": "Europe / UK"},
    {"code": "REVOLUT", "name": "Revolut", "region": "Europe / UK"},
    {"code": "SWISSQUOTE", "name": "Swissquote", "region": "Switzerland / Europe"},
    # Poland
    {"code": "BOSSA", "name": "DM BOŚ (Bossa)", "region": "Poland"},
    {"code": "MBANK", "name": "mBank eMakler", "region": "Poland"},
    {"code": "PKO_BM", "name": "PKO BP Biuro Maklerskie", "region": "Poland"},
    {"code": "SANTANDER_BM", "name": "Santander BM", "region": "Poland"},
    # Japan & Asia
    {"code": "SBI", "name": "SBI Securities", "region": "Japan"},
    {"code": "RAKUTEN", "name": "Rakuten Securities", "region": "Japan"},
    {"code": "NOMURA", "name": "Nomura Securities", "region": "Japan"},
    {"code": "MONEX", "name": "Monex Securities", "region": "Japan"},
    {"code": "MATSUI", "name": "Matsui Securities", "region": "Japan"},
    {"code": "FUTU", "name": "Moomoo / Futu", "region": "Asia / Global"},
    # Crypto
    {"code": "BINANCE", "name": "Binance", "region": "Crypto"},
    {"code": "COINBASE", "name": "Coinbase", "region": "Crypto"},
    {"code": "KRAKEN", "name": "Kraken", "region": "Crypto"},
    {"code": "OTHER", "name": "Other / Self-Custody", "region": "Global"},
]


class InvestorProfile(Base):
    __tablename__ = "investor_profiles"

    id = Column(Integer, primary_key=True)
    slot_no = Column(Integer, nullable=False, unique=True)  # 1 = Master, 2..10 = Investors
    display_name = Column(String(80), nullable=False)
    email = Column(String(160))
    is_master = Column(Integer, default=0, nullable=False)
    pin_hash = Column(String(200))  # salted PBKDF2-HMAC-SHA256; NULL = PIN not yet set
    edu_ack = Column(Integer, default=0, nullable=False)
    prefs_json = Column(Text)  # per-user UI preferences (pinned stars, chart style, cols, sort, etc.)
    updated_at = Column(DateTime)

    def get_prefs(self):
        if not self.prefs_json:
            return {}
        try:
            data = json.loads(self.prefs_json)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def to_public_dict(self):
        return {
            "id": self.id,
            "slot_no": self.slot_no,
            "display_name": self.display_name,
            "email": self.email or "",
            "is_master": bool(self.is_master),
            "pin_configured": bool(self.pin_hash),
            "edu_ack": bool(self.edu_ack),
            "prefs": self.get_prefs(),
            "updated_at": self.updated_at.isoformat(timespec="seconds") + "Z" if self.updated_at else None,
        }


class InvestorPosition(Base):
    __tablename__ = "investor_positions"
    __table_args__ = (
        UniqueConstraint("profile_id", "instrument_id", "broker", name="uq_pos_prof_inst_broker"),
        Index("ix_pos_profile", "profile_id"),
    )

    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, nullable=False)
    instrument_id = Column(Integer, nullable=False)
    broker = Column(String(60), nullable=False)
    shares = Column(Float, nullable=False, default=0.0)
    avg_cost = Column(Float, nullable=False, default=0.0)
    currency = Column(String(10))
    notes = Column(String(240))
    updated_at = Column(DateTime, nullable=False)


class PatternScanRun(Base):
    """Persisted metadata for each Cross-Market Candlestick Pattern Scanner run."""
    __tablename__ = "pattern_scan_runs"

    id = Column(Integer, primary_key=True)
    ran_at = Column(DateTime, nullable=False)  # UTC naive
    timeframe = Column(String(10), nullable=False)
    trend_mode = Column(String(10), nullable=False, default="ema")
    market_filter = Column(String(20), nullable=False, default="ALL")
    symbol_filter = Column(String(50))
    direction_filter = Column(String(20), nullable=False, default="all")
    min_score = Column(Integer, nullable=False, default=0)
    instruments_scanned = Column(Integer, nullable=False, default=0)
    total_hits = Column(Integer, nullable=False, default=0)
    bull_hits = Column(Integer, nullable=False, default=0)
    bear_hits = Column(Integer, nullable=False, default=0)
    engine = Column(String(40), nullable=False, default="cpp-20")
    elapsed_us = Column(Integer, nullable=False, default=0)
    enabled_modules_json = Column(Text)
    triggered_by = Column(String(80))


class PatternScanSignal(Base):
    """Persisted individual candlestick pattern hit with investor-meaning summary."""
    __tablename__ = "pattern_scan_signals"
    __table_args__ = (
        Index("ix_pat_sig_run", "run_id"),
        Index("ix_pat_sig_inst", "instrument_id"),
    )

    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, nullable=False)
    instrument_id = Column(Integer, nullable=False)
    symbol = Column(String(50), nullable=False)
    market = Column(String(20))
    pattern_code = Column(String(50), nullable=False)
    label_pl = Column(String(100))
    label_en = Column(String(100))
    direction = Column(Integer, nullable=False, default=0)
    bars = Column(Integer, nullable=False, default=1)
    score = Column(Integer, nullable=False, default=0)
    trend = Column(String(20))
    trend_matched = Column(Integer, nullable=False, default=0)
    vol_ratio = Column(Float)
    body_ratio = Column(Float)
    atr_ratio = Column(Float)
    close_price = Column(Float)
    candle_uid = Column(String(100))
    bucket_start = Column(DateTime)
    offset_from_end = Column(Integer, nullable=False, default=0)
    investor_meaning_pl = Column(String(260))
    investor_meaning_en = Column(String(260))


class AppSetting(Base):
    """Lightweight persistent key-value store for global runtime controls (e.g., PC/Phone handover)."""
    __tablename__ = "app_settings"

    key = Column(String(80), primary_key=True)
    value_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime)


class SimOrder(Base):
    """Simulated (paper-trading) BUY/SELL order with optional scheduling, limit/stop triggers & P&L."""
    __tablename__ = "sim_orders"
    __table_args__ = (
        Index("ix_sim_orders_profile", "profile_id"),
        Index("ix_sim_orders_inst", "instrument_id"),
        Index("ix_sim_orders_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, nullable=False, default=1)
    instrument_id = Column(Integer, nullable=False)
    symbol = Column(String(50), nullable=False)
    currency = Column(String(12), nullable=False, default="USD")
    side = Column(String(8), nullable=False, default="BUY")       # BUY / SELL
    size_mode = Column(String(10), nullable=False, default="amount")  # amount / units
    amount_input = Column(Float, nullable=False, default=0.0)
    units = Column(Float, nullable=False, default=0.0)
    entry_mode = Column(String(20), nullable=False, default="market")  # market / scheduled / price_drop / price_rise
    target_price = Column(Float)
    scheduled_at = Column(DateTime)       # UTC naive
    exit_scheduled_at = Column(DateTime)  # UTC naive
    stop_loss_price = Column(Float)
    take_profit_price = Column(Float)
    status = Column(String(16), nullable=False, default="pending")  # pending / open / closed / cancelled
    entry_price = Column(Float)
    entry_at = Column(DateTime)
    exit_price = Column(Float)
    exit_at = Column(DateTime)
    exit_reason = Column(String(24))      # manual / scheduled / stop_loss / take_profit / backtest
    pnl_abs = Column(Float)
    pnl_pct = Column(Float)
    notes = Column(String(240))
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)


class DiagnosticRun(Base):
    """Persisted system health check snapshots with diff vs previous run."""
    __tablename__ = "diagnostic_runs"
    __table_args__ = (
        Index("ix_diag_runs_ran_at", "ran_at"),
        Index("ix_diag_runs_trigger", "trigger_type"),
    )

    id = Column(Integer, primary_key=True)
    ran_at = Column(DateTime, nullable=False)           # UTC naive
    trigger_type = Column(String(24), nullable=False)   # manual / auto_daily / script
    node = Column(String(24), nullable=False, default="pc")
    overall_status = Column(String(12), nullable=False, default="OK")  # OK / WARN / ERROR
    summary_text = Column(String(360))
    snapshot_json = Column(Text, nullable=False, default="{}")
    diff_json = Column(Text, nullable=False, default="{}")


class PowerSwapRun(Base):
    """Persisted history of Orange Pi power-source swap procedures (/power-swap)."""
    __tablename__ = "power_swap_runs"
    __table_args__ = (
        Index("ix_power_swap_started_at", "started_at"),
    )

    id = Column(Integer, primary_key=True)
    nonce = Column(String(32), nullable=False, unique=True)
    actor = Column(String(80), nullable=False)
    started_at = Column(DateTime, nullable=False)       # UTC naive
    shutdown_at = Column(DateTime)                      # UTC naive
    recovered_at = Column(DateTime)                     # UTC naive
    status = Column(String(20), nullable=False, default="started")  # started | success | failed | note
    cpu_temp_before_c = Column(Float)
    cpu_temp_after_c = Column(Float)
    boot_seconds = Column(Integer)
    notes = Column(Text)

    def to_dict(self):
        return {
            "id": self.id,
            "nonce": self.nonce,
            "actor": self.actor,
            "started_at": self.started_at.isoformat(timespec="seconds") + "Z" if self.started_at else None,
            "shutdown_at": self.shutdown_at.isoformat(timespec="seconds") + "Z" if self.shutdown_at else None,
            "recovered_at": self.recovered_at.isoformat(timespec="seconds") + "Z" if self.recovered_at else None,
            "status": self.status,
            "cpu_temp_before_c": self.cpu_temp_before_c,
            "cpu_temp_after_c": self.cpu_temp_after_c,
            "boot_seconds": self.boot_seconds,
            "notes": self.notes or "",
        }


DAX_ISINS = {
    "ADS.DE": "DE000A1EWWW0",   # adidas AG
    "AIR.DE": "NL0000235190",   # Airbus SE
    "ALV.DE": "DE0008404005",   # Allianz SE
    "BAS.DE": "DE000BASF111",   # BASF SE
    "BAYN.DE": "DE000BAY0017",  # Bayer AG
    "BEI.DE": "DE0005200000",   # Beiersdorf AG
    "BMW.DE": "DE0005190003",   # BMW AG
    "DB1.DE": "DE0005810055",   # Deutsche Börse AG
    "DHL.DE": "DE0005552004",   # DHL Group
    "DTE.DE": "DE0005557508",   # Deutsche Telekom AG
    "EOAN.DE": "DE000ENAG999",  # E.ON SE
    "IFX.DE": "DE0006231004",   # Infineon Technologies AG
    "MBG.DE": "DE0007100000",   # Mercedes-Benz Group AG
    "MRK.DE": "DE0006599905",   # Merck KGaA
    "MUV2.DE": "DE0008430026",  # Munich Re
    "RHM.DE": "DE0007030009",   # Rheinmetall AG
    "RWE.DE": "DE0007037129",   # RWE AG
    "SAP.DE": "DE0007164600",   # SAP SE
    "SIE.DE": "DE0007236101",   # Siemens AG
    "VOW3.DE": "DE0007664039",  # Volkswagen AG Vz.
}


def _yahoo_entry(name, symbol, mic, exchange, currency, isin=None):
    return {
        "name": name,
        "symbol": symbol,
        "isin": isin or DAX_ISINS.get(symbol.upper()),
        "mic": mic,
        "exchange": exchange,
        "source": "yahoo",
        "currency": currency,
        "url": f"https://finance.yahoo.com/quote/{symbol}/",
    }


DEFAULT_INSTRUMENTS = [
    # 20 largest US stocks (NYSE / NASDAQ)
    _yahoo_entry("Apple Inc.", "AAPL", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Microsoft Corp.", "MSFT", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("NVIDIA Corp.", "NVDA", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Amazon.com Inc.", "AMZN", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Alphabet Inc.", "GOOGL", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Meta Platforms Inc.", "META", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Broadcom Inc.", "AVGO", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Tesla Inc.", "TSLA", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Berkshire Hathaway Inc.", "BRK-B", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Eli Lilly and Co.", "LLY", "XNYS", "NYSE", "USD"),
    _yahoo_entry("JPMorgan Chase & Co.", "JPM", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Walmart Inc.", "WMT", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Visa Inc.", "V", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Exxon Mobil Corp.", "XOM", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Mastercard Inc.", "MA", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Oracle Corp.", "ORCL", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Costco Wholesale Corp.", "COST", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Home Depot Inc.", "HD", "XNYS", "NYSE", "USD"),
    _yahoo_entry("Netflix Inc.", "NFLX", "XNAS", "NASDAQ", "USD"),
    _yahoo_entry("Johnson & Johnson", "JNJ", "XNYS", "NYSE", "USD"),
    # 9 largest Warsaw Stock Exchange (GPW) stocks
    _yahoo_entry("PKO Bank Polski", "PKO.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("ORLEN S.A.", "PKN.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("Bank Pekao S.A.", "PEO.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("PZU S.A.", "PZU.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("KGHM Polska Miedź", "KGH.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("LPP S.A.", "LPP.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("Dino Polska S.A.", "DNP.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("Allegro.eu S.A.", "ALE.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("CD PROJEKT S.A.", "CDR.WA", "XWAR", "GPW", "PLN"),
    # 20 largest German DAX 40 stocks (XETRA + native Deutsche Börse ISINs)
    _yahoo_entry("SAP SE", "SAP.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["SAP.DE"]),
    _yahoo_entry("Siemens AG", "SIE.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["SIE.DE"]),
    _yahoo_entry("Allianz SE", "ALV.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["ALV.DE"]),
    _yahoo_entry("Deutsche Telekom AG", "DTE.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["DTE.DE"]),
    _yahoo_entry("Airbus SE", "AIR.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["AIR.DE"]),
    _yahoo_entry("Mercedes-Benz Group AG", "MBG.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["MBG.DE"]),
    _yahoo_entry("BMW AG", "BMW.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["BMW.DE"]),
    _yahoo_entry("Volkswagen AG Vz.", "VOW3.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["VOW3.DE"]),
    _yahoo_entry("Munich Re", "MUV2.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["MUV2.DE"]),
    _yahoo_entry("Deutsche Börse AG", "DB1.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["DB1.DE"]),
    _yahoo_entry("BASF SE", "BAS.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["BAS.DE"]),
    _yahoo_entry("Bayer AG", "BAYN.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["BAYN.DE"]),
    _yahoo_entry("Infineon Technologies AG", "IFX.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["IFX.DE"]),
    _yahoo_entry("adidas AG", "ADS.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["ADS.DE"]),
    _yahoo_entry("DHL Group", "DHL.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["DHL.DE"]),
    _yahoo_entry("E.ON SE", "EOAN.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["EOAN.DE"]),
    _yahoo_entry("RWE AG", "RWE.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["RWE.DE"]),
    _yahoo_entry("Rheinmetall AG", "RHM.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["RHM.DE"]),
    _yahoo_entry("Merck KGaA", "MRK.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["MRK.DE"]),
    _yahoo_entry("Beiersdorf AG", "BEI.DE", "XETR", "XETRA", "EUR", isin=DAX_ISINS["BEI.DE"]),
    # 3 Major Crypto (24/7 UTC)
    _yahoo_entry("Bitcoin", "BTC-USD", "CRYPTO", "CRYPTO", "USD"),
    _yahoo_entry("Ethereum", "ETH-USD", "CRYPTO", "CRYPTO", "USD"),
    _yahoo_entry("Solana", "SOL-USD", "CRYPTO", "CRYPTO", "USD"),
    # Commodities (Gold & Crude Oil Futures)
    _yahoo_entry("Gold Futures", "GC=F", "COMEX", "CMX", "USD"),
    _yahoo_entry("WTI Crude Oil", "CL=F", "NYMEX", "NYM", "USD"),
    _yahoo_entry("Brent Crude Oil", "BZ=F", "NYMEX", "NYM", "USD"),
    # Global Showcase: Asia, Saudi Arabia, China & Biotech ETF
    _yahoo_entry("Toyota Motor Corp.", "7203.T", "XTKS", "TSE", "JPY"),
    _yahoo_entry("Samsung Electronics", "005930.KS", "XKRX", "KRX", "KRW"),
    _yahoo_entry("Saudi Aramco", "2222.SR", "XSAU", "TADAWUL", "SAR"),
    _yahoo_entry("Tencent Holdings", "0700.HK", "XHKG", "HKEX", "HKD"),
    _yahoo_entry("iShares Biotechnology ETF", "IBB", "XNAS", "NASDAQ", "USD"),
]


engine = create_engine(database_url(), pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def _ensure_column(conn, table, column_name, ddl):
    result = conn.execute(
        text(
            "SELECT COUNT(*) FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = :t AND column_name = :c"
        ),
        {"t": table, "c": column_name},
    ).scalar()
    if not result:
        conn.execute(text(f"ALTER TABLE `{table}` ADD COLUMN {ddl}"))


def init_database(seed_defaults=True):
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        _ensure_column(conn, "instruments", "isin", "isin VARCHAR(20) NULL")
        _ensure_column(conn, "instruments", "exchange", "exchange VARCHAR(40) NULL")
        _ensure_column(conn, "instruments", "url", "url VARCHAR(500) NULL")
        _ensure_column(conn, "instruments", "main_view", "main_view TINYINT NOT NULL DEFAULT 1")
        _ensure_column(conn, "instruments", "is_default", "is_default TINYINT NOT NULL DEFAULT 0")
        _ensure_column(conn, "instruments", "pinned", "pinned TINYINT NOT NULL DEFAULT 0")
        _ensure_column(conn, "instruments", "sort_order", "sort_order INT NOT NULL DEFAULT 0")
        _ensure_column(conn, "instruments", "last_ingest_at", "last_ingest_at DATETIME NULL")
        _ensure_column(conn, "instruments", "created_at", "created_at DATETIME NULL")
        _ensure_column(conn, "instruments", "updated_at", "updated_at DATETIME NULL")
        _ensure_column(conn, "instruments", "deleted_at", "deleted_at DATETIME NULL")

        _ensure_column(conn, "candles", "candle_uid", "candle_uid VARCHAR(100) NULL")
        _ensure_column(conn, "candles", "ingest_origin", "ingest_origin VARCHAR(30) NULL DEFAULT 'pull'")
        _ensure_column(conn, "investor_profiles", "prefs_json", "prefs_json TEXT NULL")

        now = utc_now_naive()
        conn.execute(text("UPDATE instruments SET main_view = 1 WHERE main_view IS NULL"))
        conn.execute(text("UPDATE instruments SET is_default = 0 WHERE is_default IS NULL"))
        conn.execute(text("UPDATE instruments SET currency = NULL WHERE currency = ''"))
        conn.execute(text("UPDATE instruments SET created_at = :now WHERE created_at IS NULL"), {"now": now})
        conn.execute(text("UPDATE instruments SET updated_at = created_at WHERE updated_at IS NULL"))
        conn.execute(text("UPDATE candles SET ingest_origin = 'pull' WHERE ingest_origin IS NULL"))

        # Mark all pre-existing starter entries with is_default = 1
        for item in DEFAULT_INSTRUMENTS:
            conn.execute(
                text(
                    "UPDATE instruments SET is_default = 1 "
                    "WHERE source = :src AND symbol = :sym AND (mic = :mic OR (:mic IS NULL AND mic IS NULL))"
                ),
                {"src": item["source"], "sym": item["symbol"], "mic": item["mic"]},
            )

        # Backfill verified DAX ISINs on any existing .DE instruments missing an ISIN
        for sym, isin_code in DAX_ISINS.items():
            conn.execute(
                text(
                    "UPDATE instruments SET isin = :isin "
                    "WHERE UPPER(symbol) = :sym AND (isin IS NULL OR isin = '')"
                ),
                {"isin": isin_code, "sym": sym.upper()},
            )

    # Backfill candle_uid for any existing candles created before this migration
    backfill_missing_candle_uids()

    if seed_defaults:
        seed_default_instruments()
    seed_investor_profiles()


def seed_investor_profiles():
    db = SessionLocal()
    try:
        now = utc_now_naive()
        master_pin = os.getenv("MASTER_PIN", "1234").strip() or "1234"
        for slot in range(1, 11):
            existing = db.query(InvestorProfile).filter(InvestorProfile.slot_no == slot).first()
            if not existing:
                db.add(
                    InvestorProfile(
                        slot_no=slot,
                        display_name="Master" if slot == 1 else f"Investor {slot}",
                        email=None,
                        is_master=1 if slot == 1 else 0,
                        pin_hash=hash_pin(master_pin) if slot == 1 else None,
                        edu_ack=0,
                        updated_at=now,
                    )
                )
        db.commit()
    finally:
        db.close()


def backfill_missing_candle_uids():
    db = SessionLocal()
    try:
        missing = db.query(Candle).filter(Candle.candle_uid.is_(None)).all()
        if not missing:
            return 0
        inst_map = {i.id: i for i in db.query(Instrument).all()}
        for c in missing:
            inst = inst_map.get(c.instrument_id)
            venue = (inst.mic or inst.exchange or c.source) if inst else c.source
            c.candle_uid = make_candle_uid(c.bucket_start, venue, c.symbol, c.timeframe)
        db.commit()
        return len(missing)
    finally:
        db.close()


def apply_retention_policy():
    """Delete old candles exceeding configured retention days (0 = keep forever)."""
    policies = (
        ("1m", RETENTION_DAYS_1M),
        ("5m", RETENTION_DAYS_5M),
        ("15m", RETENTION_DAYS_15M),
        ("1h", RETENTION_DAYS_1H),
    )
    now = utc_now_naive()
    deleted_total = 0
    db = SessionLocal()
    try:
        for tf, days in policies:
            if days and days > 0:
                cutoff = now - timedelta(days=days)
                cnt = (
                    db.query(Candle)
                    .filter(Candle.timeframe == tf, Candle.bucket_start < cutoff)
                    .delete(synchronize_session=False)
                )
                deleted_total += cnt or 0
        if deleted_total > 0:
            db.commit()
        return deleted_total
    finally:
        db.close()


def restore_default_instruments(db, reactivate=True):
    """Ensure all DEFAULT_INSTRUMENTS exist with is_default=1. If reactivate=True, also restore active=1, main_view=1, deleted_at=None."""
    now = utc_now_naive()
    existing_all = db.query(Instrument).all()
    max_order = max((int(r.sort_order or 0) for r in existing_all), default=0)
    created = 0
    reactivated = 0
    for item in DEFAULT_INSTRUMENTS:
        existing = db.query(Instrument).filter(
            Instrument.source == item["source"],
            Instrument.symbol == item["symbol"],
            Instrument.mic == item["mic"],
        ).first()
        if not existing:
            max_order += 1
            db.add(
                Instrument(
                    **item,
                    active=1,
                    main_view=1,
                    is_default=1,
                    sort_order=max_order,
                    created_at=now,
                    updated_at=now,
                )
            )
            created += 1
        else:
            changed = False
            if not existing.is_default:
                existing.is_default = 1
                changed = True
            if reactivate:
                if existing.active != 1 or existing.main_view != 1 or existing.deleted_at is not None:
                    existing.active = 1
                    existing.main_view = 1
                    existing.deleted_at = None
                    changed = True
                    reactivated += 1
            if changed:
                existing.updated_at = now
    # Also ensure any remaining is_default=1 rows (e.g. edited url) are reactivated when requested
    if reactivate:
        for row in db.query(Instrument).filter(Instrument.is_default == 1).all():
            if row.active != 1 or row.main_view != 1 or row.deleted_at is not None:
                row.active = 1
                row.main_view = 1
                row.deleted_at = None
                row.updated_at = now
                reactivated += 1
    db.commit()
    return {"created": created, "reactivated": reactivated}


def seed_default_instruments():
    db = SessionLocal()
    try:
        restore_default_instruments(db, reactivate=False)
        # Ensure any pre-existing rows with sort_order == 0 get deterministic order
        zeros = db.query(Instrument).filter(Instrument.sort_order == 0).order_by(Instrument.name.asc()).all()
        if zeros:
            current_max = max((r.sort_order or 0) for r in db.query(Instrument).all()) if zeros else 0
            for i, inst in enumerate(zeros, start=current_max + 1):
                inst.sort_order = i
            db.commit()
    finally:
        db.close()


def wipe_all_data_and_reseed():
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for table in ("candles", "logs", "quotes", "instruments"):
            exists = conn.execute(
                text(
                    "SELECT COUNT(*) FROM information_schema.tables "
                    "WHERE table_schema = DATABASE() AND table_name = :t"
                ),
                {"t": table},
            ).scalar()
            if exists:
                conn.execute(text(f"TRUNCATE TABLE `{table}`"))

        for legacy_db in LEGACY_SOURCE_DBS:
            exists = conn.execute(
                text(
                    "SELECT COUNT(*) FROM information_schema.tables "
                    "WHERE table_schema = :d AND table_name = 'quotes'"
                ),
                {"d": legacy_db},
            ).scalar()
            if exists:
                conn.execute(text(f"TRUNCATE TABLE `{legacy_db}`.`quotes`"))

    init_database(seed_defaults=True)
