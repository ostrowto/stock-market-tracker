"""
Exchange hours, holiday calendar, and Google-time-synced market clock.
Used both for:
  1. Smart polling in collector.py (avoid hammering closed/holiday exchanges)
  2. Live Stock Clock panel on /home and local clocks on /cams
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from time_reference import get_google_reference

NY_TZ = ZoneInfo("America/New_York")
WARSAW_TZ = ZoneInfo("Europe/Warsaw")
BERLIN_TZ = ZoneInfo("Europe/Berlin")
TOKYO_TZ = ZoneInfo("Asia/Tokyo")
SEOUL_TZ = ZoneInfo("Asia/Seoul")
HK_TZ = ZoneInfo("Asia/Hong_Kong")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
RIYADH_TZ = ZoneInfo("Asia/Riyadh")


def _easter_sunday(year):
    """Anonymous Gregorian algorithm for Easter Sunday."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_weekday(year, month, weekday, n):
    """weekday: 0=Mon .. 6=Sun; n>0 nth from start, n=-1 last."""
    if n > 0:
        d = date(year, month, 1)
        delta = (weekday - d.weekday()) % 7
        return d + timedelta(days=delta + (n - 1) * 7)
    # Last weekday of month
    nxt = date(year + (1 if month == 12 else 0), (1 if month == 12 else month + 1), 1)
    d = nxt - timedelta(days=1)
    delta = (d.weekday() - weekday) % 7
    return d - timedelta(days=delta)


def _observed_us(d):
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _us_holidays(y):
    easter = _easter_sunday(y)
    return {
        _observed_us(date(y, 1, 1)): "Nowy Rok",
        _nth_weekday(y, 1, 0, 3): "MLK Day",
        _nth_weekday(y, 2, 0, 3): "Presidents' Day",
        easter - timedelta(days=2): "Wielki Piątek",
        _nth_weekday(y, 5, 0, -1): "Memorial Day",
        _observed_us(date(y, 6, 19)): "Juneteenth",
        _observed_us(date(y, 7, 4)): "Independence Day",
        _nth_weekday(y, 9, 0, 1): "Labor Day",
        _nth_weekday(y, 11, 3, 4): "Thanksgiving",
        _observed_us(date(y, 12, 25)): "Boże Narodzenie",
    }


def _gpw_holidays(y):
    easter = _easter_sunday(y)
    return {
        date(y, 1, 1): "Nowy Rok",
        date(y, 1, 6): "Trzech Króli",
        easter - timedelta(days=2): "Wielki Piątek",
        easter + timedelta(days=1): "Poniedziałek Wielkanocny",
        date(y, 5, 1): "Święto Pracy",
        date(y, 5, 3): "Konstytucja 3 Maja",
        easter + timedelta(days=60): "Boże Ciało",
        date(y, 8, 15): "Wniebowzięcie NMP",
        date(y, 11, 1): "Wszystkich Świętych",
        date(y, 11, 11): "Święto Niepodległości",
        date(y, 12, 24): "Wigilia",
        date(y, 12, 25): "Boże Narodzenie",
        date(y, 12, 26): "Drugi dzień Świąt",
        date(y, 12, 31): "Sylwester (brak sesji)",
    }


def _de_holidays(y):
    easter = _easter_sunday(y)
    return {
        date(y, 1, 1): "Nowy Rok",
        easter - timedelta(days=2): "Wielki Piątek",
        easter + timedelta(days=1): "Poniedziałek Wielkanocny",
        date(y, 5, 1): "Święto Pracy",
        date(y, 12, 24): "Wigilia (Heiligabend)",
        date(y, 12, 25): "Boże Narodzenie",
        date(y, 12, 26): "Drugi dzień Świąt",
        date(y, 12, 31): "Sylwester (Silvester)",
    }


def _tse_holidays(y):
    return {
        date(y, 1, 1): "Nowy Rok",
        date(y, 1, 2): "Przerwa noworoczna",
        date(y, 1, 3): "Przerwa noworoczna",
        date(y, 12, 31): "Sylwester (JPX zamknięta)",
    }


def _krx_holidays(y):
    return {
        date(y, 1, 1): "Nowy Rok",
        date(y, 12, 25): "Boże Narodzenie",
        date(y, 12, 31): "Sylwester (KRX zamknięta)",
    }


