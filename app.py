import os
import re
import threading
import time
import uuid
from collections import deque
from email.utils import parsedate_to_datetime
import urllib.request
import urllib.parse
import html
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote_plus

from flask import Flask, jsonify, render_template, request, redirect
from sqlalchemy import Column, DateTime, Float, Integer, String, Text, create_engine, text, func
from sqlalchemy.orm import declarative_base, sessionmaker


def load_env_file():
    env_path = Path(__file__).with_name(".env")
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


load_env_file()
HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
PORT = os.getenv("MYSQL_PORT", "3306")
USER = os.getenv("MYSQL_USER", "stock_tracker")
PASSWORD = os.getenv("MYSQL_PASSWORD", "")
REFRESH_SECONDS = int(os.getenv("REFRESH_SECONDS", "300"))


def database_url(database):
    return (
        f"mysql+pymysql://{quote_plus(USER)}:{quote_plus(PASSWORD)}"
        f"@{HOST}:{PORT}/{quote_plus(database)}"
    )


TrackerBase = declarative_base()
QuoteBase = declarative_base()


class Instrument(TrackerBase):
    __tablename__ = "instruments"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    symbol = Column(String(50), nullable=False)
    url = Column(String(500))
    mic = Column(String(20))
    source = Column(String(50), nullable=False)
    currency = Column(String(10), default="EUR")
    active = Column(Integer, default=1)
    main_view = Column(Integer, default=1)
    created_at = Column(DateTime)
    updated_at = Column(DateTime)
    deleted_at = Column(DateTime)


class Quote(QuoteBase):
    __tablename__ = "quotes"

    id = Column(Integer, primary_key=True)
    instrument_id = Column(Integer, nullable=False)
    source = Column(String(50), nullable=False)
    symbol = Column(String(50), nullable=False)
    mic = Column(String(20))
    last_price = Column(Float)
    bid = Column(Float)
    ask = Column(Float)
    open_price = Column(Float)
    previous_close = Column(Float)
    day_low = Column(Float)
    day_high = Column(Float)
    change_amount = Column(Float)
    change_pct = Column(Float)
    bid_pct = Column(Float)
    ask_pct = Column(Float)
    spread_amount = Column(Float)
    spread_pct = Column(Float)
    direction_code = Column(Integer)
    venue_status = Column(String(100))
    index_name = Column(String(50))
    index_value = Column(Float)
    index_change_pct = Column(Float)
    currency = Column(String(10))
    source_timestamp = Column(DateTime)
    google_reference_at = Column(DateTime)
    fetched_at = Column(DateTime, nullable=False)
    status = Column(String(30), nullable=False)
    raw_text = Column(Text)


class Log(TrackerBase):
    __tablename__ = "logs"

    id = Column(Integer, primary_key=True)
    log_no_day = Column(Integer, nullable=False)
    occurred_at = Column(DateTime, nullable=False)
    session_id = Column(String(80), nullable=False)
    source = Column(String(50), nullable=False)
    description = Column(Text, nullable=False)
    info = Column(Text)
    status = Column(String(20), nullable=False)
    tone = Column(String(20), default="neutral")


app = Flask(__name__)

tracker_engine = create_engine(database_url("stock_tracker"), pool_pre_ping=True)
source_engines = {
    "XETR": create_engine(database_url("stock_xetra"), pool_pre_ping=True),
    "XFRA": create_engine(database_url("stock_frankfurt"), pool_pre_ping=True),
    "YAHOO": create_engine(database_url("stock_yahoo"), pool_pre_ping=True),
    "TRADINGVIEW": create_engine(database_url("stock_tradingview"), pool_pre_ping=True),
}
TrackerSession = sessionmaker(bind=tracker_engine)
source_sessions = {name: sessionmaker(bind=engine) for name, engine in source_engines.items()}

refresh_requested = threading.Event()
collector_status = {"state": "starting", "message": "Uruchamianie"}
collector_logs = deque(maxlen=6)
session_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
session_log_dir = Path(__file__).with_name("logs") / datetime.now().strftime("%Y-%m-%d")
session_log_dir.mkdir(parents=True, exist_ok=True)
session_log_file = session_log_dir / f"{session_id}.txt"
google_reference_cache = {
    "value": None,
    "fetched_at": None,
    "last_full_hour": None,
}


