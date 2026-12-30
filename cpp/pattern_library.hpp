#pragma once

#include "pattern_scanner.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

/**
 * Clean-room C++20 candlestick pattern library (v6.7).
 *
 * Single source of truth shared by:
 *   - pattern_monitor.cpp (live read-only preview CLI)
 *   - cpp/tests/test_patterns.cpp (standalone unit test suite)
 *   - upcoming v6.8 historical effectiveness engine & v6.9 cross-market scanner
 *
 * Key engineering features:
 *   - O(N) SoA indicator cache: EMA(20/50), SMA(50/200), Wilder ATR(14), Vol SMA(20)
 *   - 35 classical 1/2/3/5-bar patterns ordered from most specific to most general
 *   - Configurable trend context: EMA20/EMA50 (intraday) or SMA50/SMA200 (swing)
 *   - Composite 0..100 confluence score (base weight + trend + volume + ATR expansion)
 *   - Zero external dependencies, safe on flat / zero-volume / short series
 *
 * Conceptual references (MIT License, see root LICENSE):
 *   - przemyslawbak/OHLC_Candlestick_Patterns
 *   - RauchenwaldC/motivewave-candlestick-pattern-study
 */

namespace smt::patterns {

constexpr int kCatalogSize = 35;

enum class TrendMode {
    Ema20_50,
    Sma50_200,
};

inline const char* trend_mode_label(TrendMode mode) {
    return (mode == TrendMode::Sma50_200) ? "SMA50/200" : "EMA20/50";
}

inline const char* trend_mode_key(TrendMode mode) {
    return (mode == TrendMode::Sma50_200) ? "sma" : "ema";
}

struct PatternSpec {
    const char* name;
    int direction;     // +1 bullish, -1 bearish, 0 neutral/indecision
    int bars;          // 1, 2, 3, or 5
    bool is_reversal;
    int base_weight;   // 32..56 prior strength before context bonuses
};

inline constexpr std::array<PatternSpec, kCatalogSize> kCatalog = {{
    // 5-bar (2)
    {"RISING_THREE_METHODS",   1, 5, false, 56},
    {"FALLING_THREE_METHODS", -1, 5, false, 56},
    // 3-bar (12)
    {"ABANDONED_BABY_BULL",    1, 3, true,  56},
    {"ABANDONED_BABY_BEAR",   -1, 3, true,  56},
    {"MORNING_DOJI_STAR",      1, 3, true,  54},
    {"EVENING_DOJI_STAR",     -1, 3, true,  54},
    {"MORNING_STAR",           1, 3, true,  50},
    {"EVENING_STAR",          -1, 3, true,  50},
    {"THREE_WHITE_SOLDIERS",   1, 3, false, 52},
    {"THREE_BLACK_CROWS",     -1, 3, false, 52},
    {"THREE_INSIDE_UP",        1, 3, true,  48},
    {"THREE_INSIDE_DOWN",     -1, 3, true,  48},
    {"THREE_OUTSIDE_UP",       1, 3, true,  50},
    {"THREE_OUTSIDE_DOWN",    -1, 3, true,  50},
    // 2-bar (10)
    {"BULLISH_ENGULFING",      1, 2, true,  46},
    {"BEARISH_ENGULFING",     -1, 2, true,  46},
    {"PIERCING_LINE",          1, 2, true,  44},
    {"DARK_CLOUD_COVER",      -1, 2, true,  44},
    {"BULLISH_HARAMI",         1, 2, true,  40},
    {"BEARISH_HARAMI",        -1, 2, true,  40},
    {"TWEEZER_BOTTOM",         1, 2, true,  42},
    {"TWEEZER_TOP",           -1, 2, true,  42},
    {"OUTSIDE_BAR",            0, 2, false, 36},
    {"INSIDE_BAR",             0, 2, false, 34},
    // 1-bar (11)
    {"DRAGONFLY_DOJI",         1, 1, true,  40},
    {"GRAVESTONE_DOJI",       -1, 1, true,  40},
    {"LONG_LEGGED_DOJI",       0, 1, false, 34},
    {"DOJI",                   0, 1, false, 32},
    {"BULLISH_MARUBOZU",       1, 1, false, 44},
    {"BEARISH_MARUBOZU",      -1, 1, false, 44},
    {"HAMMER",                 1, 1, true,  42},
    {"HANGING_MAN",           -1, 1, true,  39},
    {"INVERTED_HAMMER",        1, 1, true,  39},
    {"SHOOTING_STAR",         -1, 1, true,  42},
    {"SPINNING_TOP",           0, 1, false, 32},
}};

struct OhlcSoA {
    std::vector<double> o;
    std::vector<double> h;
    std::vector<double> l;
    std::vector<double> c;
    std::vector<double> v;

