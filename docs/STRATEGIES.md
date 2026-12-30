# Strategy Playbook & Quantitative Use-Case Scenarios

> 🌍 **README Languages:** [English](../README.md) · [Polski](../README.pl.md) · [Deutsch](../README.de.md)
> 📐 **Architecture & DB:** [docs/ARCHITECTURE.md](ARCHITECTURE.md) · ⚡ **C++20 Engine & Investor Zone:** [docs/CPP_ENGINE.md](CPP_ENGINE.md) · 📜 **Changelog:** [CHANGELOG.md](../CHANGELOG.md)
> 💡 All formulas below match the exact Python implementation inside [`strategies.py`](../strategies.py) and live interactively on **`/strategies`** (in **EN / PL / DE**).

This guide explains the **4 quantitative strategies** inspired by [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest) in clear, accessible language — paired with the exact mathematical formulas, time deltas ($\Delta t$), worked numeric examples, and real-world risk caveats.

> **Disclaimer:** Educational observation and paper-testing only. Not financial advice.

---

## Strategy A — Hourly Time Window + Safety Switch *(Claude Style)*

### Practical Intuition
Evaluates a repeatable daily clock window (e.g., **15:30–17:30 Warsaw time**, US market open) as a systematic process. Before taking the next session's signal, it sums the return of the **last $N$ trades *after* transaction costs** (commissions + spread).
- Cumulative net return > 0 → **`ACTIVE`**: rule stays enabled.
- Cumulative net return ≤ 0 → **`PAUSED`**: circuit breaker halts new entries to prevent continued drawdown until rolling paper performance recovers.

### 🧮 Exact Formula
For every trade $k$ entered at the **open** of the first bar inside $[t_{\text{start}}, t_{\text{end}}]$ and exited at the window close (or intrabar Stop-Loss):

$$r_{\text{gross}}(k) = s \cdot \frac{P_{\text{exit}}(k) - P_{\text{entry}}(k)}{P_{\text{entry}}(k)}, \quad s \in \{+1\text{ (long)}, -1\text{ (short)}\}$$

$$r_{\text{net}}(k) = r_{\text{gross}}(k) - \frac{\text{cost}_{\text{bp}}}{10\,000}$$

$$S_N(k) = \sum_{i = k - N}^{k - 1} r_{\text{net}}(i) \qquad \text{Switch}(k) = \begin{cases} \text{ACTIVE} & \text{if } S_N(k) > 0 \\ \text{PAUSED} & \text{if } S_N(k) \le 0 \end{cases}$$

### ⏱ Time Delta ($\Delta t$) & Parameters
| Parameter | Default | Meaning |
| --- | --- | --- |
| $\Delta t$ bar | `5m` (`1m` / `15m`) | Intraday candle resolution inside the Warsaw clock window |
| Window $[t_{\text{start}}, t_{\text{end}}]$ | `15:30–17:30 PL` | Repeatable daily time slice (zero look-ahead) |
| Safety window $N$ | `20` trades | Lookback count of prior *after-cost* paper signals |
| Round-trip cost | `10 bp` (`0.10%`) | Deducted from every trade (`1 bp = 0.01%`) |

### ✅ Worked Example
- Entry `100.00`, Exit `100.18` (long) → $r_{\text{gross}} = +0.18\% = +18\text{ bp}$.
- Cost $= 10\text{ bp}$ → $r_{\text{net}} = +8\text{ bp}$.
- If your previous 20 trades sum to **$-14\text{ bp}$**, the switch reads **`PAUSED`** — you *track* the trade on paper, but you do **not** take it!

---

## Strategy B — Daily IBS (Internal Bar Strength) + ATR(20) Stop *(Gemini Style)*

### Practical Intuition
**IBS (Internal Bar Strength)** measures where a stock closed within its daily High–Low range:
> Values near `0.0` indicate closing pressure near session lows (potential mean reversion); values near `1.0` indicate persistent buying into the close.

**ATR(20)** quantifies the instrument's average daily volatility range, allowing the stop-loss (`2.5 × ATR(20)`) to adapt to market noise instead of using a fixed arbitrary percentage.

### 🧮 Exact Formula
$$\text{IBS}_t = \frac{\text{Close}_t - \text{Low}_t}{\text{High}_t - \text{Low}_t} \in [0, 1]$$

$$\text{TR}_t = \max\left(\text{High}_t - \text{Low}_t,\; |\text{High}_t - \text{Close}_{t-1}|,\; |\text{Low}_t - \text{Close}_{t-1}|\right)$$

$$\text{ATR}(20)_t = \frac{1}{20} \sum_{i=0}^{19} \text{TR}_{t-i} \qquad P_{\text{stop}} = \text{Close}_t - 2.5 \times \text{ATR}(20)_t$$

### ⏱ Time Delta ($\Delta t$) & Zones
| Zone | Condition | Meaning |
| --- | --- | --- |
| Dip reversion | `IBS < 0.20` | Closed in bottom 20% of daily range |
| Neutral | `0.20 ≤ IBS ≤ 0.80` | Mid-range close |
| Strong momentum | `IBS > 0.80` | Closed in top 20% of daily range |