def add_log(source, message, status="OK", tone=None):
    now = datetime.now(timezone.utc).astimezone()
    timestamp = now.strftime("%H:%M:%S")
    db = TrackerSession()
    try:
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_start_naive = day_start.replace(tzinfo=None)
        log_no = db.query(Log).filter(Log.occurred_at >= day_start_naive).count() + 1
        entry = Log(
            log_no_day=log_no,
            occurred_at=now.replace(tzinfo=None),
            session_id=session_id,
            source=source,
            description=message,
            info=None,
            status=status,
            tone=tone or ("error" if status == "ERROR" else "ok"),
        )
        db.add(entry)
        db.commit()
        log_id = entry.id
    except Exception:
        db.rollback()
        log_id = None
        log_no = 0
    finally:
        db.close()
    collector_logs.appendleft({
        "id": log_id,
        "log_no": log_no,
        "time": timestamp,
        "date": now.strftime("%Y-%m-%d"),
        "source": source,
        "message": message,
        "status": status,
        "tone": tone or ("error" if status == "ERROR" else "ok"),
    })
    try:
        with session_log_file.open("a", encoding="utf-8") as output:
            output.write(f"{now.strftime('%Y-%m-%d %H:%M:%S')} | #{log_no} | {source} | {message} | {status}\n")
    except Exception:
        pass


def google_time():
    request = urllib.request.Request("https://www.google.com/", method="HEAD")
    with urllib.request.urlopen(request, timeout=5) as response:
        date_header = response.headers.get("Date")
    if not date_header:
        raise RuntimeError("Google nie zwróciło nagłówka Date.")
    google_datetime = parsedate_to_datetime(date_header)
    local_datetime = datetime.now(timezone.utc)
    offset_seconds = (local_datetime - google_datetime).total_seconds()
    return {
        "google": google_datetime.astimezone().isoformat(),
        "local": local_datetime.astimezone().isoformat(),
        "offset_seconds": round(offset_seconds, 3),
    }


def refresh_google_reference(force=False):
    now = datetime.now(timezone.utc)
    cached_at = google_reference_cache["fetched_at"]
    if not force and cached_at:
        cache_age = now - cached_at
        full_hour_due = (
            now.minute == 0
            and google_reference_cache["last_full_hour"] != (now.date().isoformat(), now.hour)
        )
        if cache_age < timedelta(minutes=15) and not full_hour_due:
            return google_reference_cache["value"]

    try:
        result = google_time()
    except Exception:
        google_reference_cache["fetched_at"] = now
        google_reference_cache["value"] = None
        raise
    google_reference_cache["value"] = datetime.fromisoformat(
        result["google"]
    ).astimezone(timezone.utc).replace(tzinfo=None)
    google_reference_cache["fetched_at"] = now
    if now.minute == 0:
        google_reference_cache["last_full_hour"] = (now.date().isoformat(), now.hour)
    add_log("Google", f"Odświeżono referencyjny czas (offset {result['offset_seconds']} s)", "OK")
    return google_reference_cache["value"]


def parse_number(value):
    if not value:
        return None
    value = value.strip()
    if "," in value and "." in value:
        if value.rfind(",") < value.rfind("."):
            value = value.replace(",", "")
        else:
            value = value.replace(".", "").replace(",", ".")
    elif "," in value:
        value = value.replace(",", ".")
    return float(value)


def parse_deutsche_borse(body):
    last = re.search(r"Last price\s+([0-9][0-9.,]*)", body)
    bid_ask = re.search(
        r"Bid\s+Ask\s+([0-9][0-9.,]*)(?:\s+for\s+\d+\s+units)?\s+([0-9][0-9.,]*)",
        body,
    )
    if not bid_ask:
        bid_ask = re.search(
            r"Bid\s+Ask\s+.*?([0-9][0-9.,]*)\s+.*?([0-9][0-9.,]*)",
            body,
            re.S,
        )
    if not last:
        raise RuntimeError("Nie znaleziono Last price w renderowanym DOM")
    previous_match = re.search(r"Closing price prev(?:ious)? trading day\s+([0-9][0-9.,]*)", body, re.I)
    day_range_match = re.search(r"Day range\s+([0-9][0-9.,]*)\s*/\s*([0-9][0-9.,]*)", body, re.I)
    dax_match = re.search(r"\bDAX\b\s+([0-9][0-9.,]*)\s+([+-]?[0-9][0-9.,]*)%", body)
    return {
        "last_price": parse_number(last.group(1)),
        "bid": parse_number(bid_ask.group(1)) if bid_ask else None,
        "ask": parse_number(bid_ask.group(2)) if bid_ask else None,
        "open_price": None,
        "previous_close": parse_number(previous_match.group(1)) if previous_match else None,
        "day_low": parse_number(day_range_match.group(1)) if day_range_match else None,
        "day_high": parse_number(day_range_match.group(2)) if day_range_match else None,
        "index_name": "DAX" if dax_match else None,
        "index_value": parse_number(dax_match.group(1)) if dax_match else None,
        "index_change_pct": parse_number(dax_match.group(2)) if dax_match else None,
        "currency": "EUR",
        "source_timestamp": datetime.now(timezone.utc).replace(tzinfo=None),
        "raw_text": body[:10_000],
    }


