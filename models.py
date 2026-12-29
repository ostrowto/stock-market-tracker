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


def _yahoo_entry(name, symbol, mic, exchange, currency):
    return {
        "name": name,
        "symbol": symbol,
        "isin": None,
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
    # 10 largest Warsaw Stock Exchange (GPW) stocks
    _yahoo_entry("PKO Bank Polski", "PKO.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("ORLEN S.A.", "PKN.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("Bank Pekao S.A.", "PEO.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("PZU S.A.", "PZU.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("Santander Bank Polska", "SPL.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("KGHM Polska Miedź", "KGH.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("LPP S.A.", "LPP.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("Dino Polska S.A.", "DNP.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("Allegro.eu S.A.", "ALE.WA", "XWAR", "GPW", "PLN"),
    _yahoo_entry("CD PROJEKT S.A.", "CDR.WA", "XWAR", "GPW", "PLN"),
    # 20 largest German DAX 40 stocks (XETRA)
    _yahoo_entry("SAP SE", "SAP.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Siemens AG", "SIE.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Allianz SE", "ALV.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Deutsche Telekom AG", "DTE.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Airbus SE", "AIR.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Mercedes-Benz Group AG", "MBG.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("BMW AG", "BMW.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Volkswagen AG Vz.", "VOW3.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Munich Re", "MUV2.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Deutsche Börse AG", "DB1.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("BASF SE", "BAS.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Bayer AG", "BAYN.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Infineon Technologies AG", "IFX.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("adidas AG", "ADS.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("DHL Group", "DHL.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("E.ON SE", "EOAN.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("RWE AG", "RWE.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Rheinmetall AG", "RHM.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Merck KGaA", "MRK.DE", "XETR", "XETRA", "EUR"),
    _yahoo_entry("Beiersdorf AG", "BEI.DE", "XETR", "XETRA", "EUR"),
    # 3 Major Crypto (24/7 UTC)
    _yahoo_entry("Bitcoin", "BTC-USD", "CRYPTO", "CRYPTO", "USD"),
    _yahoo_entry("Ethereum", "ETH-USD", "CRYPTO", "CRYPTO", "USD"),
    _yahoo_entry("Solana", "SOL-USD", "CRYPTO", "CRYPTO", "USD"),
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
        _ensure_column(conn, "instruments", "pinned", "pinned TINYINT NOT NULL DEFAULT 0")
        _ensure_column(conn, "instruments", "sort_order", "sort_order INT NOT NULL DEFAULT 0")
        _ensure_column(conn, "instruments", "last_ingest_at", "last_ingest_at DATETIME NULL")
        _ensure_column(conn, "instruments", "created_at", "created_at DATETIME NULL")
        _ensure_column(conn, "instruments", "updated_at", "updated_at DATETIME NULL")
        _ensure_column(conn, "instruments", "deleted_at", "deleted_at DATETIME NULL")

        _ensure_column(conn, "candles", "candle_uid", "candle_uid VARCHAR(100) NULL")
        _ensure_column(conn, "candles", "ingest_origin", "ingest_origin VARCHAR(30) NULL DEFAULT 'pull'")

        now = utc_now_naive()
        conn.execute(text("UPDATE instruments SET main_view = 1 WHERE main_view IS NULL"))
        conn.execute(text("UPDATE instruments SET currency = NULL WHERE currency = ''"))
        conn.execute(text("UPDATE instruments SET created_at = :now WHERE created_at IS NULL"), {"now": now})
        conn.execute(text("UPDATE instruments SET updated_at = created_at WHERE updated_at IS NULL"))
        conn.execute(text("UPDATE candles SET ingest_origin = 'pull' WHERE ingest_origin IS NULL"))

    # Backfill candle_uid for any existing candles created before this migration
    backfill_missing_candle_uids()

    if seed_defaults:
        seed_default_instruments()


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


def seed_default_instruments():
    db = SessionLocal()
    try:
        now = utc_now_naive()
        max_order = db.query(Instrument).count()
        for idx, item in enumerate(DEFAULT_INSTRUMENTS):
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
                        sort_order=max_order,
                        created_at=now,
                        updated_at=now,
                    )
                )
        db.commit()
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
