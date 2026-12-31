import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analytics import (
    compute_direction,
    compute_hourly_pattern,
    compute_knowledge_base_stats,
    compute_window_stats,
)
from config import NY_TZ, floor_to_bucket, make_candle_uid
from market_data import parse_instrument_url
from models import DEFAULT_INSTRUMENTS


def _make_candle(idx, open_p, close_p, volume=100.0, start=None, session_tag="REGULAR", uid=None):
    base = start or datetime(2026, 12, 29, 9, 0, 0)
    ts = base + timedelta(minutes=idx)
    return SimpleNamespace(
        id=idx + 1,
        candle_uid=uid or make_candle_uid(ts, "XNAS", "AAPL", "1m"),
        bucket_start=ts,
        open=open_p,
        high=max(open_p, close_p) + 0.5,
        low=min(open_p, close_p) - 0.5,
        close=close_p,
        volume=volume,
        cum_volume=None,
        direction=compute_direction(open_p, close_p),
        prev_close=100.0,
        day_low=95.0,
        day_high=110.0,
        session_tag=session_tag,
        currency="USD",
        ingest_origin="pull",
        status="ok",
        updated_at=ts,
    )


def test_default_public_watchlist():
    assert len(DEFAULT_INSTRUMENTS) == 60
    crypto = [i for i in DEFAULT_INSTRUMENTS if i["exchange"] == "CRYPTO"]
    us_eq_etf = [i for i in DEFAULT_INSTRUMENTS if i["currency"] == "USD" and i["exchange"] != "CRYPTO"]
    pl = [i for i in DEFAULT_INSTRUMENTS if i["currency"] == "PLN"]
    de = [i for i in DEFAULT_INSTRUMENTS if i["currency"] == "EUR"]
    global_asia_me = [i for i in DEFAULT_INSTRUMENTS if i["currency"] in ("JPY", "KRW", "SAR", "HKD")]
    assert len(crypto) == 3 and len(us_eq_etf) == 24 and len(pl) == 9 and len(de) == 20 and len(global_asia_me) == 4


def test_rolling_window_60_30_20_10():
    candles = []
    for i in range(30):
        candles.append(_make_candle(i, 100.0, 101.0, volume=10.0))
    for i in range(30, 50):
        candles.append(_make_candle(i, 101.0, 100.0, volume=20.0))
    for i in range(50, 60):
        candles.append(_make_candle(i, 100.0, 100.0, volume=30.0))

    stats60 = compute_window_stats(candles, window_size=60, mode="rolling")
    assert stats60["window_count"] == 60
    assert stats60["up_count"] == 30
    assert stats60["down_count"] == 20
    assert stats60["flat_count"] == 10
    assert stats60["total_volume"] == 1000.0
    assert stats60["avg_up_pct"] == 1.0

    for i in range(60, 65):
        candles.append(_make_candle(i, 105.0, 102.0, volume=50.0))

    stats65 = compute_window_stats(candles, window_size=60, mode="rolling")
    assert stats65["total_count"] == 65
    assert stats65["window_count"] == 60
    assert stats65["archived_count"] == 5
    assert stats65["up_count"] == 25
    assert stats65["down_count"] == 25


def test_session_mode_with_extended_hours():
    prev_day = _make_candle(0, 100.0, 101.0, start=datetime(2026, 12, 28, 15, 0), session_tag="REGULAR")
    pre = _make_candle(1, 101.0, 102.0, start=datetime(2026, 12, 29, 13, 0), session_tag="PRE-MARKET")
    reg = _make_candle(2, 102.0, 101.0, start=datetime(2026, 12, 29, 15, 0), session_tag="REGULAR")
    post = _make_candle(3, 101.0, 103.0, start=datetime(2026, 12, 29, 22, 0), session_tag="AFTER-HOURS")

    stats = compute_window_stats([prev_day, pre, reg, post], window_size=60, mode="session", market_tz=NY_TZ)
    assert stats["window_count"] == 3
    assert stats["archived_count"] == 1
    assert [p["phase"] for p in stats["phases"]] == ["PRE-MARKET", "REGULAR", "AFTER-HOURS"]


def test_knowledge_base_stats():
    d1 = _make_candle(0, 100.0, 105.0, start=datetime(2026, 12, 28, 15, 0))
    d2 = _make_candle(1, 105.0, 110.0, start=datetime(2026, 12, 29, 15, 0))
    kb = compute_knowledge_base_stats([d1, d2], market_tz=NY_TZ)
    assert kb["prev_day"]["date"] if "date" in kb["prev_day"] else kb["prev_day"]["start_date"] == "2026-12-28"
    assert kb["prev_day"]["return_pct"] == 5.0
    assert kb["week"]["days"] == 2
    assert kb["month"]["days"] == 2
    assert len(kb["daily"]) == 2