def store_quote(database_key, instrument, data=None, error=None):
    db = source_sessions[database_key]()
    try:
        previous = db.query(Quote).filter(
            Quote.instrument_id == instrument.id,
            Quote.status == "ok",
        ).order_by(Quote.id.desc()).first()
        tone = "ok"
        if data and previous and previous.last_price is not None and data.get("last_price") is not None:
            if float(data["last_price"]) > float(previous.last_price):
                tone = "up"
            elif float(data["last_price"]) < float(previous.last_price):
                tone = "down"
        last_price = data.get("last_price") if data else None
        previous_close = data.get("previous_close") if data else None
        bid = data.get("bid") if data else None
        ask = data.get("ask") if data else None
        change_amount = (last_price - previous_close) if last_price is not None and previous_close is not None else None
        change_pct = ((change_amount / previous_close) * 100) if change_amount is not None and previous_close else None
        bid_pct = ((bid - previous_close) / previous_close * 100) if bid is not None and previous_close else None
        ask_pct = ((ask - previous_close) / previous_close * 100) if ask is not None and previous_close else None
        spread_amount = (ask - bid) if ask is not None and bid is not None else None
        spread_pct = ((spread_amount / bid) * 100) if spread_amount is not None and bid else None
        quote = Quote(
            instrument_id=instrument.id,
            source=instrument.source,
            symbol=instrument.symbol,
            mic=instrument.mic,
            last_price=last_price,
            bid=bid,
            ask=ask,
            open_price=data.get("open_price") if data else None,
            previous_close=previous_close,
            day_low=data.get("day_low") if data else None,
            day_high=data.get("day_high") if data else None,
            change_amount=change_amount,
            change_pct=change_pct,
            bid_pct=bid_pct,
            ask_pct=ask_pct,
            spread_amount=spread_amount,
            spread_pct=spread_pct,
            direction_code=(2 if tone == "up" else 1 if tone == "down" else 0) if data else None,
            venue_status=("Xetra" if instrument.mic == "XETR" else "Frankfurt" if instrument.mic == "XFRA" else "Yahoo" if instrument.source == "yahoo" else "TradingView"),
            index_name=data.get("index_name") if data else None,
            index_value=data.get("index_value") if data else None,
            index_change_pct=data.get("index_change_pct") if data else None,
            currency=(data.get("currency") if data else None) or (None if instrument.source == "yahoo" else instrument.currency),
            source_timestamp=data.get("source_timestamp") if data else None,
            google_reference_at=google_reference_cache["value"],
            fetched_at=datetime.utcnow(),
            status="ok" if data else "error",
            raw_text=(data.get("raw_text") if data else None) or error,
        )
        db.add(quote)
        db.commit()
        return tone
    finally:
        db.close()


def init_database():
    TrackerBase.metadata.create_all(tracker_engine)
    with tracker_engine.begin() as connection:
        try:
            connection.execute(text(
                "ALTER TABLE instruments ADD COLUMN IF NOT EXISTS main_view TINYINT NOT NULL DEFAULT 1"
            ))
            connection.execute(text(
                "ALTER TABLE instruments ADD COLUMN IF NOT EXISTS url VARCHAR(500) NULL"
            ))
            for column in (
                "created_at DATETIME NULL",
                "updated_at DATETIME NULL",
                "deleted_at DATETIME NULL",
            ):
                connection.execute(text(
                    f"ALTER TABLE instruments ADD COLUMN IF NOT EXISTS {column}"
                ))
        except Exception:
            pass
    with tracker_engine.begin() as connection:
        connection.execute(text(
            "UPDATE instruments SET main_view = 1 WHERE main_view IS NULL"
        ))
        connection.execute(text(
            "UPDATE instruments SET created_at = NOW(), updated_at = NOW() "
            "WHERE created_at IS NULL"
        ))
        connection.execute(text(
            "UPDATE instruments SET updated_at = created_at "
            "WHERE updated_at IS NULL"
        ))
        connection.execute(text(
            "UPDATE instruments SET deleted_at = NOW(), updated_at = NOW() "
            "WHERE active = 0 AND deleted_at IS NULL"
        ))
    TrackerBase.metadata.create_all(tracker_engine)
    for engine in source_engines.values():
        QuoteBase.metadata.create_all(engine)
        try:
            with engine.begin() as connection:
                connection.execute(text(
                    "ALTER TABLE quotes ADD COLUMN IF NOT EXISTS google_reference_at DATETIME NULL"
                ))
                for column in (
                    "open_price DOUBLE NULL",
                    "previous_close DOUBLE NULL",
                    "change_amount DOUBLE NULL",
                    "change_pct DOUBLE NULL",
                    "bid_pct DOUBLE NULL",
                    "ask_pct DOUBLE NULL",
                    "spread_amount DOUBLE NULL",
                    "spread_pct DOUBLE NULL",
                    "direction_code TINYINT NULL",
                    "venue_status VARCHAR(100) NULL",
                    "day_low DOUBLE NULL",
                    "day_high DOUBLE NULL",
                    "index_name VARCHAR(50) NULL",
                    "index_value DOUBLE NULL",
                    "index_change_pct DOUBLE NULL",
                ):
                    connection.execute(text(
                        f"ALTER TABLE quotes ADD COLUMN IF NOT EXISTS {column}"
                    ))
        except Exception:
            pass
    db = TrackerSession()
    try:
        defaults = [
            Instrument(name="Rheinmetall Xetra", symbol="RHM", url="https://live.deutsche-boerse.com/equity/rheinmetall-ag?mic=XETR", mic="XETR", source="deutsche_boerse", currency="EUR"),
            Instrument(name="Rheinmetall Frankfurt", symbol="RHM", url="https://live.deutsche-boerse.com/equity/rheinmetall-ag?mic=XFRA", mic="XFRA", source="deutsche_boerse", currency="EUR"),
            Instrument(name="Rheinmetall Yahoo Xetra", symbol="RHM.DE", url="https://finance.yahoo.com/quote/RHM.DE/", source="yahoo", currency="EUR"),
            Instrument(name="Rheinmetall TradingView Xetra", symbol="XETR:RHM", url="https://pl.tradingview.com/symbols/XETR-RHM/", mic="XETR", source="tradingview", currency="EUR"),
        ]
        for instrument in defaults:
            exists = db.query(Instrument).filter(
                Instrument.source == instrument.source,
                Instrument.symbol == instrument.symbol,
            ).first()
            if not exists:
                db.add(instrument)
        db.flush()
        for instrument in db.query(Instrument).filter(Instrument.url.is_(None)).all():
            if instrument.source == "deutsche_boerse" and instrument.mic:
                instrument.url = f"https://live.deutsche-boerse.com/equity/rheinmetall-ag?mic={instrument.mic}"
            elif instrument.source == "yahoo":
                instrument.url = f"https://finance.yahoo.com/quote/{instrument.symbol}/"
            elif instrument.source == "tradingview":
                instrument.url = f"https://pl.tradingview.com/symbols/{instrument.symbol.replace(':','-')}/"
        db.commit()
    finally:
        db.close()


