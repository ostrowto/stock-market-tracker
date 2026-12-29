import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

_lock = threading.Lock()
_cache = {
    "google_utc": None,       # naive UTC datetime
    "fetched_at_utc": None,   # aware UTC datetime
    "offset_seconds": None,
    "last_full_hour": None,
}


def fetch_google_time_header(timeout=5):
    req = urllib.request.Request("https://www.google.com/", method="HEAD")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        date_header = response.headers.get("Date")
    if not date_header:
        raise RuntimeError("Google nie zwróciło nagłówka Date.")
    google_dt = parsedate_to_datetime(date_header).astimezone(timezone.utc)
    local_dt = datetime.now(timezone.utc)
    offset_seconds = round((local_dt - google_dt).total_seconds(), 3)
    return google_dt, local_dt, offset_seconds


def get_google_reference(force=False, log_fn=None):
    """Return cached Google reference time (15-min TTL + top-of-hour refresh)."""
    now = datetime.now(timezone.utc)
    with _lock:
        cached_at = _cache["fetched_at_utc"]
        if not force and cached_at is not None:
            age = now - cached_at
            hour_key = (now.date().isoformat(), now.hour)
            full_hour_due = now.minute == 0 and _cache["last_full_hour"] != hour_key
            if age < timedelta(minutes=15) and not full_hour_due:
                return dict(_cache)

    try:
        google_dt, local_dt, offset = fetch_google_time_header()
    except Exception as exc:
        with _lock:
            _cache["fetched_at_utc"] = now
            _cache["google_utc"] = None
            _cache["offset_seconds"] = None
        if log_fn:
            log_fn("Google", f"Nie pobrano referencyjnego czasu: {exc}", "ERROR")
        return None

    with _lock:
        _cache["google_utc"] = google_dt.replace(tzinfo=None)
        _cache["fetched_at_utc"] = local_dt
        _cache["offset_seconds"] = offset
        if local_dt.minute == 0:
            _cache["last_full_hour"] = (local_dt.date().isoformat(), local_dt.hour)
        snapshot = dict(_cache)

    if log_fn:
        log_fn("Google", f"Referencyjny czas zsynchronizowany (offset {offset:+.3f} s)", "OK")
    return snapshot


def cached_google_utc():
    with _lock:
        return _cache["google_utc"]
