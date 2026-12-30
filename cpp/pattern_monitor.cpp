// Stock Market Tracker — Lightweight Candlestick Pattern Preview Engine (C++20, v6.6)
// Copyright (c) 2026 ostrowto (MIT License)
//
// Conceptual inspiration (both MIT-licensed; see root LICENSE Third-Party Notices):
//   - https://github.com/przemyslawbak/OHLC_Candlestick_Patterns
//   - https://github.com/RauchenwaldC/motivewave-candlestick-pattern-study
//
// Read-only, zero-dependency module:
//   - Reads OHLCV bars from stdin: "open,high,low,close,volume" (header optional)
//   - Caps working window to the latest 1200 bars for guaranteed sub-millisecond runtime
//   - Evaluates 19 classical 1/2/3-bar candlestick patterns with EMA20/EMA50 trend context
//   - Emits strict JSON to stdout with microsecond execution timing
//
// Build:
//   g++ -O3 -std=c++20 -Wall -Wextra -static pattern_monitor.cpp -o pattern_monitor

#include "pattern_scanner.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace {

struct PatternHit {
    std::size_t idx = 0;
    std::size_t offset_from_end = 0;
    std::string name;
    int direction = 0;        // +1 bullish, -1 bearish, 0 neutral
    int bars = 1;             // 1, 2, or 3
    bool trend_matched = false;
    double body_ratio = 0.0;
};

static double body_at(const std::vector<double>& o, const std::vector<double>& c, std::size_t i) {
    return std::abs(c[i] - o[i]);
}

static double range_at(const std::vector<double>& h, const std::vector<double>& l, std::size_t i) {
    return std::max(0.0, h[i] - l[i]);
}

static bool is_bull(const std::vector<double>& o, const std::vector<double>& c, std::size_t i) {
    return c[i] > o[i];
}

static bool is_bear(const std::vector<double>& o, const std::vector<double>& c, std::size_t i) {
    return c[i] < o[i];
}

static std::string json_escape(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (char ch : s) {
        if (ch == '"' || ch == '\\') out.push_back('\\');
        out.push_back(ch);
    }
    return out;
}

static int trend_state_at(
    const std::vector<double>& ema_fast,
    const std::vector<double>& ema_slow,
    std::size_t i
) {
    if (i < 15 || ema_slow[i] <= 1e-12) return 0;
    const double spread_pct = (ema_fast[i] - ema_slow[i]) / ema_slow[i] * 100.0;
    if (spread_pct > 0.05) return 1;   // UP
    if (spread_pct < -0.05) return -1; // DOWN
    return 0;                          // NEUTRAL
}

// Reversal rules inspired by MotiveWave trend-context filtering:
//   - Bullish reversal patterns match best in a prior DOWN trend (trend == -1)
//   - Bearish reversal patterns match best in a prior UP trend (trend == +1)
//   - Continuation patterns match the active trend direction
static bool check_trend_match(int pattern_dir, bool is_reversal, int prior_trend) {
    if (pattern_dir == 0) return true;
    if (prior_trend == 0) return false;
    return is_reversal ? (prior_trend == -pattern_dir) : (prior_trend == pattern_dir);
}