def instrument_from_url(raw_url, name=None):
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path

    if "live.deutsche-boerse.com" in host and "/equity/" in path:
        mic = (parse_qs(parsed.query).get("mic") or [""])[0].upper()
        if mic not in ("XETR", "XFRA"):
            raise ValueError("Link Deutsche Börse musi zawierać mic=XETR lub mic=XFRA.")
        slug = path.rstrip("/").split("/")[-1]
        symbol = (parse_qs(parsed.query).get("symbol") or [""])[0].upper()
        if not symbol:
            symbol = slug
        return {
            "name": name or slug.replace("-", " ").title(),
            "symbol": symbol,
            "mic": mic,
            "source": "deutsche_boerse",
            "currency": "EUR",
        }

    if "finance.yahoo.com" in host and "/quote/" in path:
        symbol = path.rstrip("/").split("/")[-1].upper()
        if not symbol:
            raise ValueError("Nie znaleziono symbolu w linku Yahoo.")
        return {
            "name": name or symbol,
            "symbol": symbol,
            "mic": None,
            "source": "yahoo",
            "currency": "EUR",
        }

    if "tradingview.com" in host and "/symbols/" in path:
        raw_symbol = path.rstrip("/").split("/")[-1].upper()
        if ":" in raw_symbol:
            symbol = raw_symbol
        elif "-" in raw_symbol:
            exchange, ticker = raw_symbol.split("-", 1)
            symbol = f"{exchange}:{ticker}"
        else:
            raise ValueError("Link TradingView musi zawierać symbol typu XETR:RHM.")
        exchange, ticker = symbol.split(":", 1)
        mic = "XETR" if exchange.upper() in ("XETR", "XETRA") else exchange.upper()
        return {
            "name": name or ticker,
            "symbol": symbol,
            "mic": mic,
            "source": "tradingview",
            "currency": "EUR",
        }

    raise ValueError("Nieobsługiwane źródło. Wklej link Xetra, Frankfurt, Yahoo lub TradingView.")


def resolved_source_name(raw_url, source, symbol, fallback_name):
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp("http://127.0.0.1:9222")
            if source == "yahoo":
                page = next((p for p in browser.contexts[0].pages if
                             "finance.yahoo.com" in p.url and f"/QUOTE/{symbol.upper()}" in p.url.upper()), None)
            elif source == "tradingview":
                page = next((p for p in browser.contexts[0].pages if "tradingview.com/symbols/" in p.url), None)
            else:
                page = next((p for p in browser.contexts[0].pages if raw_url.rstrip("/") in p.url.rstrip("/")), None)
            if page:
                title = page.title().strip()
                if source == "yahoo" and title:
                    return title.split(" (", 1)[0].strip()
                if source == "tradingview" and title:
                    return title.split(" Cena", 1)[0].strip()
                if source == "deutsche_boerse" and title:
                    name = title.split(" Equity", 1)[0].split(" Aktien", 1)[0].strip()
                    if name:
                        return name
    except Exception:
        pass
    return fallback_name