def _hkex_holidays(y):
    easter = _easter_sunday(y)
    return {
        date(y, 1, 1): "Nowy Rok",
        easter - timedelta(days=2): "Wielki Piątek",
        easter + timedelta(days=1): "Poniedziałek Wielkanocny",
        date(y, 5, 1): "Labour Day",
        date(y, 12, 25): "Boże Narodzenie",
        date(y, 12, 26): "Boxing Day",
    }


def _sse_holidays(y):
    return {
        date(y, 1, 1): "Nowy Rok",
        date(y, 5, 1): "Labour Day",
        date(y, 10, 1): "National Day",
        date(y, 10, 2): "National Day",
        date(y, 10, 3): "National Day",
    }


EXCHANGE_DEFS = [
    {
        "id": "GPW",
        "short": "GPW",
        "label": "Warszawa (GPW)",
        "flag": "🇵🇱",
        "tz": WARSAW_TZ,
        "tz_name": "Europe/Warsaw",
        "group": "GPW",
        "open_days": {0, 1, 2, 3, 4},
        "reg": (time(9, 0), time(17, 0)),
        "holidays_fn": _gpw_holidays,
    },
    {
        "id": "DE",
        "short": "XETRA",
        "label": "Frankfurt (Xetra)",
        "flag": "🇩🇪",
        "tz": BERLIN_TZ,
        "tz_name": "Europe/Berlin",
        "group": "DE",
        "open_days": {0, 1, 2, 3, 4},
        "pre": (time(8, 0), time(9, 0)),
        "reg": (time(9, 0), time(17, 30)),
        "post": (time(17, 30), time(22, 0)),
        "holidays_fn": _de_holidays,
    },
    {
        "id": "US",
        "short": "NYSE/NASDAQ",
        "label": "Nowy Jork (NYSE/NASDAQ)",
        "flag": "🇺🇸",
        "tz": NY_TZ,
        "tz_name": "America/New_York",
        "group": "US",
        "open_days": {0, 1, 2, 3, 4},
        "pre": (time(4, 0), time(9, 30)),
        "reg": (time(9, 30), time(16, 0)),
        "post": (time(16, 0), time(20, 0)),
        "holidays_fn": _us_holidays,
    },
    {
        "id": "TSE",
        "short": "TSE",
        "label": "Tokio (JPX/TSE)",
        "flag": "🇯🇵",
        "tz": TOKYO_TZ,
        "tz_name": "Asia/Tokyo",
        "group": "ASIA",
        "open_days": {0, 1, 2, 3, 4},
        "reg": (time(9, 0), time(15, 30)),
        "lunch": (time(11, 30), time(12, 30)),
        "holidays_fn": _tse_holidays,
    },
    {
        "id": "KRX",
        "short": "KRX",
        "label": "Seul (KRX)",
        "flag": "🇰🇷",
        "tz": SEOUL_TZ,
        "tz_name": "Asia/Seoul",
        "group": "ASIA",
        "open_days": {0, 1, 2, 3, 4},
        "reg": (time(9, 0), time(15, 30)),
        "holidays_fn": _krx_holidays,
    },
    {
        "id": "HKEX",
        "short": "HKEX",
        "label": "Hongkong (HKEX)",
        "flag": "🇭🇰",
        "tz": HK_TZ,
        "tz_name": "Asia/Hong_Kong",
        "group": "ASIA",
        "open_days": {0, 1, 2, 3, 4},
        "reg": (time(9, 30), time(16, 0)),
        "lunch": (time(12, 0), time(13, 0)),
        "holidays_fn": _hkex_holidays,
    },
    {
        "id": "SSE",
        "short": "SSE",
        "label": "Szanghaj (SSE)",
        "flag": "🇨🇳",
        "tz": SHANGHAI_TZ,
        "tz_name": "Asia/Shanghai",
        "group": "ASIA",
        "open_days": {0, 1, 2, 3, 4},
        "reg": (time(9, 30), time(15, 0)),
        "lunch": (time(11, 30), time(13, 0)),
        "holidays_fn": _sse_holidays,
    },
    {
        "id": "TADAWUL",
        "short": "Tadawul",
        "label": "Rijad (Tadawul)",
        "flag": "🇸🇦",
        "tz": RIYADH_TZ,
        "tz_name": "Asia/Riyadh",
        "group": "ME",
        "open_days": {6, 0, 1, 2, 3},  # Sun-Thu
        "reg": (time(10, 0), time(15, 0)),
        "holidays_fn": lambda y: {},
    },
    {
        "id": "COMMODITIES",
        "short": "COMEX/NYMEX",
        "label": "Surowce (Złoto/Ropa)",
        "flag": "🛢️",
        "tz": NY_TZ,
        "tz_name": "America/New_York",
        "group": "COMMODITIES",
        "is_futures": True,
        "holidays_fn": lambda y: {date(y, 1, 1): "Nowy Rok", date(y, 12, 25): "Boże Narodzenie"},
    },
    {
        "id": "CRYPTO",
        "short": "CRYPTO",
        "label": "Krypto (24/7 UTC)",
        "flag": "₿",
        "tz": timezone.utc,
        "tz_name": "UTC",
        "group": "CRYPTO",
        "is_247": True,
        "holidays_fn": lambda y: {},
    },
]