    std::size_t size() const noexcept { return c.size(); }
    void reserve(std::size_t n) {
        o.reserve(n);
        h.reserve(n);
        l.reserve(n);
        c.reserve(n);
        v.reserve(n);
    }
    void push(double op, double hi, double lo, double cl, double vo = 0.0) {
        o.push_back(op);
        h.push_back(hi);
        l.push_back(lo);
        c.push_back(cl);
        v.push_back(vo);
    }
    void trim_tail(std::size_t max_window) {
        if (c.size() <= max_window) return;
        const auto drop = static_cast<std::ptrdiff_t>(c.size() - max_window);
        o.erase(o.begin(), o.begin() + drop);
        h.erase(h.begin(), h.begin() + drop);
        l.erase(l.begin(), l.begin() + drop);
        c.erase(c.begin(), c.begin() + drop);
        v.erase(v.begin(), v.begin() + drop);
    }
};

struct IndicatorCache {
    std::vector<double> ema20;
    std::vector<double> ema50;
    std::vector<double> sma50;
    std::vector<double> sma200;
    std::vector<double> atr14;
    std::vector<double> vol_sma20;
    bool has_volume = false;
};

struct PatternHit {
    std::size_t idx = 0;
    std::size_t offset_from_end = 0;
    const char* name = "";
    int direction = 0;
    int bars = 1;
    bool is_reversal = false;
    bool trend_matched = false;
    double body_ratio = 0.0;
    double atr_ratio = 0.0;
    double vol_ratio = 0.0;
    bool vol_confirmed = false;
    int score = 0;
};

struct ScanResult {
    bool available = false;
    const char* reason = "";
    std::size_t bars = 0;
    TrendMode trend_mode = TrendMode::Ema20_50;
    int current_trend = 0;
    double fast_ma = 0.0;
    double slow_ma = 0.0;
    double last_atr14 = 0.0;
    bool has_volume = false;
    long long elapsed_us = 0;
    std::vector<PatternHit> hits;
};

namespace detail {

inline double body_at(const OhlcSoA& s, std::size_t i) noexcept {
    return std::fabs(s.c[i] - s.o[i]);
}
inline double range_at(const OhlcSoA& s, std::size_t i) noexcept {
    return std::max(0.0, s.h[i] - s.l[i]);
}
inline bool is_bull(const OhlcSoA& s, std::size_t i) noexcept { return s.c[i] > s.o[i]; }
inline bool is_bear(const OhlcSoA& s, std::size_t i) noexcept { return s.c[i] < s.o[i]; }
inline double upper_wick(const OhlcSoA& s, std::size_t i) noexcept {
    return std::max(0.0, s.h[i] - std::max(s.o[i], s.c[i]));
}
inline double lower_wick(const OhlcSoA& s, std::size_t i) noexcept {
    return std::max(0.0, std::min(s.o[i], s.c[i]) - s.l[i]);
}
inline bool is_doji_bar(const OhlcSoA& s, std::size_t i) noexcept {
    const double rng = range_at(s, i);
    return rng > 1e-12 && (body_at(s, i) / rng) < 0.10;
}

inline std::vector<double> compute_sma_series(const std::vector<double>& vals, std::size_t period) {
    const std::size_t n = vals.size();
    std::vector<double> out(n, 0.0);
    if (n == 0 || period == 0) return out;
    double rolling = 0.0;
    for (std::size_t i = 0; i < n; ++i) {
        rolling += vals[i];
        if (i >= period) rolling -= vals[i - period];
        const std::size_t denom = (i + 1 < period) ? (i + 1) : period;
        out[i] = rolling / static_cast<double>(denom);
    }
    return out;
}

inline std::vector<double> compute_atr_series(const OhlcSoA& s, std::size_t period = 14) {
    const std::size_t n = s.size();
    std::vector<double> atr(n, 0.0);
    if (n == 0 || period == 0) return atr;
    atr[0] = range_at(s, 0);
    const double p = static_cast<double>(period);
    for (std::size_t i = 1; i < n; ++i) {
        const double tr1 = s.h[i] - s.l[i];
        const double tr2 = std::fabs(s.h[i] - s.c[i - 1]);
        const double tr3 = std::fabs(s.l[i] - s.c[i - 1]);
        const double tr = std::max({0.0, tr1, tr2, tr3});
        if (i < period) {
            atr[i] = (atr[i - 1] * static_cast<double>(i) + tr) / static_cast<double>(i + 1);
        } else {
            atr[i] = (atr[i - 1] * (p - 1.0) + tr) / p;
        }
    }
    return atr;
}

inline int trend_state_at(const IndicatorCache& ic, TrendMode mode, std::size_t idx) noexcept {
    if (mode == TrendMode::Sma50_200) {
        if (idx < 30 || idx >= ic.sma200.size()) return 0;
        const double fast = ic.sma50[idx];
        const double slow = ic.sma200[idx];
        if (slow <= 1e-12) return 0;
        const double spread_pct = (fast - slow) / slow * 100.0;
        if (spread_pct > 0.10) return 1;
        if (spread_pct < -0.10) return -1;
        return 0;
    }
    if (idx < 15 || idx >= ic.ema50.size()) return 0;
    const double fast = ic.ema20[idx];
    const double slow = ic.ema50[idx];
    if (slow <= 1e-12) return 0;
    const double spread_pct = (fast - slow) / slow * 100.0;
    if (spread_pct > 0.05) return 1;
    if (spread_pct < -0.05) return -1;
    return 0;
}

inline bool check_trend_match(int pattern_dir, bool is_reversal, int prior_trend) noexcept {
    if (pattern_dir == 0) return true;
    if (prior_trend == 0) return false;
    return is_reversal ? (prior_trend == -pattern_dir) : (prior_trend == pattern_dir);
}

inline const PatternSpec* find_spec(const char* name) noexcept {
    for (const auto& sp : kCatalog) {
        // Pointer identity for literal names, with fallback check
        if (sp.name == name) return &sp;
    }
    const std::string_view sv(name);
    for (const auto& sp : kCatalog) {
        if (sv == sp.name) return &sp;
    }
    return nullptr;
}

inline int compute_score(
    int base_weight,
    int direction,
    bool trend_matched,
    int prior_trend,
    bool has_volume,
    double vol_ratio,
    double atr_ratio
) noexcept {
    int score = base_weight;
    if (direction == 0) {
        score += 4;
    } else if (trend_matched) {
        score += 18;
    } else if (prior_trend != 0) {
        score -= 6;
    }

    if (has_volume) {
        if (vol_ratio >= 1.50) score += 14;
        else if (vol_ratio >= 1.20) score += 9;
        else if (vol_ratio >= 0.85) score += 2;
        else if (vol_ratio < 0.60) score -= 5;
    } else {
        score += 5;
    }

    if (atr_ratio >= 1.35) score += 12;
    else if (atr_ratio >= 1.00) score += 7;
    else if (atr_ratio >= 0.70) score += 2;
    else if (atr_ratio < 0.45) score -= 4;

    return std::clamp(score, 5, 99);
}

} // namespace detail

inline IndicatorCache build_indicator_cache(const OhlcSoA& s) {
    IndicatorCache ic;
    ic.ema20 = smt::compute_ema_series(s.c, 20);
    ic.ema50 = smt::compute_ema_series(s.c, 50);
    ic.sma50 = detail::compute_sma_series(s.c, 50);
    ic.sma200 = detail::compute_sma_series(s.c, 200);
    ic.atr14 = detail::compute_atr_series(s, 14);
    ic.vol_sma20 = detail::compute_sma_series(s.v, 20);

    std::size_t nz_vol = 0;
    for (double val : s.v) {
        if (val > 0.0) ++nz_vol;
    }
    ic.has_volume = (nz_vol >= std::min<std::size_t>(5, s.size()));
    return ic;
}

inline PatternHit make_hit(
    const OhlcSoA& s,
    const IndicatorCache& ic,
    TrendMode mode,
    std::size_t i,
    const char* name,
    int prior_trend
) noexcept {
    const auto* sp = detail::find_spec(name);
    const int dir = sp ? sp->direction : 0;
    const int bars = sp ? sp->bars : 1;
    const bool rev = sp ? sp->is_reversal : false;
    const int base = sp ? sp->base_weight : 32;

    const double rng = detail::range_at(s, i);
    const double bdy = detail::body_at(s, i);
    const double br = (rng > 1e-12) ? (bdy / rng) : 0.0;
    const double atr = (i < ic.atr14.size() && ic.atr14[i] > 1e-12) ? ic.atr14[i] : rng;
    const double atr_ratio = (atr > 1e-12) ? (rng / atr) : 1.0;

    double vol_ratio = 0.0;
    bool vol_conf = false;
    if (ic.has_volume && i < ic.vol_sma20.size() && ic.vol_sma20[i] > 1e-12) {
        vol_ratio = s.v[i] / ic.vol_sma20[i];
        vol_conf = (vol_ratio >= 1.20);
    }

    const bool matched = detail::check_trend_match(dir, rev, prior_trend);
    PatternHit ht;
    ht.idx = i;
    ht.offset_from_end = (s.size() - 1) - i;
    ht.name = name;
    ht.direction = dir;
    ht.bars = bars;
    ht.is_reversal = rev;
    ht.trend_matched = matched;
    ht.body_ratio = br;
    ht.atr_ratio = atr_ratio;
    ht.vol_ratio = vol_ratio;
    ht.vol_confirmed = vol_conf;
    ht.score = detail::compute_score(base, dir, matched, prior_trend, ic.has_volume, vol_ratio, atr_ratio);
    (void)mode;
    return ht;
}

inline std::vector<PatternHit> scan_bar(
    const OhlcSoA& s,
    const IndicatorCache& ic,
    TrendMode mode,
    std::size_t i
) {
    using namespace detail;
    std::vector<PatternHit> out;
    const std::size_t n = s.size();
    if (i >= n) return out;

    const double rng = range_at(s, i);
    if (rng <= 1e-12) return out;

    const double bdy = body_at(s, i);
    const double br = bdy / rng;
    const double up_w = upper_wick(s, i);
    const double lo_w = lower_wick(s, i);
    const int prior_trend = trend_state_at(ic, mode, i > 0 ? i - 1 : 0);

    auto emit = [&](const char* name) {
        out.push_back(make_hit(s, ic, mode, i, name, prior_trend));
    };

    // ------------------------------------------------------------
    // 5-bar continuation patterns
    // ------------------------------------------------------------
    if (i >= 4) {
        const std::size_t b0 = i - 4, b1 = i - 3, b2 = i - 2, b3 = i - 1, b4 = i;
        const double r0 = range_at(s, b0);
        const double body0 = body_at(s, b0);
        if (r0 > 1e-12 && body0 > 0.55 * r0 && bdy > 0.55 * rng) {
            // Rising Three Methods: big bull, 3 small pullbacks staying inside b0 range, breakout bull close
            if (is_bull(s, b0) && is_bull(s, b4) && s.c[b4] > s.c[b0] &&
                !is_bull(s, b1) && !is_bull(s, b2) && !is_bull(s, b3) &&
                s.h[b1] <= s.h[b0] && s.h[b2] <= s.h[b0] && s.h[b3] <= s.h[b0] &&
                s.l[b1] >= s.l[b0] && s.l[b2] >= s.l[b0] && s.l[b3] >= s.l[b0] &&
                body_at(s, b1) < 0.65 * body0 && body_at(s, b2) < 0.65 * body0 && body_at(s, b3) < 0.65 * body0) {
                emit("RISING_THREE_METHODS");
            }
            // Falling Three Methods: big bear, 3 small bounces inside b0 range, breakdown bear close
            else if (is_bear(s, b0) && is_bear(s, b4) && s.c[b4] < s.c[b0] &&
                     !is_bear(s, b1) && !is_bear(s, b2) && !is_bear(s, b3) &&
                     s.h[b1] <= s.h[b0] && s.h[b2] <= s.h[b0] && s.h[b3] <= s.h[b0] &&
                     s.l[b1] >= s.l[b0] && s.l[b2] >= s.l[b0] && s.l[b3] >= s.l[b0] &&
                     body_at(s, b1) < 0.65 * body0 && body_at(s, b2) < 0.65 * body0 && body_at(s, b3) < 0.65 * body0) {
                emit("FALLING_THREE_METHODS");
            }
        }
    }

    // ------------------------------------------------------------
    // 3-bar patterns (ordered specific -> general)
    // ------------------------------------------------------------
    if (out.empty() && i >= 2) {
        const std::size_t a = i - 2, b = i - 1, d = i;
        const double ra = range_at(s, a), rb = range_at(s, b);
        const double ba = body_at(s, a), bb = body_at(s, b);
        const double mid_a = (s.o[a] + s.c[a]) * 0.5;
        if (ra > 1e-12 && rb > 1e-12) {
            const bool b_doji = is_doji_bar(s, b);
            // Abandoned Baby (strict wick-isolated doji)
            if (is_bear(s, a) && ba > 0.50 * ra && b_doji &&
                s.h[b] < s.l[a] && s.h[b] < s.l[d] && is_bull(s, d) && s.c[d] > mid_a) {
                emit("ABANDONED_BABY_BULL");
            } else if (is_bull(s, a) && ba > 0.50 * ra && b_doji &&
                       s.l[b] > s.h[a] && s.l[b] > s.h[d] && is_bear(s, d) && s.c[d] < mid_a) {
                emit("ABANDONED_BABY_BEAR");
            }
            // Morning / Evening Doji Star
            else if (is_bear(s, a) && ba > 0.50 * ra && b_doji &&
                     is_bull(s, d) && s.c[d] > mid_a) {
                emit("MORNING_DOJI_STAR");
            } else if (is_bull(s, a) && ba > 0.50 * ra && b_doji &&
                       is_bear(s, d) && s.c[d] < mid_a) {
                emit("EVENING_DOJI_STAR");
            }
            // Morning / Evening Star
            else if (is_bear(s, a) && ba > 0.50 * ra && bb < 0.30 * rb &&
                     is_bull(s, d) && s.c[d] > mid_a) {
                emit("MORNING_STAR");
            } else if (is_bull(s, a) && ba > 0.50 * ra && bb < 0.30 * rb &&
                       is_bear(s, d) && s.c[d] < mid_a) {
                emit("EVENING_STAR");
            }
            // Three White Soldiers / Three Black Crows
            else if (is_bull(s, a) && is_bull(s, b) && is_bull(s, d) &&
                     s.c[b] > s.c[a] && s.c[d] > s.c[b] &&
                     ba > 0.50 * ra && bb > 0.50 * rb && bdy > 0.50 * rng) {
                emit("THREE_WHITE_SOLDIERS");
            } else if (is_bear(s, a) && is_bear(s, b) && is_bear(s, d) &&
                       s.c[b] < s.c[a] && s.c[d] < s.c[b] &&
                       ba > 0.50 * ra && bb > 0.50 * rb && bdy > 0.50 * rng) {
                emit("THREE_BLACK_CROWS");
            }
            // Three Inside Up / Down (confirmed Harami)
            else if (ba > 1e-12 && is_bear(s, a) && is_bull(s, b) &&
                     s.o[b] > s.c[a] && s.c[b] < s.o[a] && bb < 0.70 * ba &&
                     is_bull(s, d) && s.c[d] > s.o[a]) {
                emit("THREE_INSIDE_UP");
            } else if (ba > 1e-12 && is_bull(s, a) && is_bear(s, b) &&
                       s.o[b] < s.c[a] && s.c[b] > s.o[a] && bb < 0.70 * ba &&
                       is_bear(s, d) && s.c[d] < s.o[a]) {
                emit("THREE_INSIDE_DOWN");
            }
            // Three Outside Up / Down (confirmed Engulfing)
            else if (ba > 1e-12 && is_bear(s, a) && is_bull(s, b) &&
                     s.c[b] > s.o[a] && s.o[b] < s.c[a] &&
                     is_bull(s, d) && s.c[d] > s.c[b]) {
                emit("THREE_OUTSIDE_UP");
            } else if (ba > 1e-12 && is_bull(s, a) && is_bear(s, b) &&
                       s.c[b] < s.o[a] && s.o[b] > s.c[a] &&
                       is_bear(s, d) && s.c[d] < s.c[b]) {
                emit("THREE_OUTSIDE_DOWN");
            }
        }
    }

    // ------------------------------------------------------------
    // 2-bar patterns
    // ------------------------------------------------------------
    if (out.empty() && i >= 1) {
        const std::size_t p = i - 1;
        const double rp = range_at(s, p);
        const double bp = body_at(s, p);
        const double mid_p = (s.o[p] + s.c[p]) * 0.5;
        const double atr = (i < ic.atr14.size() && ic.atr14[i] > 1e-12) ? ic.atr14[i] : std::max(rng, rp);
        const double tol = std::max(1e-6, 0.08 * atr);

        if (rp > 1e-12 && bp > 1e-12) {
            if (is_bear(s, p) && is_bull(s, i) && s.c[i] > s.o[p] && s.o[i] < s.c[p]) {
                emit("BULLISH_ENGULFING");
            } else if (is_bull(s, p) && is_bear(s, i) && s.c[i] < s.o[p] && s.o[i] > s.c[p]) {
                emit("BEARISH_ENGULFING");
            } else if (is_bear(s, p) && is_bull(s, i) &&
                       s.o[i] <= s.c[p] && s.c[i] > mid_p && s.c[i] < s.o[p]) {
                emit("PIERCING_LINE");
            } else if (is_bull(s, p) && is_bear(s, i) &&
                       s.o[i] >= s.c[p] && s.c[i] < mid_p && s.c[i] > s.o[p]) {
                emit("DARK_CLOUD_COVER");
            } else if (is_bear(s, p) && is_bull(s, i) && std::fabs(s.l[i] - s.l[p]) <= tol && s.c[i] > s.c[p]) {
                emit("TWEEZER_BOTTOM");
            } else if (is_bull(s, p) && is_bear(s, i) && std::fabs(s.h[i] - s.h[p]) <= tol && s.c[i] < s.c[p]) {
                emit("TWEEZER_TOP");
            } else if (is_bear(s, p) && is_bull(s, i) &&
                       s.o[i] > s.c[p] && s.c[i] < s.o[p] && bdy < 0.70 * bp) {
                emit("BULLISH_HARAMI");
            } else if (is_bull(s, p) && is_bear(s, i) &&
                       s.o[i] < s.c[p] && s.c[i] > s.o[p] && bdy < 0.70 * bp) {
                emit("BEARISH_HARAMI");
            }
        }
        // Check Tweezer even when prior body is tiny
        if (out.empty() && rp > 1e-12) {
            if (is_bear(s, p) && is_bull(s, i) && std::fabs(s.l[i] - s.l[p]) <= tol && s.c[i] > s.c[p]) {
                emit("TWEEZER_BOTTOM");
            } else if (is_bull(s, p) && is_bear(s, i) && std::fabs(s.h[i] - s.h[p]) <= tol && s.c[i] < s.c[p]) {
                emit("TWEEZER_TOP");
            }
        }
    }

    // ------------------------------------------------------------
    // 1-bar specific patterns (prioritized over generic Inside/Outside bar)
    // ------------------------------------------------------------
    if (out.empty()) {
        if (br < 0.10) {
            if (lo_w > 0.65 * rng) emit("DRAGONFLY_DOJI");
            else if (up_w > 0.65 * rng) emit("GRAVESTONE_DOJI");
            else if (up_w > 0.30 * rng && lo_w > 0.30 * rng) emit("LONG_LEGGED_DOJI");
            else emit("DOJI");
        } else if (br >= 0.90) {
            if (is_bull(s, i)) emit("BULLISH_MARUBOZU");
            else if (is_bear(s, i)) emit("BEARISH_MARUBOZU");
        } else if (bdy > 1e-12 && lo_w > 2.0 * bdy && up_w < 0.35 * bdy) {
            emit(prior_trend > 0 ? "HANGING_MAN" : "HAMMER");
        } else if (bdy > 1e-12 && up_w > 2.0 * bdy && lo_w < 0.35 * bdy) {
            emit(prior_trend < 0 ? "INVERTED_HAMMER" : "SHOOTING_STAR");
        } else if (br < 0.30 && up_w > 0.25 * rng && lo_w > 0.25 * rng) {
            emit("SPINNING_TOP");
        }
    }

    // ------------------------------------------------------------
    // 2-bar volatility-structure fallback (Outside / Inside Bar)
    // ------------------------------------------------------------
    if (out.empty() && i >= 1 && range_at(s, i - 1) > 1e-12) {
        const std::size_t p = i - 1;
        if (s.h[i] > s.h[p] && s.l[i] < s.l[p]) {
            emit("OUTSIDE_BAR");
        } else if (s.h[i] < s.h[p] && s.l[i] > s.l[p]) {
            emit("INSIDE_BAR");
        }
    }

    return out;
}

inline ScanResult scan_recent(
    const OhlcSoA& s,
    TrendMode mode = TrendMode::Ema20_50,
    std::size_t scan_bars = 80,
    std::size_t max_hits = 12,
    int min_score = 0
) {
    const auto t0 = std::chrono::steady_clock::now();
    ScanResult res;
    res.bars = s.size();
    res.trend_mode = mode;

    if (s.size() < 5) {
        res.available = false;
        res.reason = "insufficient_bars";
        return res;
    }

    const IndicatorCache ic = build_indicator_cache(s);
    const std::size_t n = s.size();
    res.current_trend = detail::trend_state_at(ic, mode, n - 1);
    res.fast_ma = (mode == TrendMode::Sma50_200) ? ic.sma50.back() : ic.ema20.back();
    res.slow_ma = (mode == TrendMode::Sma50_200) ? ic.sma200.back() : ic.ema50.back();
    res.last_atr14 = ic.atr14.back();
    res.has_volume = ic.has_volume;

    const std::size_t scan_start = (n > scan_bars) ? (n - scan_bars) : 0;
    res.hits.reserve(std::min<std::size_t>(max_hits, 32));
    for (std::size_t i = n; i-- > scan_start; ) {
        auto bar_hits = scan_bar(s, ic, mode, i);
        for (auto& ht : bar_hits) {
            if (ht.score >= min_score) {
                res.hits.push_back(std::move(ht));
                if (res.hits.size() >= max_hits) break;
            }
        }
        if (res.hits.size() >= max_hits) break;
    }

    const auto t1 = std::chrono::steady_clock::now();
    res.elapsed_us = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();
    res.available = true;
    return res;
}

} // namespace smt::patterns