def open_source_tab(url):
    try:
        request = urllib.request.Request(
            "http://127.0.0.1:9222/json/new?" + urllib.parse.quote(url, safe=":/?=&"),
            method="PUT",
        )
        with urllib.request.urlopen(request, timeout=3):
            pass
    except Exception:
        pass


def metadata_preview(raw_url):
    data = instrument_from_url(raw_url)
    title = None
    name = data["name"]
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp("http://127.0.0.1:9222")
            matching = [
                page for page in browser.contexts[0].pages
                if raw_url.rstrip("/") in page.url.rstrip("/")
            ]
            if not matching:
                open_source_tab(raw_url)
                time.sleep(2)
                matching = [
                    page for page in browser.contexts[0].pages
                    if raw_url.rstrip("/") in page.url.rstrip("/")
                ]
            if matching:
                title = matching[0].title()
                body = matching[0].locator("body").inner_text(timeout=5000)
                if data["source"] == "yahoo" and title:
                    name = title.split(" (", 1)[0].strip()
                elif data["source"] == "tradingview" and title:
                    name = title.split(" Cena", 1)[0].strip()
                elif data["source"] == "deutsche_boerse":
                    match = re.search(r"^([^\n]{2,80})", body)
                    if match:
                        name = match.group(1).strip()
    except Exception:
        pass
    if not title:
        try:
            request = urllib.request.Request(
                raw_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                page_html = response.read(300_000).decode("utf-8", errors="replace")
            match = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.I | re.S)
            if match:
                title = html.unescape(re.sub(r"<[^>]+>", "", match.group(1))).strip()
                if data["source"] == "yahoo" and title:
                    name = title.split(" (", 1)[0].strip()
                elif data["source"] == "tradingview" and title:
                    name = title.split(" Cena", 1)[0].strip()
        except Exception:
            pass
    data["name"] = name
    data["title"] = title
    data["url"] = raw_url
    return data


def collector_thread():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        while True:
            browser = None
            collector_status.update(state="starting", message="Oczekuję na Chrome/CDP")
            try:
                browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:9222")
                collector_status.update(state="ready", message="Połączono z Chrome; brak przeładowań")
                add_log("Chrome", "Połączono z CDP 9222.", "OK")
            except Exception as exc:
                collector_status.update(state="error", message=f"Brak Chrome/CDP: {exc}")
                add_log("Chrome", f"Brak CDP 9222: {exc}", "ERROR")
                time.sleep(10)
                continue

            while True:
                try:
                    refresh_google_reference(force=False)
                except Exception as exc:
                    add_log("Google", f"Nie pobrano referencyjnego czasu: {exc}", "ERROR")
                try:
                    pages = browser.contexts[0].pages
                except Exception as exc:
                    collector_status.update(state="error", message=f"Utracono połączenie CDP: {exc}")
                    add_log("Chrome", f"Utracono połączenie CDP: {exc}", "ERROR")
                    break
                collector_status.update(state="collecting", message="Pobieranie kursów")
                db = TrackerSession()
                try:
                    instruments = db.query(Instrument).filter(Instrument.active == 1).all()
                finally:
                    db.close()

                for instrument in instruments:
                    try:
                        resolved_name = resolved_source_name(
                            instrument.url or "",
                            instrument.source,
                            instrument.symbol,
                            instrument.name,
                        )
                        if resolved_name and resolved_name != instrument.name:
                            db_name = TrackerSession()
                            try:
                                tracked = db_name.query(Instrument).filter(Instrument.id == instrument.id).first()
                                if tracked:
                                    tracked.name = resolved_name
                                    db_name.commit()
                                    instrument.name = resolved_name
                            finally:
                                db_name.close()
                        if instrument.source == "tradingview":
                            tv_symbol = instrument.symbol.replace(":", "-")
                            page = next((
                                p for p in pages
                                if "tradingview.com/symbols/" in p.url
                                and tv_symbol.lower() in p.url.lower()
                            ), None)
                            if page is None:
                                raise RuntimeError("Brak karty TradingView")
                            price_node = page.locator('[data-qa-id="symbol-last-value"]').first
                            if price_node.count() == 0:
                                price_node = page.locator(".js-symbol-last").first
                            if price_node.count() == 0:
                                body = page.locator("body").inner_text(timeout=10_000)
                                match = re.search(r"RHM\s*(?:\||[\r\n])\s*([0-9][0-9.,]*)", body)
                                if not match:
                                    raise RuntimeError("Nie znaleziono kursu TradingView w DOM")
                                price_text = match.group(1)
                            else:
                                price_text = price_node.inner_text()
                            data = {
                                "last_price": parse_number(price_text),
                                "bid": None,
                                "ask": None,
                                "currency": "EUR",
                                "source_timestamp": datetime.now(timezone.utc).replace(tzinfo=None),
                                "raw_text": None,
                            }
                            tone = store_quote("TRADINGVIEW", instrument, data=data)
                            add_log("TradingView", f"{instrument.name}: pobrano {data['last_price']} {data['currency']}", "OK", tone)
                            continue
                        if instrument.source == "yahoo":
                            page = next((
                                p for p in pages
                                if "finance.yahoo.com" in p.url
                                and f"/QUOTE/{instrument.symbol.upper()}" in p.url.upper()
                            ), None)
                            if page is None:
                                raise RuntimeError(f"Brak karty Yahoo Finance dla {instrument.symbol}")
                            price_node = page.locator('[data-field="regularMarketPrice"]').first
                            fallback = False
                            if price_node.count() == 0:
                                price_node = page.locator('[data-field="regularMarketPreviousClose"]').first
                                fallback = price_node.count() > 0
                            if price_node.count() == 0:
                                raise RuntimeError("Nie znaleziono kursu Yahoo ani ceny zamknięcia w DOM")
                            body = page.locator("body").inner_text(timeout=10_000)
                            currency_match = re.search(r"\b(USD|EUR|GBP|JPY|CHF|CAD|AUD)\b", body)
                            def yahoo_field(name):
                                node = page.locator(f'[data-field="{name}"]').first
                                return parse_number(node.inner_text()) if node.count() else None
                            data = {
                                "last_price": parse_number(price_node.inner_text()),
                                "bid": yahoo_field("bid"),
                                "ask": yahoo_field("ask"),
                                "open_price": yahoo_field("regularMarketOpen"),
                                "previous_close": yahoo_field("regularMarketPreviousClose"),
                                "currency": currency_match.group(1) if currency_match else None,
                                "source_timestamp": datetime.now(timezone.utc).replace(tzinfo=None),
                                "raw_text": "Cena zamknięcia (Yahoo)" if fallback else None,
                            }
                            tone = store_quote("YAHOO", instrument, data=data)
                            add_log(
                                "Yahoo",
                                f"{instrument.name}: pobrano {data['last_price']} {data['currency'] or 'waluta nieznana'}",
                                "OK",
                                tone,
                            )
                            continue

                        mic = instrument.mic
                        page = next((p for p in pages if f"mic={mic}" in p.url), None)
                        if page is None:
                            raise RuntimeError(f"Brak karty {mic}")
                        body = page.locator("body").inner_text()
                        data = parse_deutsche_borse(body)
                        tone = store_quote(mic, instrument, data=data)
                        add_log(
                            "Xetra" if mic == "XETR" else "Frankfurt",
                            f"{instrument.name}: pobrano {data['last_price']} {data['currency']}",
                            "OK",
                            tone,
                        )
                    except Exception as exc:
                        error_key = {
                            "tradingview": "TRADINGVIEW",
                            "yahoo": "YAHOO",
                        }.get(instrument.source, instrument.mic)
                        store_quote(error_key, instrument, error=str(exc))
                        add_log(instrument.source, f"{instrument.name}: {exc}", "ERROR")

                collector_status.update(state="ready", message="Ostatnie pobranie zakończone")
                time.sleep(REFRESH_SECONDS)
            try:
                browser.close()
            except Exception:
                pass
            time.sleep(10)