- **$\Delta t$:** 1 daily bar (`Close`, `High`, `Low`), averaged over **20 trading days** for ATR.
- **Worked example:** `Low = 90`, `High = 100`, `Close = 91` → $\text{IBS} = (91 - 90)/(100 - 90) = 0.10$ (**dip reversion**). If `ATR(20) = 2.40` → $P_{\text{stop}} = 91 - 2.5 \times 2.40 = 85.00$.
- ⚠️ **Gap-Down Caveat:** Checking position size on *yesterday's close* while entering at *today's open* caused a 55.9% drawdown in the AI Trading Contest. Always recalculate risk at the actual opening price!

---

## Strategy C — SMA 50 / 150 / 200 Trend Traffic Light *(Grok Style)*

### Practical Intuition
Three layered simple moving averages classify medium- and long-term trend alignment:
- Fast: **50 trading days** (≈ 2.5 months)
- Medium: **150 trading days** (≈ 7 months)
- Long: **200 trading days** (≈ 10 months)

Each moving average below current price adds 1 point:
- **3/3** → established uptrend (`100%` trend score).
- **2/3** → constructive / transitioning (`67%`).
- **1/3** → weak / cautious (`33%`).
- **0/3** → defensive regime (`0%`).

### 🧮 Exact Formula
$$\text{SMA}_p(t) = \frac{1}{p} \sum_{j=0}^{p-1} \text{Close}(t - j), \quad p \in \{50, 150, 200\}$$

$$\text{Score}(t) = \mathbf{1}\!\left[\text{Close}_t > \text{SMA}_{50}(t)\right] + \mathbf{1}\!\left[\text{Close}_t > \text{SMA}_{150}(t)\right] + \mathbf{1}\!\left[\text{Close}_t > \text{SMA}_{200}(t)\right] \in \{0,1,2,3\}$$

### ⏱ Time Delta ($\Delta t$)
- Daily closes over **50**, **150**, and **200** trading days (auto-cached 30 min per symbol from Yahoo Finance).

---

## Strategy D — Opening Range Breakout (ORB 30m) + Data Gate *(ChatGPT + Claude)*

### Practical Intuition
The **first 30 minutes** of regular trading define the initial balance zone (`High` vs `Low`):
1. **Range filter:** Compare today's opening-range width against the **20-session median** to filter out low-volatility mornings.
2. **Conviction breakout:** Require a solid candle (body $\ge 50\%$ of its total High–Low range) to *close* outside the opening box.
3. **Data Gate (`ready()` check):** Confirm there are **0 missing bars** in the last 12 intervals before evaluating any signal.

### 🧮 Exact Formula
$$\text{OR}_{\text{high}} = \max_{1 \le i \le m} H_i, \qquad \text{OR}_{\text{low}} = \min_{1 \le i \le m} L_i, \qquad \text{Width\%} = \frac{\text{OR}_{\text{high}} - \text{OR}_{\text{low}}}{(\text{OR}_{\text{high}} + \text{OR}_{\text{low}})/2} \times 100$$

$$\text{Breakout Body Ratio} = \frac{|\text{Close} - \text{Open}|}{\text{High} - \text{Low}} \ge 0.50$$

### ⏱ Time Delta ($\Delta t$)
| Resolution | Bars in 30m Box ($m$) | Comparison Baseline |
| --- | ---: | --- |
| `1m` | 30 bars | Median width % of last 20 sessions |
| `5m` | 6 bars | Median width % of last 20 sessions |
| `15m` | 2 bars | Median width % of last 20 sessions |

---

## Use-Case Scenarios in This App

| Scenario | Where to Click | What You See |
| --- | --- | --- |
| **Morning prep before US open (15:00 PL)** | `/home` → **Pinned Charts** + Spotlight | Watch your ★ starred tickers and #1 intraday mover right at the top |
| **Test if an afternoon rule actually pays fees** | `/strategies` → Module A | After-cost equity curve + Claude Safety Switch (`ACTIVE` / `PAUSED`) |
| **Spot oversold dips across 61 global assets** | `/strategies` → Scanner (Fetch Yahoo Daily) | Sortable `IBS`, `ATR(20)%`, `2.5×ATR` stop & `SMA 50/150/200` lights |
| **Check German warrant leverage (`HEBEL`)** | `/details` on `RHM.DE` / `SAP.DE` | Live Onvista `CALL / PUT` count, P/C ratio & top Call/Put leverage |
| **Verify daily data ingestion to MariaDB** | `/home` pill & `/synology` | Exact candles saved today (`1m/5m/15m/1h`), phone vs API split, logs |

---

## Assumptions, Model Limitations & Backtest Caveats

> **Important:** The four strategy concepts adapted here come from [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest) (MIT License). **Read these caveats before trusting any backtest result or model output.** A backtest is not a promise of future returns, and three of the four original contest strategies used leverage (up to `1:30`), which can cause rapid losses.

