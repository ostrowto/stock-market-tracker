// Stock Market Tracker — High-Speed Quantitative Candle Projection Engine (C++20)
// Architecture:
//   1. Cache-friendly Structure-of-Arrays (SoA) OHLCV series loaded from stdin CSV
//   2. Feature Engineering: body size, wicks, body ratio, log-returns, EMA(9/21), RSI(14), ATR(14)
//   3. Price Action Pattern Recognition: Hammer, Shooting Star, Bullish/Bearish Engulfing, Doji
//   4. Non-stationary Log-Return Ridge Drift + Volatility Cone Projection (+1, +5, +15 bars)
//   5. JSON output to stdout with microsecond execution timing
//
// Build:
//   g++ -O3 -std=c++20 -Wall -Wextra candle_engine.cpp -o candle_engine
// Input (stdin, one bar per line, header optional):
//   open,high,low,close,volume

#include <algorithm>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

struct OhlcvSoA {
    std::vector<double> open;
    std::vector<double> high;
    std::vector<double> low;
    std::vector<double> close;
    std::vector<double> volume;

    void reserve(size_t n) {
        open.reserve(n);
        high.reserve(n);
        low.reserve(n);
        close.reserve(n);
        volume.reserve(n);
    }

    size_t size() const noexcept { return close.size(); }
};

struct CandleFeatures {
    double body_size = 0.0;
    double range_size = 0.0;
    double upper_shadow = 0.0;
    double lower_shadow = 0.0;
    double body_ratio = 0.0;
    bool is_bullish = false;
};

static CandleFeatures extract_features(double o, double h, double l, double c) {
    CandleFeatures f;
    f.is_bullish = c >= o;
    f.body_size = std::abs(c - o);
    f.range_size = std::max(0.0, h - l);
    f.upper_shadow = std::max(0.0, h - std::max(o, c));
    f.lower_shadow = std::max(0.0, std::min(o, c) - l);
    f.body_ratio = (f.range_size > 1e-12) ? (f.body_size / f.range_size) : 0.0;
    return f;
}

static std::vector<double> calc_ema(const std::vector<double>& values, int period) {
    std::vector<double> out(values.size(), 0.0);
    if (values.empty() || period <= 0) return out;
    const double alpha = 2.0 / (static_cast<double>(period) + 1.0);
    out[0] = values[0];
    for (size_t i = 1; i < values.size(); ++i) {
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1];
    }
    return out;
}

static double calc_rsi(const std::vector<double>& close, int period) {
    if (close.size() <= static_cast<size_t>(period)) return 50.0;
    double gains = 0.0, losses = 0.0;
    for (size_t i = close.size() - static_cast<size_t>(period); i < close.size(); ++i) {
        const double diff = close[i] - close[i - 1];
        if (diff > 0.0) gains += diff;
        else losses -= diff;
    }
    const double avg_gain = gains / static_cast<double>(period);
    const double avg_loss = losses / static_cast<double>(period);
    if (avg_loss <= 1e-12) return (avg_gain > 0.0) ? 100.0 : 50.0;
    const double rs = avg_gain / avg_loss;
    return 100.0 - (100.0 / (1.0 + rs));
}

static double calc_atr(const OhlcvSoA& s, int period) {
    const size_t n = s.size();
    if (n < 2) return 0.0;
    const size_t start = (n > static_cast<size_t>(period)) ? (n - static_cast<size_t>(period)) : 1;
    double tr_sum = 0.0;
    size_t count = 0;
    for (size_t i = start; i < n; ++i) {
        const double tr1 = s.high[i] - s.low[i];
        const double tr2 = std::abs(s.high[i] - s.close[i - 1]);
        const double tr3 = std::abs(s.low[i] - s.close[i - 1]);
        tr_sum += std::max({tr1, tr2, tr3});
        ++count;
    }
    return (count > 0) ? (tr_sum / static_cast<double>(count)) : 0.0;
}