@app.route("/")
def index_root():
    return redirect("/home")


@app.route("/details")
def index():
    selected_date = request.args.get("date", "").strip()
    page_number = request.args.get("page", 1, type=int)
    if page_number < 1:
        page_number = 1
    db = TrackerSession()
    try:
        instruments = db.query(Instrument).filter(
            Instrument.active == 1,
            Instrument.main_view == 1,
        ).order_by(Instrument.name).all()
        all_instruments = [
            {
                "id": item.id,
                "name": item.name,
                "symbol": item.symbol,
                "source": item.source,
                "main_view": item.main_view,
            }
            for item in db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.name).all()
        ]
        sections = []
        for instrument in instruments:
            key = {"yahoo": "YAHOO", "tradingview": "TRADINGVIEW"}.get(instrument.source, instrument.mic)
            source_db = source_sessions[key]()
            try:
                latest = source_db.query(Quote).filter(
                    Quote.instrument_id == instrument.id
                ).order_by(Quote.id.desc()).first()
                history_query = source_db.query(Quote).filter(Quote.instrument_id == instrument.id)
                if selected_date:
                    history_query = history_query.filter(func.date(Quote.fetched_at) == selected_date)
                    offset = (page_number - 1) * 60
                    history = history_query.order_by(Quote.id.desc()).offset(offset).limit(60).all()
                    total = history_query.count()
                else:
                    offset = 0
                    history = history_query.order_by(Quote.id.desc()).limit(60).all()
                    total = history_query.count()
            finally:
                source_db.close()
            history_view = []
            reference = None
            for index, row in enumerate(history):
                previous_change_pct = None
                previous_direction = 0
                if reference and reference.last_price is not None and row.last_price is not None and reference.last_price:
                    previous_change_pct = ((float(row.last_price) - float(reference.last_price)) / float(reference.last_price)) * 100
                    previous_direction = 2 if row.last_price > reference.last_price else 1 if row.last_price < reference.last_price else 0
                history_view.append({
                    "number": (total - offset - index),
                    "last_price": row.last_price,
                    "bid": row.bid,
                    "ask": row.ask,
                    "spread_amount": row.spread_amount,
                    "fetched_at": row.fetched_at,
                    "direction_code": previous_direction,
                    "status": row.status,
                    "previous_change_pct": previous_change_pct,
                })
                reference = row
            sections.append({
                "instrument": instrument,
                "latest": latest,
                "history": history,
                "history_view": history_view,
                "total": total,
                "pages": max(1, (total + 59) // 60),
                "average": (
                    sum(row.last_price for row in history if row.last_price is not None)
                    / len([row for row in history if row.last_price is not None])
                ) if history and any(row.last_price is not None for row in history) else None,
                "average_count": len([row for row in history if row.last_price is not None]),
                "up_count": sum(1 for row in history if row.status == "ok" and row.last_price is not None and row.direction_code == 2),
                "down_count": sum(1 for row in history if row.status == "ok" and row.last_price is not None and row.direction_code == 1),
                "same_count": sum(1 for row in history if row.status == "ok" and row.last_price is not None and row.direction_code == 0),
                "missing_count": sum(1 for row in history if row.status != "ok" or row.last_price is None),
            })
        return render_template(
            "index.html",
            sections=sections,
            all_instruments=all_instruments,
            collector_status=collector_status,
            instrument_count=len(all_instruments),
            source_count=4,
            collector_logs=list(collector_logs),
            selected_date=selected_date,
            page_number=page_number,
        )
    finally:
        db.close()


@app.route("/home")
def home():
    db = TrackerSession()
    try:
        instruments = db.query(Instrument).filter(
            Instrument.active == 1,
        ).order_by(Instrument.name.asc()).all()
        rows = []
        for instrument in instruments:
            key = {"yahoo": "YAHOO", "tradingview": "TRADINGVIEW"}.get(instrument.source, instrument.mic)
            source_db = source_sessions[key]()
            try:
                latest = source_db.query(Quote).filter(
                    Quote.instrument_id == instrument.id
                ).order_by(Quote.id.desc()).first()
                previous = source_db.query(Quote).filter(
                    Quote.instrument_id == instrument.id,
                    Quote.id != (latest.id if latest else None),
                ).order_by(Quote.id.desc()).first()
            finally:
                source_db.close()

            change_pct = None
            direction = 0
            if latest and latest.last_price is not None and previous and previous.last_price:
                change_pct = (
                    (float(latest.last_price) - float(previous.last_price))
                    / float(previous.last_price)
                    * 100
                )
                direction = 2 if latest.last_price > previous.last_price else 1 if latest.last_price < previous.last_price else 0
            rows.append({
                "instrument": instrument,
                "latest": latest,
                "change_pct": change_pct,
                "direction": direction,
            })
        return render_template("home.html", rows=rows, collector_status=collector_status)
    finally:
        db.close()


@app.route("/api/refresh", methods=["POST"])
def refresh():
    refresh_requested.set()
    return jsonify(status="queued")


@app.route("/api/status")
def status():
    return jsonify(collector_status)


@app.route("/sources")
def sources_page():
    db = TrackerSession()
    try:
        instruments = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.name).all()
        return render_template("sources.html", instruments=instruments)
    finally:
        db.close()


