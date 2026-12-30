#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <numeric>
#include <string>
#include <vector>

namespace smt {

/**
 * Multi-indicator quantitative feature extractor and risk analytics toolkit (C++20 STL).
 * Computes Bollinger Bands, MACD, Stochastic Oscillator, VWAP, OBV, Z-Score,
 * Internal Bar Strength (IBS), SMA regimes, Sharpe/Sortino, Max Drawdown,
 * and classical multi-bar candlestick pattern recognition.
 */

struct BollingerResult {
    double middle = 0.0;
    double upper = 0.0;
    double lower = 0.0;
    double bandwidth_pct = 0.0;
    double percent_b = 0.5;
};

struct MacdResult {
    double macd = 0.0;
    double signal = 0.0;
    double histogram = 0.0;
};

struct StochasticResult {
    double k = 50.0;
    double d = 50.0;
};

struct RiskMetrics {
    double total_return_pct = 0.0;
    double annualized_vol_pct = 0.0;
    double sharpe = 0.0;
    double sortino = 0.0;
    double max_drawdown_pct = 0.0;
    double calmar = 0.0;
};

struct SmaRegimeResult {
    double sma50 = 0.0;
    double sma150 = 0.0;
    double sma200 = 0.0;
    int score = 0; // 0..3
    bool valid = false;
};

inline double compute_sma(const std::vector<double>& vals, std::size_t period) {
    if (vals.size() < period || period == 0) return 0.0;
    double sum = 0.0;
    for (std::size_t i = vals.size() - period; i < vals.size(); ++i) sum += vals[i];
    return sum / static_cast<double>(period);
}

inline std::vector<double> compute_ema_series(const std::vector<double>& vals, std::size_t period) {
    std::vector<double> out;
    if (vals.empty() || period == 0) return out;
    out.resize(vals.size());
    const double alpha = 2.0 / (static_cast<double>(period) + 1.0);
    out[0] = vals[0];
    for (std::size_t i = 1; i < vals.size(); ++i) {
        out[i] = alpha * vals[i] + (1.0 - alpha) * out[i - 1];
    }
    return out;
}

inline double compute_stddev(const std::vector<double>& vals, std::size_t start, std::size_t count) {
    if (count < 2 || start + count > vals.size()) return 0.0;
    double mean = 0.0;
    for (std::size_t i = start; i < start + count; ++i) mean += vals[i];
    mean /= static_cast<double>(count);
    double acc = 0.0;
    for (std::size_t i = start; i < start + count; ++i) {
        const double d = vals[i] - mean;
        acc += d * d;
    }
    return std::sqrt(acc / static_cast<double>(count - 1));
}

inline BollingerResult compute_bollinger(const std::vector<double>& closes, std::size_t period = 20, double mult = 2.0) {
    BollingerResult r;
    if (closes.size() < period || period < 2) return r;
    const std::size_t start = closes.size() - period;
    const double mid = compute_sma(closes, period);
    const double sd = compute_stddev(closes, start, period);
    r.middle = mid;
    r.upper = mid + mult * sd;
    r.lower = mid - mult * sd;
    r.bandwidth_pct = mid > 1e-12 ? ((r.upper - r.lower) / mid) * 100.0 : 0.0;
    const double span = r.upper - r.lower;
    r.percent_b = span > 1e-12 ? (closes.back() - r.lower) / span : 0.5;
    return r;
}

inline MacdResult compute_macd(const std::vector<double>& closes, std::size_t fast = 12, std::size_t slow = 26, std::size_t sig = 9) {
    MacdResult r;
    if (closes.size() < slow + sig) return r;
    const auto ema_fast = compute_ema_series(closes, fast);
    const auto ema_slow = compute_ema_series(closes, slow);
    std::vector<double> macd_line(closes.size(), 0.0);
    for (std::size_t i = 0; i < closes.size(); ++i) macd_line[i] = ema_fast[i] - ema_slow[i];
    const auto sig_line = compute_ema_series(macd_line, sig);
    r.macd = macd_line.back();
    r.signal = sig_line.back();
    r.histogram = r.macd - r.signal;
    return r;
}

inline StochasticResult compute_stochastic(
    const std::vector<double>& highs,
    const std::vector<double>& lows,
    const std::vector<double>& closes,
    std::size_t k_period = 14,
    std::size_t d_smooth = 3
) {
    StochasticResult r;
    const std::size_t n = closes.size();
    if (n < k_period + d_smooth) return r;
    std::vector<double> k_vals;
    k_vals.reserve(d_smooth);
    for (std::size_t end = n - d_smooth + 1; end <= n; ++end) {
        double hh = highs[end - k_period];
        double ll = lows[end - k_period];
        for (std::size_t i = end - k_period + 1; i < end; ++i) {
            hh = std::max(hh, highs[i]);
            ll = std::min(ll, lows[i]);
        }
        const double span = hh - ll;
        const double k = span > 1e-12 ? ((closes[end - 1] - ll) / span) * 100.0 : 50.0;
        k_vals.push_back(k);
    }
    r.k = k_vals.back();
    double sum = 0.0;
    for (double v : k_vals) sum += v;
    r.d = sum / static_cast<double>(k_vals.size());
    return r;
}

inline double compute_vwap(
    const std::vector<double>& highs,
    const std::vector<double>& lows,
    const std::vector<double>& closes,
    const std::vector<double>& volumes
) {
    double pv = 0.0;
    double v_sum = 0.0;
    const std::size_t n = closes.size();
    for (std::size_t i = 0; i < n; ++i) {
        const double tp = (highs[i] + lows[i] + closes[i]) / 3.0;
        const double v = std::max(0.0, volumes[i]);
        pv += tp * v;
        v_sum += v;
    }
    return v_sum > 1e-12 ? (pv / v_sum) : (n ? closes.back() : 0.0);
}

inline double compute_obv(const std::vector<double>& closes, const std::vector<double>& volumes) {
    double obv = 0.0;
    for (std::size_t i = 1; i < closes.size(); ++i) {
        if (closes[i] > closes[i - 1]) obv += volumes[i];
        else if (closes[i] < closes[i - 1]) obv -= volumes[i];
    }
    return obv;
}

inline double compute_zscore(const std::vector<double>& closes, std::size_t period = 20) {
    if (closes.size() < period || period < 2) return 0.0;
    const double mid = compute_sma(closes, period);
    const double sd = compute_stddev(closes, closes.size() - period, period);
    return sd > 1e-12 ? (closes.back() - mid) / sd : 0.0;
}

inline double compute_ibs(double high, double low, double close) noexcept {
    const double span = high - low;
    return span > 1e-12 ? std::clamp((close - low) / span, 0.0, 1.0) : 0.5;
}

inline SmaRegimeResult compute_sma_regime(const std::vector<double>& closes) {
    SmaRegimeResult r;
    if (closes.size() < 200) return r;
    r.valid = true;
    r.sma50 = compute_sma(closes, 50);
    r.sma150 = compute_sma(closes, 150);
    r.sma200 = compute_sma(closes, 200);
    const double px = closes.back();
    r.score = (px > r.sma50 ? 1 : 0) + (px > r.sma150 ? 1 : 0) + (px > r.sma200 ? 1 : 0);
    return r;
}

inline RiskMetrics compute_risk_metrics(const std::vector<double>& equity, double periods_per_year = 252.0) {
    RiskMetrics m;
    if (equity.size() < 3 || !(equity.front() > 0.0)) return m;
    m.total_return_pct = ((equity.back() - equity.front()) / equity.front()) * 100.0;

    std::vector<double> rets;
    rets.reserve(equity.size() - 1);
    double peak = equity[0];
    double max_dd = 0.0;
    for (std::size_t i = 1; i < equity.size(); ++i) {
        if (equity[i] > peak) peak = equity[i];
        if (peak > 0.0) max_dd = std::max(max_dd, (peak - equity[i]) / peak);
        if (equity[i - 1] > 0.0) rets.push_back((equity[i] - equity[i - 1]) / equity[i - 1]);
    }
    m.max_drawdown_pct = max_dd * 100.0;
    if (rets.size() < 2) return m;

    double mean = 0.0;
    for (double r : rets) mean += r;
    mean /= static_cast<double>(rets.size());

    double var = 0.0;
    double down_var = 0.0;
    std::size_t down_n = 0;
    for (double r : rets) {
        const double d = r - mean;
        var += d * d;
        if (r < 0.0) { down_var += r * r; ++down_n; }
    }
    const double sd = std::sqrt(var / static_cast<double>(rets.size() - 1));
    const double down_sd = down_n ? std::sqrt(down_var / static_cast<double>(down_n)) : 0.0;
    const double ann = std::sqrt(periods_per_year);

    m.annualized_vol_pct = sd * ann * 100.0;
    if (sd > 1e-12) m.sharpe = (mean / sd) * ann;
    if (down_sd > 1e-12) m.sortino = (mean / down_sd) * ann;
    if (m.max_drawdown_pct > 1e-9) m.calmar = m.total_return_pct / m.max_drawdown_pct;
    return m;
}

inline double pearson_correlation(const std::vector<double>& x, const std::vector<double>& y) {
    const std::size_t n = std::min(x.size(), y.size());
    if (n < 3) return 0.0;
    double mx = 0.0, my = 0.0;
    for (std::size_t i = 0; i < n; ++i) { mx += x[i]; my += y[i]; }
    mx /= static_cast<double>(n);
    my /= static_cast<double>(n);
    double num = 0.0, dx2 = 0.0, dy2 = 0.0;
    for (std::size_t i = 0; i < n; ++i) {
        const double dx = x[i] - mx;
        const double dy = y[i] - my;
        num += dx * dy;
        dx2 += dx * dx;
        dy2 += dy * dy;
    }
    const double denom = std::sqrt(dx2 * dy2);
    return denom > 1e-12 ? (num / denom) : 0.0;
}

inline std::string detect_multibar_pattern(
    const std::vector<double>& o,
    const std::vector<double>& h,
    const std::vector<double>& l,
    const std::vector<double>& c
) {
    const std::size_t n = c.size();
    if (n == 0) return "NONE";

    auto body = [&](std::size_t i) { return std::abs(c[i] - o[i]); };
    auto range = [&](std::size_t i) { return std::max(0.0, h[i] - l[i]); };
    auto bull = [&](std::size_t i) { return c[i] > o[i]; };
    auto bear = [&](std::size_t i) { return c[i] < o[i]; };

    if (n >= 3) {
        const std::size_t a = n - 3, b = n - 2, d = n - 1;
        // Three White Soldiers
        if (bull(a) && bull(b) && bull(d) && c[b] > c[a] && c[d] > c[b] &&
            body(a) > 0.5 * range(a) && body(b) > 0.5 * range(b) && body(d) > 0.5 * range(d)) {
            return "THREE_WHITE_SOLDIERS";
        }
        // Three Black Crows
        if (bear(a) && bear(b) && bear(d) && c[b] < c[a] && c[d] < c[b] &&
            body(a) > 0.5 * range(a) && body(b) > 0.5 * range(b) && body(d) > 0.5 * range(d)) {
            return "THREE_BLACK_CROWS";
        }
        // Morning Star
        if (bear(a) && body(a) > 0.5 * range(a) && body(b) < 0.3 * range(b) &&
            bull(d) && c[d] > (o[a] + c[a]) * 0.5) {
            return "MORNING_STAR";
        }
        // Evening Star
        if (bull(a) && body(a) > 0.5 * range(a) && body(b) < 0.3 * range(b) &&
            bear(d) && c[d] < (o[a] + c[a]) * 0.5) {
            return "EVENING_STAR";
        }
    }

    if (n >= 2) {
        const std::size_t p = n - 2, cur = n - 1;
        if (bear(p) && bull(cur) && c[cur] > o[p] && o[cur] < c[p]) return "BULLISH_ENGULFING";
        if (bull(p) && bear(cur) && c[cur] < o[p] && o[cur] > c[p]) return "BEARISH_ENGULFING";
        if (bear(p) && bull(cur) && o[cur] > c[p] && c[cur] < o[p]) return "BULLISH_HARAMI";
        if (bull(p) && bear(cur) && o[cur] < c[p] && c[cur] > o[p]) return "BEARISH_HARAMI";
    }

    const std::size_t i = n - 1;
    const double rng = range(i);
    const double bdy = body(i);
    const double up_wick = std::max(0.0, h[i] - std::max(o[i], c[i]));
    const double lo_wick = std::max(0.0, std::min(o[i], c[i]) - l[i]);
    if (rng > 1e-12 && bdy / rng < 0.10) {
        if (lo_wick > 0.65 * rng) return "DRAGONFLY_DOJI";
        if (up_wick > 0.65 * rng) return "GRAVESTONE_DOJI";
        return "DOJI";
    }
    if (bdy > 1e-12 && lo_wick > 2.0 * bdy && up_wick < 0.35 * bdy) return "HAMMER";
    if (bdy > 1e-12 && up_wick > 2.0 * bdy && lo_wick < 0.35 * bdy) return "SHOOTING_STAR";
    return "NONE";
}

} // namespace smt
