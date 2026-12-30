# Modular Candlestick Pattern Roadmap (`v6.6` → `v6.11`)

> **Design Principle:** Each release is an isolated, independently testable module with strict timeouts, read-only defaults, and automatic fallback — so the live Flask/Waitress server never freezes or loses data.

## Third-Party MIT Conceptual References
- [przemyslawbak/OHLC_Candlestick_Patterns](https://github.com/przemyslawbak/OHLC_Candlestick_Patterns) — *MIT License* (pattern taxonomy, ZigZag classic/Fibonacci structure, `AccuracyTrials` effectiveness evaluation concept)
- [RauchenwaldC/motivewave-candlestick-pattern-study](https://github.com/RauchenwaldC/motivewave-candlestick-pattern-study) — *MIT License* (dual-MA trend-context filtering reducing false signals)

All code in `cpp/pattern_monitor.cpp` and `pattern_monitor.py` is an original clean-room C++20 / Python implementation. See root [`LICENSE`](../LICENSE) for full notices.

---

## Step-by-Step Version Plan

### `v6.6` — Lightweight Read-Only Preview ✅ *(current)*
- `cpp/pattern_monitor.cpp` (compiled locally to `cpp/pattern_monitor.exe`, `-O3 -std=c++20 -static`, ~90 µs runtime).
- 21 classic 1/2/3-bar candlestick patterns + `EMA20/EMA50` trend-context badge (`UP` / `DOWN` / `NEUTRAL`).
- `pattern_monitor.py` safe bridge: `1.5s` subprocess timeout, `60s` bounded cache, Python fallback if native binary is missing.
- Single read-only API route `GET /api/instruments/<id>/patterns?tf=15m`.
- Collapsible, lazy-loaded preview panel inside `/instrument/<id>` with 1m noise warning.
- Zero DB schema changes, zero collector impact.

### `v6.7` — Expanded Catalog (33+ Patterns) & C++ Unit Tests
- Add *Tweezer Top/Bottom*, *Three Inside Up/Down*, *Three Outside Up/Down*, *Inside Bar / Outside Bar*, *Rising / Falling Three Methods*, *Morning/Evening Doji Star*.
- Add standalone `cpp/tests/test_patterns.cpp` verifying every pattern rule on synthetic OHLC fixtures (zero Python/DB dependency).
- Optional switch between intraday (`EMA20/EMA50`) and daily (`SMA50/SMA200`) trend context.

### `v6.8` — Historical Effectiveness Engine (*AccuracyTrials*-style)
- Compute in C++20 for each pattern on stored history:
  - occurrences `n`,
  - `% hit rate` & average return after **`+1 / +5 / +15` bars**,
  - split *All* vs *Trend-Matched*.
- Built-in statistical guard: badge marks small samples (`n < 10`) as *low confidence* so single occurrences are never over-interpreted.

### `v6.9` — Chart Overlay Markers & Cross-Market `/patterns` Scanner
- Toggleable `▲/▼` pattern badges directly on the `/details` canvas chart (off by default to keep charts clean).
- Dedicated `/patterns` scanner page scanning all 61 assets across `5m / 15m / 1h` (filtering by direction, `trend_matched`, market, and minimum hit rate).
- Optional background caching worker with rate limit so page loads stay instant.

### `v6.10` — Non-Spammy Live Monitoring & EOD Digest
- Emit **deduplicated** log entries (`PATTERNS` filter in the top live ticker drawer) **only** for newly closed candles (`5m / 15m / 1h`) where `trend_matched == true`.
- Deduplication keyed by `candle_uid` (zero duplicate alerts).
- Optional *Detected Patterns Summary* section inside the Gmail EOD email for opted-in profiles.

### `v6.11` — ZigZag Pivot Engine & Chart / Fibonacci Formations *(optional advanced module)*
- Add C++20 ZigZag pivot extractor for multi-swing structures:
  - Classic formations: *Double Top / Double Bottom*, *Head & Shoulders*, *Triangles*.
  - Harmonic / Fibonacci ratio checks: *ABCD*, *Gartley*, *Bat* (with tolerance slider & visual overlay).