@app.route("/api/instruments/preview", methods=["POST"])
def preview_instrument():
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    if not url:
        return jsonify(error="Wklej link źródła."), 400
    try:
        return jsonify(metadata_preview(url))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        return jsonify(error=str(exc)), 502


@app.route("/api/logs")
def logs_api():
    date = request.args.get("date", "").strip()
    limit = request.args.get("limit", 100, type=int)
    limit = min(max(limit, 1), 500)
    db = TrackerSession()
    try:
        query = db.query(Log)
        if date:
            query = query.filter(func.date(Log.occurred_at) == date)
        rows = query.order_by(Log.occurred_at.desc()).limit(limit).all()
        return jsonify([
            {
                "id": row.id,
                "log_no": row.log_no_day,
                "occurred_at": row.occurred_at.isoformat(),
                "session_id": row.session_id,
                "source": row.source,
                "description": row.description,
                "info": row.info,
                "status": row.status,
                "tone": row.tone,
            }
            for row in rows
        ])
    finally:
        db.close()


@app.route("/api/log-dates")
def log_dates():
    db = TrackerSession()
    try:
        rows = db.query(func.date(Log.occurred_at).label("day"), func.count(Log.id)).group_by(
            func.date(Log.occurred_at)
        ).order_by(func.date(Log.occurred_at).desc()).all()
        return jsonify([{"date": row[0], "count": row[1]} for row in rows])
    finally:
        db.close()