EXCHANGE_MAP = {e["id"]: e for e in EXCHANGE_DEFS}


def exchange_id_for_instrument(symbol, mic=None, exchange=None, currency=None):
    sym = (symbol or "").upper()
    m = (mic or "").upper()
    ex = (exchange or "").upper()
    cur = (currency or "").upper()

    if sym.endswith(("-USD", "-EUR", "-USDT")) or m in ("CRYPTO", "CCC") or ex in ("CRYPTO", "CCC"):
        return "CRYPTO"
    if sym.endswith("=F") or m in ("CMX", "NYM", "COMEX", "NYMEX", "CBT", "ICE") or ex in ("CMX", "NYM", "COMEX", "NYMEX"):
        return "COMMODITIES"
    if sym.endswith(".WA") or m == "XWAR" or cur == "PLN":
        return "GPW"
    if sym.endswith((".DE", ".F")) or m in ("XETR", "XFRA") or ex in ("GER", "FRA", "XETR", "XFRA") or sym.startswith(("XETR:", "XFRA:")):
        return "DE"
    if sym.endswith(".T") or m == "XTKS" or ex in ("TSE", "JPX") or cur == "JPY":
        return "TSE"
    if sym.endswith((".KS", ".KQ")) or m == "XKRX" or ex in ("KRX", "KSC") or cur == "KRW":
        return "KRX"
    if sym.endswith(".HK") or m == "XHKG" or ex in ("HKEX", "HKG") or cur == "HKD":
        return "HKEX"
    if sym.endswith((".SS", ".SZ")) or m in ("XSHG", "XSHE") or ex in ("SSE", "SHH", "SZSE") or cur == "CNY":
        return "SSE"
    if sym.endswith(".SR") or m == "XSAU" or ex in ("SAU", "TADAWUL") or cur == "SAR":
        return "TADAWUL"
    return "US"


def get_synced_utc_now():
    """Return (aware_utc_dt, offset_seconds, synced_from_google)."""
    local_now = datetime.now(timezone.utc)
    ref = get_google_reference(force=False)
    if ref and ref.get("offset_seconds") is not None:
        offset = float(ref["offset_seconds"])
        synced = local_now - timedelta(seconds=offset)
        return synced, offset, True
    return local_now, 0.0, False