static std::string detect_pattern(const OhlcvSoA& s) {
    const size_t n = s.size();
    if (n == 0) return "NONE";
    const auto f = extract_features(s.open[n - 1], s.high[n - 1], s.low[n - 1], s.close[n - 1]);

    if (f.range_size > 1e-12 && f.body_ratio < 0.12) {
        return "DOJI";
    }
    if (f.body_size > 1e-12 && f.lower_shadow > 2.0 * f.body_size && f.upper_shadow < 0.35 * f.body_size) {
        return "HAMMER";
    }
    if (f.body_size > 1e-12 && f.upper_shadow > 2.0 * f.body_size && f.lower_shadow < 0.35 * f.body_size) {
        return "SHOOTING_STAR";
    }
    if (n >= 2) {
        const auto p = extract_features(s.open[n - 2], s.high[n - 2], s.low[n - 2], s.close[n - 2]);
        if (!p.is_bullish && f.is_bullish && s.close[n - 1] > s.open[n - 2] && s.open[n - 1] < s.close[n - 2]) {
            return "BULLISH_ENGULFING";
        }
        if (p.is_bullish && !f.is_bullish && s.close[n - 1] < s.open[n - 2] && s.open[n - 1] > s.close[n - 2]) {
            return "BEARISH_ENGULFING";
        }
    }
    return "NONE";
}

static OhlcvSoA load_csv_stdin() {
    OhlcvSoA s;
    s.reserve(256);
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        if (line[0] == 'o' || line[0] == 'O' || line[0] == '#') continue;
        std::stringstream ss(line);
        std::string tok;
        double vals[5] = {0.0, 0.0, 0.0, 0.0, 0.0};
        int idx = 0;
        bool ok = true;
        while (std::getline(ss, tok, ',') && idx < 5) {
            try {
                vals[idx++] = std::stod(tok);
            } catch (...) {
                ok = false;
                break;
            }
        }
        if (ok && idx >= 4 && vals[3] > 0.0) {
            s.open.push_back(vals[0]);
            s.high.push_back(vals[1]);
            s.low.push_back(vals[2]);
            s.close.push_back(vals[3]);
            s.volume.push_back(idx >= 5 ? vals[4] : 0.0);
        }
    }
    return s;
}