@app.route("/api/time/google")
def time_google():
    try:
        refresh_google_reference(force=True)
        add_log("Google", "Ręcznie pobrano referencyjny czas HTTP.", "OK")
        reference = google_reference_cache["value"]
        local = datetime.now(timezone.utc).replace(tzinfo=None)
        reference_aware = reference.replace(tzinfo=timezone.utc)
        local_aware = datetime.now(timezone.utc)
        return jsonify({
            "google": reference_aware.astimezone().isoformat(),
            "local": local_aware.astimezone().isoformat(),
            "offset_seconds": round((local_aware - reference_aware).total_seconds(), 3),
        })
    except Exception as exc:
        add_log("Google", str(exc), "ERROR")
        return jsonify(error=str(exc)), 502


@app.route("/api/instruments", methods=["POST"])
def add_instrument():
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    name = (payload.get("name") or "").strip()
    if not url:
        return jsonify(error="Wklej link źródła."), 400
    try:
        data = instrument_from_url(url, name or None)
        if not name:
            data["name"] = resolved_source_name(url, data["source"], data["symbol"], data["name"])
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    db = TrackerSession()
    try:
        duplicate = db.query(Instrument).filter(
            Instrument.source == data["source"],
            Instrument.symbol == data["symbol"],
            Instrument.active == 1,
        ).first()
        if duplicate:
            return jsonify(error="Ten instrument jest już na liście."), 409
        instrument = Instrument(**data, url=url, main_view=1)
        instrument.created_at = datetime.utcnow()
        instrument.updated_at = datetime.utcnow()
        db.add(instrument)
        db.commit()
        open_source_tab(url)
        return jsonify(status="added", id=instrument.id), 201
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/main-view", methods=["POST"])
def set_main_view(instrument_id):
    payload = request.get_json(silent=True) or {}
    enabled = payload.get("enabled")
    if not isinstance(enabled, bool):
        return jsonify(error="enabled musi być true lub false."), 400
    db = TrackerSession()
    try:
        instrument = db.query(Instrument).filter(Instrument.id == instrument_id).first()
        if not instrument:
            return jsonify(error="Instrument nie istnieje."), 404
        instrument.main_view = 1 if enabled else 0
        db.commit()
        return jsonify(status="updated", main_view=instrument.main_view)
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>", methods=["DELETE"])
def delete_instrument(instrument_id):
    purge = request.args.get("purge", "").lower() in ("1", "true", "yes")
    db = TrackerSession()
    try:
        instrument = db.query(Instrument).filter(Instrument.id == instrument_id).first()
        if not instrument:
            return jsonify(error="Instrument nie istnieje."), 404
        instrument.active = 0
        instrument.deleted_at = datetime.utcnow()
        instrument.updated_at = datetime.utcnow()
        db.commit()
        data = {
            "source": instrument.source,
            "symbol": instrument.symbol,
            "mic": instrument.mic,
        }
    finally:
        db.close()

    if purge:
        key = {"yahoo": "YAHOO", "tradingview": "TRADINGVIEW"}.get(data["source"], data["mic"])
        source_db = source_sessions[key]()
        try:
            source_db.query(Quote).filter(Quote.instrument_id == instrument_id).delete(synchronize_session=False)
            source_db.commit()
        finally:
            source_db.close()
    return jsonify(status="deleted", history_purged=purge)


@app.route("/api/instruments/<int:instrument_id>", methods=["PUT"])
def update_instrument(instrument_id):
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    name = (payload.get("name") or "").strip()
    fields = payload.get("fields") or []
    allowed_fields = {"name", "url", "symbol", "source", "mic", "currency"}
    fields = [field for field in fields if field in allowed_fields]
    if not url:
        return jsonify(error="Link jest wymagany."), 400
    try:
        parsed = instrument_from_url(url)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    db = TrackerSession()
    try:
        instrument = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.active == 1).first()
        if not instrument:
            return jsonify(error="Instrument nie istnieje."), 404
        duplicate = db.query(Instrument).filter(
            Instrument.id != instrument_id,
            Instrument.source == parsed["source"],
            Instrument.symbol == parsed["symbol"],
            Instrument.active == 1,
        ).first()
        if duplicate and ({"symbol", "source"} & set(fields)):
            return jsonify(error="Ten symbol/źródło już istnieje pod innym instrumentem."), 409
        if "url" in fields:
            instrument.url = url
        if "source" in fields:
            instrument.source = parsed["source"]
        if "symbol" in fields:
            instrument.symbol = parsed["symbol"]
        if "mic" in fields:
            instrument.mic = parsed["mic"]
        if "currency" in fields:
            instrument.currency = parsed["currency"]
        if "name" in fields and name:
            instrument.name = name
        if fields:
            instrument.updated_at = datetime.utcnow()
        db.commit()
        open_source_tab(url)
        return jsonify(status="updated")
    finally:
        db.close()


if __name__ == "__main__":
    init_database()
    threading.Thread(target=collector_thread, daemon=True).start()
    app.run(host="127.0.0.1", port=int(os.getenv("FLASK_PORT", "5050")), debug=False)
