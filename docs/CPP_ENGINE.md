# C++20 Quantitative Candle Projection Engine & Investor Zone (v6.0)

This document explains the two major **v6.0** additions to **Stock Market Tracker**:

1. **C++20 Quantitative Candle Projection Engine** (`cpp/candle_engine.cpp` + `cpp_forecast.py`)
2. **Investor Zone** (10 PIN-protected profiles with Master RBAC, 33 Global Brokers, Portfolio Mode overlay, and Gmail EOD reporting)

> **Educational notice:** All forecasting outputs, strategy backtests, and portfolio tracking metrics are strictly for **educational and personal research purposes only** — never financial or investment advice.

---

## 1. C++20 Quantitative Candle Projection Engine

Modern low-latency quantitative pipelines use C++ for contiguous memory layout, SIMD-friendly loops, and deterministic microsecond execution. In Stock Market Tracker v6.0, `cpp/candle_engine.cpp` implements a complete **4-stage cache-friendly pipeline** using zero external dependencies (pure C++20 STL), compiled automatically inside the Synology/Docker image (`g++ -O3 -std=c++20`).

### 4-Stage Architecture

```mermaid
flowchart LR
    DB[(MariaDB\ncandles)] --> BRIDGE[cpp_forecast.py\nstdin CSV bridge]
    BRIDGE --> S1[Stage 1: SoA OHLCV\nContiguous vectors]
    S1 --> S2[Stage 2: Features\nEMA9/21 · RSI14 · ATR14\nBody & Wick Geometry]
    S2 --> S3[Stage 3: Patterns & Model\nHammer · Doji · Engulfing\nLog-Return Ridge Drift]
    S3 --> S4[Stage 4: Forecast Cone\n+1 / +5 / +15 bars ±1σ\nJSON + elapsed_us]
    S4 --> UI[/strategies Lab Card\n& REST API]
```

| Stage | Implementation in `cpp/candle_engine.cpp` | Why It Matters |
| :--- | :--- | :--- |
| **1. OHLCV Storage (SoA)** | Flat **Structure of Arrays** (`std::vector<double>` for `open`, `high`, `low`, `close`, `volume`) | Cache-line locality beats Array-of-Structs (AoS) when sweeping indicators across thousands of bars |
| **2. Feature Engineering** | `EMA(9)`, `EMA(21)`, `RSI(14)`, `ATR(14)`, `body_size`, `upper_shadow`, `lower_shadow`, `body_ratio_pct` | Quantifies momentum, trend, volatility, and candle rejection geometry in a single pass |
| **3. Pattern Recognition & Model** | Rule-based detector (`DOJI`, `HAMMER`, `SHOOTING_STAR`, `BULLISH_ENGULFING`, `BEARISH_ENGULFING`) + **stationary log-return drift** | Combines interpretable price-action signals with statistical drift from the last 60 log-returns |
| **4. Decision & Projection Cone** | Signal bias (`BULLISH_BIAS` / `BEARISH_BIAS` / `NEUTRAL`) + `+1`, `+5`, `+15` bar targets with `±1σ·√h` cone | Outputs uncertainty intervals instead of misleading single-point guesses, with microsecond timing (`elapsed_us`) |

### Mathematical Formulation (Why Log-Returns Beat Raw Prices)

Raw asset prices are **non-stationary** (mean and variance drift over time). Training or projecting directly on `C_t` causes models to break whenever a stock reaches a new price regime. Our engine transforms prices into **stationary log-returns**:

$$r_t = \ln\left(\frac{C_t}{C_{t-1}}\right)$$

Over the rolling tail of `W = min(60, n-1)` bars:

- Sample mean drift: $\bar{r} = \frac{1}{W} \sum r_t$
- Volatility: $\sigma = \sqrt{\frac{1}{W-1} \sum (r_t - \bar{r})^2}$
- Regularized drift estimate: $\hat{\mu} = 0.55\,\bar{r} + 0.30\,\frac{0.12 \ln(\text{EMA}_9/\text{EMA}_{21})}{10} + \delta_{\text{pattern}}$
  where $\delta_{\text{pattern}} \in \{+0.25\sigma, 0, -0.25\sigma\}$.
- Horizon-$h$ projection and $\pm 1\sigma$ confidence cone ($h \in \{1, 5, 15\}$):

$$\hat{C}_{t+h} = C_t \cdot e^{\hat{\mu} h}, \qquad \text{Cone}_{1\sigma}(h) = \left[C_t \cdot e^{\hat{\mu} h - \sigma\sqrt{h}},\; C_t \cdot e^{\hat{\mu} h + \sigma\sqrt{h}}\right]$$

### Native Build & Transparent Fallback

- **Synology / Docker / Linux:** `Dockerfile` runs `g++ -O3 -std=c++20 cpp/candle_engine.cpp -o cpp/candle_engine` automatically.
- **Local CMake build (optional):**
  ```bash
  cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release
  cmake --build cpp/build --config Release
  ```