int main() {
    const auto t0 = std::chrono::steady_clock::now();
    const OhlcvSoA s = load_csv_stdin();
    const size_t n = s.size();

    if (n < 5) {
        std::cout << "{\"available\":false,\"engine\":\"cpp20\",\"reason\":\"insufficient_bars\",\"bars\":" << n << "}\n";
        return 0;
    }

    const auto ema9 = calc_ema(s.close, 9);
    const auto ema21 = calc_ema(s.close, 21);
    const double rsi14 = calc_rsi(s.close, 14);
    const double atr14 = calc_atr(s, 14);
    const double last_close = s.close.back();
    const auto feat = extract_features(s.open.back(), s.high.back(), s.low.back(), last_close);
    const std::string pattern = detect_pattern(s);

    // Log-returns (stationary representation for forecasting)
    std::vector<double> lr;
    lr.reserve(n - 1);
    for (size_t i = 1; i < n; ++i) {
        if (s.close[i - 1] > 0.0 && s.close[i] > 0.0) {
            lr.push_back(std::log(s.close[i] / s.close[i - 1]));
        }
    }

    const size_t w = std::min(lr.size(), static_cast<size_t>(60));
    const size_t off = lr.size() - w;
    double mean_lr = 0.0;
    for (size_t i = off; i < lr.size(); ++i) mean_lr += lr[i];
    mean_lr /= static_cast<double>(std::max<size_t>(1, w));

    double var_lr = 0.0;
    for (size_t i = off; i < lr.size(); ++i) {
        const double d = lr[i] - mean_lr;
        var_lr += d * d;
    }
    const double sigma_lr = (w > 1) ? std::sqrt(var_lr / static_cast<double>(w - 1)) : 0.0;

    // EMA slope contribution (damped Ridge-style shrinkage to prevent overfitting)
    const double ema_spread_lr = (ema21.back() > 0.0) ? std::log(ema9.back() / ema21.back()) * 0.12 : 0.0;
    double pattern_bias = 0.0;
    if (pattern == "HAMMER" || pattern == "BULLISH_ENGULFING") pattern_bias = 0.25 * sigma_lr;
    else if (pattern == "SHOOTING_STAR" || pattern == "BEARISH_ENGULFING") pattern_bias = -0.25 * sigma_lr;

    // Shrunk drift per candle (λ regularization toward zero)
    const double mu_hat = 0.55 * mean_lr + 0.30 * (ema_spread_lr / 10.0) + pattern_bias;

    auto project = [&](int h) {
        const double dh = static_cast<double>(h);
        const double pred = last_close * std::exp(mu_hat * dh);
        const double band = sigma_lr * std::sqrt(dh);
        const double lo = last_close * std::exp(mu_hat * dh - band);
        const double hi = last_close * std::exp(mu_hat * dh + band);
        const double chg_pct = (pred - last_close) / last_close * 100.0;
        std::ostringstream os;
        os << std::fixed << std::setprecision(4)
           << "{\"horizon\":" << h
           << ",\"price\":" << pred
           << ",\"low_1sigma\":" << lo
           << ",\"high_1sigma\":" << hi
           << ",\"delta_pct\":" << std::setprecision(3) << chg_pct << "}";
        return os.str();
    };

    std::string signal = "NEUTRAL";
    int score = 0;
    if (ema9.back() > ema21.back()) ++score; else --score;
    if (last_close > ema9.back()) ++score; else --score;
    if (pattern == "HAMMER" || pattern == "BULLISH_ENGULFING") score += 2;
    if (pattern == "SHOOTING_STAR" || pattern == "BEARISH_ENGULFING") score -= 2;
    if (rsi14 < 32.0) ++score;
    if (rsi14 > 68.0) --score;
    if (score >= 2) signal = "BULLISH_BIAS";
    else if (score <= -2) signal = "BEARISH_BIAS";

    const auto t1 = std::chrono::steady_clock::now();
    const double elapsed_us = std::chrono::duration<double, std::micro>(t1 - t0).count();

    std::cout << std::fixed << std::setprecision(4)
              << "{\"available\":true"
              << ",\"engine\":\"cpp20-native\""
              << ",\"bars\":" << n
              << ",\"elapsed_us\":" << std::setprecision(1) << elapsed_us
              << ",\"last_close\":" << std::setprecision(4) << last_close
              << ",\"ema9\":" << ema9.back()
              << ",\"ema21\":" << ema21.back()
              << ",\"rsi14\":" << std::setprecision(2) << rsi14
              << ",\"atr14\":" << std::setprecision(4) << atr14
              << ",\"sigma_log_return_pct\":" << std::setprecision(3) << (sigma_lr * 100.0)
              << ",\"drift_bp_per_bar\":" << std::setprecision(2) << (mu_hat * 10000.0)
              << ",\"pattern\":\"" << pattern << "\""
              << ",\"signal\":\"" << signal << "\""
              << ",\"score\":" << score
              << ",\"features\":{\"body_size\":" << std::setprecision(4) << feat.body_size
              << ",\"upper_shadow\":" << feat.upper_shadow
              << ",\"lower_shadow\":" << feat.lower_shadow
              << ",\"body_ratio_pct\":" << std::setprecision(1) << (feat.body_ratio * 100.0)
              << ",\"is_bullish\":" << (feat.is_bullish ? "true" : "false") << "}"
              << ",\"projections\":[" << project(1) << "," << project(5) << "," << project(15) << "]}\n";
    return 0;
}