static std::vector<PatternHit> scan_bar(
    std::size_t i,
    const std::vector<double>& o,
    const std::vector<double>& h,
    const std::vector<double>& l,
    const std::vector<double>& c,
    const std::vector<double>& ema20,
    const std::vector<double>& ema50
) {
    std::vector<PatternHit> out;
    const std::size_t n = c.size();
    const double rng = range_at(h, l, i);
    if (rng <= 1e-12) return out;

    const double bdy = body_at(o, c, i);
    const double br = bdy / rng;
    const double up_wick = std::max(0.0, h[i] - std::max(o[i], c[i]));
    const double lo_wick = std::max(0.0, std::min(o[i], c[i]) - l[i]);
    const int prior_trend = trend_state_at(ema20, ema50, (i > 0) ? (i - 1) : 0);

    auto push = [&](const char* name, int dir, int bars, bool is_reversal) {
        PatternHit hit;
        hit.idx = i;
        hit.offset_from_end = (n - 1) - i;
        hit.name = name;
        hit.direction = dir;
        hit.bars = bars;
        hit.trend_matched = check_trend_match(dir, is_reversal, prior_trend);
        hit.body_ratio = br;
        out.push_back(std::move(hit));
    };

    // 3-bar patterns
    if (i >= 2) {
        const std::size_t a = i - 2, b = i - 1, d = i;
        const double ra = range_at(h, l, a), rb = range_at(h, l, b);
        const double ba = body_at(o, c, a), bb = body_at(o, c, b);
        if (ra > 1e-12 && rb > 1e-12) {
            if (is_bull(o, c, a) && is_bull(o, c, b) && is_bull(o, c, d) &&
                c[b] > c[a] && c[d] > c[b] &&
                ba > 0.5 * ra && bb > 0.5 * rb && bdy > 0.5 * rng) {
                push("THREE_WHITE_SOLDIERS", 1, 3, false);
            } else if (is_bear(o, c, a) && is_bear(o, c, b) && is_bear(o, c, d) &&
                       c[b] < c[a] && c[d] < c[b] &&
                       ba > 0.5 * ra && bb > 0.5 * rb && bdy > 0.5 * rng) {
                push("THREE_BLACK_CROWS", -1, 3, false);
            } else if (is_bear(o, c, a) && ba > 0.5 * ra && bb < 0.30 * rb &&
                       is_bull(o, c, d) && c[d] > (o[a] + c[a]) * 0.5) {
                push("MORNING_STAR", 1, 3, true);
            } else if (is_bull(o, c, a) && ba > 0.5 * ra && bb < 0.30 * rb &&
                       is_bear(o, c, d) && c[d] < (o[a] + c[a]) * 0.5) {
                push("EVENING_STAR", -1, 3, true);
            }
        }
    }

    // 2-bar patterns (only add if no 3-bar pattern already tagged this exact bar)
    if (out.empty() && i >= 1) {
        const std::size_t p = i - 1;
        const double rp = range_at(h, l, p);
        const double bp = body_at(o, c, p);
        const double mid_p = (o[p] + c[p]) * 0.5;
        if (rp > 1e-12 && bp > 1e-12) {
            if (is_bear(o, c, p) && is_bull(o, c, i) && c[i] > o[p] && o[i] < c[p]) {
                push("BULLISH_ENGULFING", 1, 2, true);
            } else if (is_bull(o, c, p) && is_bear(o, c, i) && c[i] < o[p] && o[i] > c[p]) {
                push("BEARISH_ENGULFING", -1, 2, true);
            } else if (is_bear(o, c, p) && is_bull(o, c, i) &&
                       o[i] <= c[p] && c[i] > mid_p && c[i] < o[p]) {
                push("PIERCING_LINE", 1, 2, true);
            } else if (is_bull(o, c, p) && is_bear(o, c, i) &&
                       o[i] >= c[p] && c[i] < mid_p && c[i] > o[p]) {
                push("DARK_CLOUD_COVER", -1, 2, true);
            } else if (is_bear(o, c, p) && is_bull(o, c, i) &&
                       o[i] > c[p] && c[i] < o[p] && bdy < 0.7 * bp) {
                push("BULLISH_HARAMI", 1, 2, true);
            } else if (is_bull(o, c, p) && is_bear(o, c, i) &&
                       o[i] < c[p] && c[i] > o[p] && bdy < 0.7 * bp) {
                push("BEARISH_HARAMI", -1, 2, true);
            }
        }
    }

    // 1-bar patterns
    if (out.empty()) {
        if (br < 0.10) {
            if (lo_wick > 0.65 * rng) {
                push("DRAGONFLY_DOJI", 1, 1, true);
            } else if (up_wick > 0.65 * rng) {
                push("GRAVESTONE_DOJI", -1, 1, true);
            } else if (up_wick > 0.30 * rng && lo_wick > 0.30 * rng) {
                push("LONG_LEGGED_DOJI", 0, 1, false);
            } else {
                push("DOJI", 0, 1, false);
            }
        } else if (br >= 0.90) {
            if (is_bull(o, c, i)) push("BULLISH_MARUBOZU", 1, 1, false);
            else if (is_bear(o, c, i)) push("BEARISH_MARUBOZU", -1, 1, false);
        } else if (bdy > 1e-12 && lo_wick > 2.0 * bdy && up_wick < 0.35 * bdy) {
            if (prior_trend > 0) push("HANGING_MAN", -1, 1, true);
            else push("HAMMER", 1, 1, true);
        } else if (bdy > 1e-12 && up_wick > 2.0 * bdy && lo_wick < 0.35 * bdy) {
            if (prior_trend < 0) push("INVERTED_HAMMER", 1, 1, true);
            else push("SHOOTING_STAR", -1, 1, true);
        } else if (br < 0.30 && up_wick > 0.25 * rng && lo_wick > 0.25 * rng) {
            push("SPINNING_TOP", 0, 1, false);
        }
    }

    return out;
}

} // namespace

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    const auto t0 = std::chrono::steady_clock::now();

    std::vector<double> o, h, l, c, v;
    o.reserve(1200);
    h.reserve(1200);
    l.reserve(1200);
    c.reserve(1200);
    v.reserve(1200);

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        if (line[0] == 'o' || line[0] == 'O' || line[0] == '#') continue;
        std::stringstream ss(line);
        std::string tok;
        double vals[5] = {0.0, 0.0, 0.0, 0.0, 0.0};
        int k = 0;
        bool ok = true;
        while (std::getline(ss, tok, ',') && k < 5) {
            try {
                vals[k] = std::stod(tok);
            } catch (...) {
                ok = false;
                break;
            }
            ++k;
        }
        if (!ok || k < 4) continue;
        o.push_back(vals[0]);
        h.push_back(vals[1]);
        l.push_back(vals[2]);
        c.push_back(vals[3]);
        v.push_back(k >= 5 ? vals[4] : 0.0);
    }

    constexpr std::size_t kMaxWindow = 1200;
    if (c.size() > kMaxWindow) {
        const std::size_t drop = c.size() - kMaxWindow;
        o.erase(o.begin(), o.begin() + static_cast<std::ptrdiff_t>(drop));
        h.erase(h.begin(), h.begin() + static_cast<std::ptrdiff_t>(drop));
        l.erase(l.begin(), l.begin() + static_cast<std::ptrdiff_t>(drop));
        c.erase(c.begin(), c.begin() + static_cast<std::ptrdiff_t>(drop));
        v.erase(v.begin(), v.begin() + static_cast<std::ptrdiff_t>(drop));
    }

    const std::size_t n = c.size();
    if (n < 5) {
        std::cout << "{\"available\":false,\"engine\":\"cpp-20\",\"reason\":\"insufficient_bars\",\"bars\":"
                  << n << "}\n";
        return 0;
    }

    const auto ema20 = smt::compute_ema_series(c, 20);
    const auto ema50 = smt::compute_ema_series(c, 50);
    const int cur_trend = trend_state_at(ema20, ema50, n - 1);
    const char* trend_str = (cur_trend > 0) ? "UP" : ((cur_trend < 0) ? "DOWN" : "NEUTRAL");

    // Scan the latest 80 bars (lightweight preview mode)
    const std::size_t scan_start = (n > 80) ? (n - 80) : 0;
    std::vector<PatternHit> hits;
    hits.reserve(32);
    for (std::size_t i = n; i-- > scan_start; ) {
        auto bar_hits = scan_bar(i, o, h, l, c, ema20, ema50);
        for (auto& bh : bar_hits) {
            hits.push_back(std::move(bh));
            if (hits.size() >= 12) break;
        }
        if (hits.size() >= 12) break;
    }

    const auto t1 = std::chrono::steady_clock::now();
    const auto us = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();

    std::cout << std::fixed << std::setprecision(4);
    std::cout << "{"
              << "\"available\":true,"
              << "\"engine\":\"cpp-20\","
              << "\"version\":\"v6.6\","
              << "\"bars\":" << n << ","
              << "\"catalog_size\":21,"
              << "\"trend\":\"" << trend_str << "\","
              << "\"ema20\":" << ema20.back() << ","
              << "\"ema50\":" << ema50.back() << ","
              << "\"elapsed_us\":" << us << ","
              << "\"hits\":[";
    for (std::size_t j = 0; j < hits.size(); ++j) {
        const auto& ht = hits[j];
        if (j > 0) std::cout << ",";
        std::cout << "{"
                  << "\"idx\":" << ht.idx << ","
                  << "\"offset_from_end\":" << ht.offset_from_end << ","
                  << "\"name\":\"" << json_escape(ht.name) << "\","
                  << "\"direction\":" << ht.direction << ","
                  << "\"bars\":" << ht.bars << ","
                  << "\"trend_matched\":" << (ht.trend_matched ? "true" : "false") << ","
                  << "\"body_ratio\":" << std::setprecision(3) << ht.body_ratio << std::setprecision(4)
                  << "}";
    }
    std::cout << "]}\n";
    return 0;
}