1. **Fixed Spreads & Zero Slippage:** The original benchmark used one constant spread per market across every hour and year, with no slippage (stop-losses filled at exact stop price unless the market opened beyond it). Real spreads widen around opens, closes, and macro releases.
2. **Commission Sensitivity:** The contest assumed `$3.50` per lot round-trip on FX. Doubling commissions and spreads materially reduces small-edge strategies (Claude dropped from higher returns to `+24.0% / +21.4%` annually, and stopped being profitable at roughly `4×` those costs). Always check your own broker's real fees.
3. **Price-Only Benchmarks (No Dividends):** Both the S&P 500 comparison line and `QQQ` excluded dividends; total returns with dividends would be higher.
4. **LLM Temporal Knowledge (Post-2020 Training Text):** Although the four AIs received no price series after 2020 and had no internet access during the contest, they were trained on text written after 2020 and therefore had general historical awareness of world events.
5. **In-Sample Fitting (2012–2020 Training Years):** Each strategy and its `SIZE_TIMES` multiplier were chosen/calibrated on 2012–2020 data so they looked strong on that window. Only **unseen out-of-sample years** count.
6. **Gap-Down Position-Sizing & Zero-Range Edge Case (Gemini):** Gemini checks its position-size limit using the **prior close**, while the order fills at the **next open**. After a sharp gap down, the filled position can exceed the intended size limit. In the rare case of a zero-range bar (`High == Low`), a Gemini trade can also last **three days instead of two**.
7. **Edges Fade Over Time:** One of Claude's three contest trades stopped working in 2022 and had to be paused automatically by its safety switch. Statistical edges decay as regimes and market microstructure change.
8. **Backtest Engine Scope & Leverage Risk:** The original contest judge (`judge.py`) only supported market orders with stop-losses on a single timeframe per strategy. Our **Stock Market Tracker** implementation is strictly **paper/educational analysis** (no live brokerage execution).

---

## Global Asset Compatibility Test Matrix (Live Verified)

We tested adding **Crypto**, **Asia**, **Middle East**, **China (HKEX, SSE, NYSE ADR)**, and an **iShares Biotechnology ETF** directly against our Yahoo Chart v8 & Options v7 pipeline:

| Asset | Symbol | Exchange / Region | Currency | 1m Bars Loaded | Session Handling | Options / HEBEL |
| --- | --- | --- | --- | ---: | --- | --- |
| **Bitcoin** | `BTC-USD` | `CRYPTO` (24/7 UTC) | `USD` | `7,193` | 24/7 UTC (`BTC-USD` benchmark) | Not available (spot) |
| **Ethereum** | `ETH-USD` | `CRYPTO` (24/7 UTC) | `USD` | `7,193` | 24/7 UTC (`ETH-USD` benchmark) | Not available (spot) |
| **Solana** | `SOL-USD` | `CRYPTO` (24/7 UTC) | `USD` | `7,193` | 24/7 UTC | Not available (spot) |
| **Toyota Motor** | `7203.T` | `TSE` Tokyo (Japan) | `JPY` | `1,611` | `Asia/Tokyo` (`^N225` Nikkei 225) | — |
| **Samsung Electronics** | `005930.KS` | `KRX` Seoul (Korea) | `KRW` | `1,801` | `Asia/Seoul` (`^KS11` KOSPI) | — |
| **Saudi Aramco** | `2222.SR` | `TADAWUL` Riyadh (SA) | `SAR` | `1,501` | `Asia/Riyadh` Sun–Thu (`^TASI.SR`) | — |
| **Tencent Holdings** | `0700.HK` | `HKEX` Hong Kong (China) | `HKD` | `1,474` | `Asia/Hong_Kong` (`^HSI` Hang Seng) | Not available on Yahoo v7 |
| **Kweichow Moutai** | `600519.SS` | `SSE` Shanghai (China A) | `CNY` | `1,191` | `Asia/Shanghai` (`000001.SS` SSE) | Not available on Yahoo v7 |
| **Alibaba (China ADR)** | `BABA` | `NYSE` (US ADR) | `USD` | `2,791` | Full US `PRE/REG/AFTER` (`^IXIC`) | **Live Yahoo OI** (P/C `0.65`) |
| **iShares Biotech ETF** | `IBB` | `NASDAQ` (ETF) | `USD` | `1,667` | Full US `PRE/REG/AFTER` (`^IXIC`) | **Live Yahoo OI** (P/C `1.24`) |

> **Key takeaway:** Adding any Chinese stock (`.HK`, `.SS`, `.SZ`, or US ADR like `BABA`) or sector ETF (`IBB` iShares Biotechnology ETF) works immediately via **`/sources` → Search** — the app automatically resolves the local exchange timezone, benchmark index, currency, and (for US listings/ETFs) live Options OI!

---

*Built with **Antigravity (Google DeepMind)** · Licensed under [MIT](../LICENSE) · Strategy concepts adapted from [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest) (MIT, © 2026 Revelio-Trading).*