def get_exchange_state(ex_id, utc_now=None):
    ex = EXCHANGE_MAP.get(ex_id) or EXCHANGE_MAP["US"]
    if utc_now is None:
        utc_now, _, _ = get_synced_utc_now()
    local_dt = utc_now.astimezone(ex["tz"])
    d = local_dt.date()
    t = local_dt.time()
    wd = d.weekday()
    holidays = ex["holidays_fn"](d.year)
    hol_name = holidays.get(d)

    if ex.get("is_247"):
        return {
            **{k: ex[k] for k in ("id", "short", "label", "flag", "tz_name", "group")},
            "local_time": local_dt.strftime("%H:%M:%S"),
            "local_date": d.isoformat(),
            "state": "OPEN",
            "state_label": "OTWARTA 24/7",
            "holiday_name": None,
            "should_poll": True,
            "hours_label": "24/7 UTC",
            "next_event": "Ciągłe notowania",
        }

    if ex.get("is_futures"):
        # CME Globex: Sun 18:00 ET -> Fri 17:00 ET, daily break 17:00-18:00 ET
        closed_weekend = (wd == 5) or (wd == 6 and t < time(18, 0)) or (wd == 4 and t >= time(17, 0))
        daily_break = (wd in {0, 1, 2, 3}) and (time(17, 0) <= t < time(18, 0))
        if hol_name:
            state, lbl, poll = "HOLIDAY", f"ŚWIĘTO · {hol_name}", False
        elif closed_weekend:
            state, lbl, poll = "CLOSED", "ZAMKNIĘTA (weekend)", False
        elif daily_break:
            state, lbl, poll = "BREAK", "PRZERWA (17–18 ET)", False
        else:
            state, lbl, poll = "OPEN", "OTWARTA", True
        return {
            **{k: ex[k] for k in ("id", "short", "label", "flag", "tz_name", "group")},
            "local_time": local_dt.strftime("%H:%M:%S"),
            "local_date": d.isoformat(),
            "state": state,
            "state_label": lbl,
            "holiday_name": hol_name,
            "should_poll": poll,
            "hours_label": "Nd 18:00–Pt 17:00 ET",
            "next_event": "Przerwa 17:00–18:00 ET" if state == "OPEN" else "Wznowienie w sesji Globex",
        }

    reg_s, reg_e = ex["reg"]
    pre = ex.get("pre")
    post = ex.get("post")
    lunch = ex.get("lunch")
    hours_lbl = f"{reg_s.strftime('%H:%M')}–{reg_e.strftime('%H:%M')}"

    if hol_name:
        state, lbl, poll = "HOLIDAY", f"ŚWIĘTO", False
        nxt = hol_name
    elif wd not in ex["open_days"]:
        state, lbl, poll = "CLOSED", "ZAMKNIĘTA", False
        nxt = "Weekend"
    elif lunch and lunch[0] <= t < lunch[1]:
        state, lbl, poll = "BREAK", "PRZERWA", False
        nxt = f"Wznowienie {lunch[1].strftime('%H:%M')}"
    elif reg_s <= t < reg_e:
        state, lbl, poll = "OPEN", "OTWARTA", True
        nxt = f"Zamknięcie {reg_e.strftime('%H:%M')}"
    elif pre and pre[0] <= t < pre[1]:
        state, lbl, poll = "PRE", "PRE-MARKET", True
        nxt = f"Sesja {reg_s.strftime('%H:%M')}"
    elif post and post[0] <= t < post[1]:
        state, lbl, poll = "POST", "AFTER-HOURS", True
        nxt = f"Koniec {post[1].strftime('%H:%M')}"
    else:
        state, lbl, poll = "CLOSED", "ZAMKNIĘTA", False
        nxt = f"Otwarcie {(pre[0] if pre else reg_s).strftime('%H:%M')}"

    return {
        **{k: ex[k] for k in ("id", "short", "label", "flag", "tz_name", "group")},
        "local_time": local_dt.strftime("%H:%M:%S"),
        "local_date": d.isoformat(),
        "state": state,
        "state_label": lbl,
        "holiday_name": hol_name,
        "should_poll": poll,
        "hours_label": hours_lbl,
        "next_event": nxt,
    }


def get_all_market_clocks(only_exchange_ids=None):
    utc_now, offset, synced = get_synced_utc_now()
    items = []
    for ex in EXCHANGE_DEFS:
        if only_exchange_ids is not None and ex["id"] not in only_exchange_ids:
            continue
        items.append(get_exchange_state(ex["id"], utc_now=utc_now))
    return {
        "google_synced": synced,
        "google_offset_seconds": offset,
        "synced_utc": utc_now.isoformat().replace("+00:00", "Z"),
        "warsaw_time": utc_now.astimezone(WARSAW_TZ).strftime("%H:%M:%S"),
        "warsaw_date": utc_now.astimezone(WARSAW_TZ).strftime("%Y-%m-%d"),
        "exchanges": items,
    }


def should_poll_instrument(inst, utc_now=None):
    """
    Returns (bool_should_poll, exchange_state_dict).
    If exchange is closed/holiday, skip polling to save requests and logs.
    """
    ex_id = exchange_id_for_instrument(inst.symbol, inst.mic, inst.exchange, inst.currency)
    st = get_exchange_state(ex_id, utc_now=utc_now)
    return bool(st["should_poll"]), st