def test_candle_uid_deterministic():
    dt = datetime(2026, 12, 29, 15, 30, 0)
    u1 = make_candle_uid(dt, "XNAS", "AAPL", "1m")
    u2 = make_candle_uid(dt, "xnas", "aapl", "1m")
    assert u1 == u2 == "20261229-1530-XNAS-AAPL-1m"


def test_hourly_pattern_warsaw():
    c1 = _make_candle(0, 100.0, 102.0, start=datetime(2026, 12, 29, 9, 0))
    c2 = _make_candle(1, 102.0, 103.0, start=datetime(2026, 12, 29, 9, 5))
    pat = compute_hourly_pattern([c1, c2], days=0)
    h10 = next(h for h in pat["hours"] if h["hour"] == 10)
    assert h10["candles"] == 2 and h10["up"] == 2 and h10["up_pct"] == 100.0


def test_step_change_sign_not_inverted():
    candles = [
        _make_candle(0, 100.0, 100.0),
        _make_candle(1, 100.0, 110.0),
        _make_candle(2, 110.0, 99.0),
    ]
    stats = compute_window_stats(candles, window_size=60, mode="rolling")
    assert stats["window_candles"][1]["step_change_pct"] == 10.0
    assert stats["window_candles"][2]["step_change_pct"] == -10.0


def test_bucket_flooring():
    dt = datetime(2026, 12, 29, 10, 17, 42)
    assert floor_to_bucket(dt, "1m") == datetime(2026, 12, 29, 10, 17, 0)
    assert floor_to_bucket(dt, "5m") == datetime(2026, 12, 29, 10, 15, 0)
    assert floor_to_bucket(dt, "15m") == datetime(2026, 12, 29, 10, 15, 0)
    assert floor_to_bucket(dt, "1h") == datetime(2026, 12, 29, 10, 0, 0)


def test_url_parsing():
    y = parse_instrument_url("https://finance.yahoo.com/quote/AAPL/")
    assert y["source"] == "yahoo" and y["symbol"] == "AAPL"

    tv = parse_instrument_url("https://www.tradingview.com/symbols/NASDAQ-MSFT/")
    assert tv["source"] == "tradingview" and tv["symbol"] == "NASDAQ:MSFT" and tv["mic"] == "NASDAQ"


def test_flask_routes_v3():
    import app as tracker_app

    tracker_app.app.config["TESTING"] = True
    client = tracker_app.app.test_client()
    for path in (
        "/", "/home", "/details", "/stats", "/compare", "/sources", "/cams", "/guide",
        "/static/shell.css", "/static/i18n.js", "/static/shell.js",
        "/favicon.ico", "/icon.svg", "/manifest.json", "/sw.js",
        "/api/status", "/api/overview?mode=session", "/api/stats", "/api/compare",
        "/api/instruments", "/api/market-clock?scope=all",
    ):
        resp = client.get(path)
        assert resp.status_code in (200, 302), f"{path} returned {resp.status_code}"

    insts = client.get("/api/instruments").get_json()
    assert isinstance(insts, list) and len(insts) > 0
    first_id = insts[0]["id"]

    rep = client.get(f"/api/instruments/{first_id}/report?mode=session")
    assert rep.status_code == 200
    rep_json = rep.get_json()
    assert "benchmark" in rep_json and "market" in rep_json and "overview" in rep_json and "report" in rep_json

    hp = client.get(f"/api/instruments/{first_id}/hourly-pattern?days=7")
    assert hp.status_code == 200
    assert hp.get_json()["timezone"] == "Europe/Warsaw"

    csv_resp = client.get(f"/api/instruments/{first_id}/export.csv?tf=1m")
    assert csv_resp.status_code == 200
    assert "candle_uid" in csv_resp.get_data(as_text=True).splitlines()[0]


if __name__ == "__main__":
    test_default_public_watchlist()
    test_rolling_window_60_30_20_10()
    test_session_mode_with_extended_hours()
    test_knowledge_base_stats()
    test_candle_uid_deterministic()
    test_hourly_pattern_warsaw()
    test_step_change_sign_not_inverted()
    test_bucket_flooring()
    test_url_parsing()
    test_flask_routes_v3()
    print("ALL V3 SMOKE TESTS PASSED")