- **Dev hosts without a C++ compiler:** `cpp_forecast.py` falls back seamlessly to an exact Python mirror and transparently labels the response `engine: "python-mirror (compile cpp/candle_engine.cpp for native C++20)"`.

### REST API Example

```http
GET /api/instruments/3/cpp-forecast?tf=5m
```

Returns JSON with `engine`, `elapsed_us`, `bars`, `ema9`, `ema21`, `rsi14`, `atr14`, `sigma_log_return_pct`, `drift_bp_per_bar`, `pattern`, `signal`, `score`, `features`, and `projections` (`+1`, `+5`, `+15`).

### Recommended Production Evolution Roadmap

When scaling beyond single-host candle research:

| Concern | Recommended Tool | Integration Path |
| :--- | :--- | :--- |
| Technical indicators | **TA-Lib** (C library) | Replace hand-rolled loops with vectorized TA-Lib routines |
| Gradient Boosted Trees | **XGBoost C API** | Train tabular features in Python, score in C++ |
| Deep Learning / Sequences | **ONNX Runtime (C++)** | **Train in Python (PyTorch / TensorFlow) → export `.onnx` → sub-ms inference in C++** |
| Linear Algebra / Kalman | **Eigen** | Covariance matrices, Ridge regression, Kalman filters |
| Live HTTP / WebSocket Feeds | **libcurl / Boost.Beast** | Direct low-latency ingestion without Python GIL |
| Overfitting Prevention | **Walk-Forward Validation** | Strictly rolling train/test splits; always deduct transaction fees & slippage |

> **Golden rule of ML in trading:** Never train complex neural nets inside C++. Train & validate in **Python**, export the frozen graph to **ONNX**, and execute deterministic sub-millisecond inference in **C++**.

---

## 2. Investor Zone: 10 Profiles, PIN Security & RBAC

Stock Market Tracker v6.0 introduces a multi-user **Investor Zone** (`/investor`) tailored for small investment clubs, families, or multi-account testing:

- **10 fixed profile slots (`investor_profiles`):**
  - **Slot #1 — Master:** Can log in with the Master PIN, switch into **all 10 profiles**, rename accounts, configure EOD email addresses, and set/reset PINs for any slot (`#1–#10`).
  - **Slots #2–#10 — Investors:** Isolated personal portfolios; each user unlocks only their own slot with their own PIN (once assigned by Master).
- **Cryptographic PIN storage:** Plaintext PINs are **never** stored. Every PIN is hashed with **salted `PBKDF2-HMAC-SHA256` (120,000 iterations)** and verified via constant-time `hmac.compare_digest`.
- **Session secret:** Persistent `SECRET_KEY` from `.env` (or auto-generated `.session_secret`, strictly gitignored).
- **Educational Disclaimer Gate:** Every profile must explicitly acknowledge the educational-only disclaimer (`edu_ack = 1`) before adding or modifying holdings.
- **Portfolio Mode Overlay on `/home`:** Toggle **Portfolio Mode** directly in the Home view bar to display a live **Total Portfolio Summary Banner** (by currency) plus per-card owned shares, broker, market value, and unrealized P&L badges.

### 33 Global Brokers Supported (`GLOBAL_BROKERS`)

| Region | Brokers |
| :--- | :--- |
| **USA / Global** | Interactive Brokers, Charles Schwab, Fidelity, Vanguard, Robinhood, Webull, Morgan Stanley / E\*TRADE, tastytrade |
| **Europe / Germany / UK** | XTB, DEGIRO, Trade Republic, Scalable Capital, Saxo Bank, eToro, comdirect, Consorsbank, IG Group, Trading 212, Swissquote |
| **Poland** | DM BOŚ (Bossa), mBank eMakler, PKO BP Biuro Maklerskie, Santander BM |
| **Japan & Asia** | SBI Securities, Rakuten Securities, Nomura Securities, Monex Securities, Matsui Securities, Moomoo / Futu |
| **Crypto** | Binance, Coinbase, Kraken, Other / Self-Custody |

---

## 3. End-of-Day Gmail Summary (SMTP TLS)

Each profile can store an optional email address and trigger an instant HTML + plaintext report (**Send Summary Now**) or receive an automatic daily digest at `EMAIL_SCHEDULE_TIME` (default `22:15` `Europe/Warsaw`).

Configure in `.env` (never commit `.env`!):

```env
MASTER_PIN=1234
SECRET_KEY=replace-with-a-long-random-string
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your.account@gmail.com
SMTP_APP_PASSWORD=xxxx-xxxx-xxxx-xxxx
SMTP_FROM=your.account@gmail.com
EMAIL_SCHEDULE_TIME=22:15
```

> **Security:** Always generate a dedicated **16-character Gmail App Password** (Google Account → Security → 2-Step Verification → App passwords). Never place your main Gmail login password in `.env`.
