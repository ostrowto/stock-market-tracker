#include "../pattern_library.hpp"

#include <cmath>
#include <iostream>
#include <set>
#include <string>
#include <vector>

using namespace smt::patterns;

namespace {

int g_passed = 0;
int g_failed = 0;
std::set<std::string> g_covered;

OhlcSoA make_base(std::size_t count, double start, double step, double vol = 1000.0) {
    OhlcSoA s;
    s.reserve(count + 10);
    double p = start;
    for (std::size_t i = 0; i < count; ++i) {
        const double o = p;
        const double c = p + step;
        const double hi = std::max(o, c) + 0.3;
        const double lo = std::min(o, c) - 0.3;
        s.push(o, hi, lo, c, vol);
        p = c;
    }
    return s;
}

bool expect_pattern(const char* expected, const OhlcSoA& s, TrendMode mode = TrendMode::Ema20_50) {
    const auto ic = build_indicator_cache(s);
    const std::size_t idx = s.size() - 1;
    const auto hits = scan_bar(s, ic, mode, idx);
    bool found = false;
    for (const auto& h : hits) {
        if (std::string(h.name) == expected) {
            found = true;
            if (h.score < 5 || h.score > 99) {
                std::cerr << "[FAIL] " << expected << " score out of range: " << h.score << "\n";
                ++g_failed;
                return false;
            }
            if (!std::isfinite(h.body_ratio) || !std::isfinite(h.atr_ratio) || !std::isfinite(h.vol_ratio)) {
                std::cerr << "[FAIL] " << expected << " non-finite metric\n";
                ++g_failed;
                return false;
            }
            break;
        }
    }
    if (found) {
        ++g_passed;
        g_covered.insert(expected);
        return true;
    }
    std::cerr << "[FAIL] expected '" << expected << "' at last bar, got: ";
    if (hits.empty()) std::cerr << "(none)";
    for (const auto& h : hits) std::cerr << h.name << " ";
    std::cerr << "\n";
    ++g_failed;
    return false;
}

void expect_true(const char* label, bool cond) {
    if (cond) {
        ++g_passed;
    } else {
        std::cerr << "[FAIL] " << label << "\n";
        ++g_failed;
    }
}

void test_all_35_patterns() {
    // --- 5-bar (2) ---
    {
        auto s = make_base(25, 100.0, 0.5);
        s.push(112.0, 120.5, 111.5, 120.0, 1500.0); // big bull b0 [111.5..120.5], body 8
        s.push(119.5, 120.0, 117.5, 118.0, 800.0);
        s.push(118.0, 119.0, 116.0, 116.5, 800.0);
        s.push(116.5, 117.5, 114.5, 115.0, 800.0);
        s.push(115.0, 122.5, 114.5, 122.0, 2200.0); // breakout bull close > 120
        expect_pattern("RISING_THREE_METHODS", s);
    }
    {
        auto s = make_base(25, 130.0, -0.5);
        s.push(120.0, 120.5, 111.5, 112.0, 1500.0); // big bear b0
        s.push(112.5, 115.0, 112.0, 114.0, 800.0);
        s.push(114.0, 116.5, 113.5, 115.5, 800.0);
        s.push(115.5, 117.5, 115.0, 117.0, 800.0);
        s.push(117.0, 117.5, 109.5, 110.0, 2200.0); // breakdown bear close < 112
        expect_pattern("FALLING_THREE_METHODS", s);
    }

    // --- 3-bar (12) ---
    {
        auto s = make_base(25, 120.0, -0.5);
        s.push(110.0, 110.5, 101.5, 102.0, 1200.0); // bear, l=101.5
        s.push(99.0,  100.5,  97.5,  99.1, 1000.0); // isolated doji h=100.5 < 101.5
        s.push(102.0, 109.5, 101.5, 109.0, 2000.0); // bull, l=101.5 > 100.5
        expect_pattern("ABANDONED_BABY_BULL", s);
    }
    {
        auto s = make_base(25, 100.0, 0.5);
        s.push(110.0, 118.5, 109.5, 118.0, 1200.0); // bull, h=118.5
        s.push(121.0, 122.5, 119.5, 121.1, 1000.0); // isolated doji l=119.5 > 118.5
        s.push(118.0, 118.5, 110.5, 111.0, 2000.0); // bear, h=118.5 < 119.5
        expect_pattern("ABANDONED_BABY_BEAR", s);
    }
    {
        auto s = make_base(25, 120.0, -0.5);
        s.push(110.0, 110.5, 101.5, 102.0, 1200.0);
        s.push(102.0, 103.5, 100.5, 102.1, 900.0); // doji touching a/d wicks
        s.push(102.5, 109.5, 102.0, 109.0, 1800.0);
        expect_pattern("MORNING_DOJI_STAR", s);
    }
    {
        auto s = make_base(25, 100.0, 0.5);
        s.push(110.0, 118.5, 109.5, 118.0, 1200.0);
        s.push(118.0, 119.5, 116.5, 118.1, 900.0); // doji touching a/d wicks
        s.push(117.5, 118.0, 110.5, 111.0, 1800.0);
        expect_pattern("EVENING_DOJI_STAR", s);
    }
    {
        auto s = make_base(25, 120.0, -0.5);
        s.push(110.0, 110.5, 101.5, 102.0, 1200.0);
        s.push(102.0, 104.0, 100.0, 102.8, 900.0); // small body 0.8/4 = 20% (not doji)
        s.push(103.0, 109.5, 102.5, 109.0, 1800.0);
        expect_pattern("MORNING_STAR", s);
    }
    {
        auto s = make_base(25, 100.0, 0.5);
        s.push(110.0, 118.5, 109.5, 118.0, 1200.0);
        s.push(118.0, 120.0, 116.0, 117.2, 900.0); // small body 0.8/4 = 20% (not doji)
        s.push(117.0, 117.5, 110.5, 111.0, 1800.0);
        expect_pattern("EVENING_STAR", s);
    }
    {
        auto s = make_base(25, 100.0, 0.2);
        s.push(105.0, 108.5, 104.5, 108.0, 1300.0);
        s.push(107.8, 111.5, 107.5, 111.0, 1400.0);
        s.push(110.8, 114.5, 110.5, 114.0, 1600.0);
        expect_pattern("THREE_WHITE_SOLDIERS", s);
    }
    {
        auto s = make_base(25, 120.0, -0.2);
        s.push(115.0, 115.5, 111.5, 112.0, 1300.0);
        s.push(112.2, 112.5, 108.5, 109.0, 1400.0);
        s.push(109.2, 109.5, 105.5, 106.0, 1600.0);
        expect_pattern("THREE_BLACK_CROWS", s);
    }
    {
        auto s = make_base(25, 120.0, -0.5);
        s.push(110.0, 110.5, 101.5, 102.0, 1200.0); // big bear
        s.push(103.5, 106.5, 103.0, 106.0, 900.0);  // bull harami inside (body 2.5 < 5.6)
        s.push(106.5, 112.5, 106.0, 112.0, 1700.0); // bull confirming > 110
        expect_pattern("THREE_INSIDE_UP", s);
    }
    {
        auto s = make_base(25, 100.0, 0.5);
        s.push(110.0, 118.5, 109.5, 118.0, 1200.0); // big bull
        s.push(116.5, 117.0, 113.5, 114.0, 900.0);  // bear harami inside
        s.push(113.5, 114.0, 107.5, 108.0, 1700.0); // bear confirming < 110
        expect_pattern("THREE_INSIDE_DOWN", s);
    }
    {
        auto s = make_base(25, 120.0, -0.5);
        s = make_base(25, 120.0, -0.5);
        s.push(108.0, 108.5, 104.5, 105.0, 1100.0);
        s.push(104.0, 110.5, 103.5, 110.0, 1400.0);
        s.push(110.0, 115.0, 109.0, 111.5, 1700.0); // body 1.5 / 6 = 25%, closes > 110
        expect_pattern("THREE_OUTSIDE_UP", s);
    }
    {
        auto s = make_base(25, 100.0, 0.5);
        s.push(112.0, 115.5, 111.5, 115.0, 1100.0);
        s.push(116.0, 116.5, 109.5, 110.0, 1400.0);
        s.push(110.0, 111.0, 105.0, 108.5, 1700.0); // body 1.5 / 6 = 25%, closes < 110
        expect_pattern("THREE_OUTSIDE_DOWN", s);
    }

    // --- 2-bar (10) ---
    {
        auto s = make_base(25, 120.0, -0.4);
        s.push(110.0, 110.5, 105.5, 106.0, 1000.0);
        s.push(105.0, 112.0, 104.5, 111.5, 1800.0);
        expect_pattern("BULLISH_ENGULFING", s);
    }
    {
        auto s = make_base(25, 100.0, 0.4);
        s.push(110.0, 114.5, 109.5, 114.0, 1000.0);
        s.push(115.0, 115.5, 108.0, 108.5, 1800.0);
        expect_pattern("BEARISH_ENGULFING", s);
    }
    {
        auto s = make_base(25, 120.0, -0.4);
        s.push(110.0, 110.5, 103.5, 104.0, 1000.0); // mid = 107
        s.push(103.5, 109.0, 103.0, 108.5, 1500.0);
        expect_pattern("PIERCING_LINE", s);
    }
    {
        auto s = make_base(25, 100.0, 0.4);
        s.push(110.0, 116.5, 109.5, 116.0, 1000.0); // mid = 113
        s.push(116.5, 117.0, 111.0, 111.5, 1500.0);
        expect_pattern("DARK_CLOUD_COVER", s);
    }
    {
        auto s = make_base(25, 120.0, -0.4);
        s.push(110.0, 110.5, 101.5, 102.0, 1000.0);
        s.push(104.0, 107.0, 103.5, 106.5, 1000.0);
        expect_pattern("BULLISH_HARAMI", s);
    }
    {
        auto s = make_base(25, 100.0, 0.4);
        s.push(110.0, 118.5, 109.5, 118.0, 1000.0);
        s.push(116.0, 116.5, 113.0, 113.5, 1000.0);
        expect_pattern("BEARISH_HARAMI", s);
    }
    {
        auto s = make_base(25, 120.0, -0.4);
        s.push(106.0, 106.5, 102.0, 103.0, 1000.0);
        s.push(103.2, 105.0, 102.02, 104.0, 1300.0); // matching low within 8% ATR, not engulfing/piercing
        expect_pattern("TWEEZER_BOTTOM", s);
    }
    {
        auto s = make_base(25, 100.0, 0.4);
        s.push(114.0, 118.0, 113.5, 117.0, 1000.0);
        s.push(116.8, 117.98, 115.0, 116.0, 1300.0); // matching high within 8% ATR
        expect_pattern("TWEEZER_TOP", s);
    }
    {
        auto s = make_base(25, 100.0, 0.1);
        s.push(103.0, 105.0, 102.0, 104.0, 1000.0);
        s.push(102.2, 106.5, 100.5, 104.5, 1400.0); // body 2.3/6=38% (not doji/spinning), non-engulfing
        expect_pattern("OUTSIDE_BAR", s);
    }
    {
        auto s = make_base(25, 100.0, 0.1);
        s.push(103.0, 108.0, 100.0, 103.2, 1000.0); // small body so harami won't match
        s.push(102.5, 106.0, 101.0, 104.8, 900.0);  // body 2.3/5=46% (pure inside bar)
        expect_pattern("INSIDE_BAR", s);
    }

    // --- 1-bar (11) ---
    {
        auto s = make_base(25, 120.0, -0.3);
        s.push(112.0, 112.1, 107.0, 112.05, 1100.0);
        expect_pattern("DRAGONFLY_DOJI", s);
    }
    {
        auto s = make_base(25, 100.0, 0.3);
        s.push(108.0, 113.0, 107.9, 108.05, 1100.0);
        expect_pattern("GRAVESTONE_DOJI", s);
    }
    {
        auto s = make_base(25, 100.0, 0.0);
        s.push(100.0, 105.0, 95.0, 100.1, 1100.0);
        expect_pattern("LONG_LEGGED_DOJI", s);
    }
    {
        auto s = make_base(25, 100.0, 0.0);
        s.push(100.0, 101.2, 99.5, 100.15, 1000.0); // rng=1.7, body=8.8%, up=61.8%, lo=29.4% -> pure DOJI
        expect_pattern("DOJI", s);
    }
    {
        auto s = make_base(25, 100.0, 0.1);
        s.push(102.5, 102.6, 102.4, 102.5, 1000.0);
        s.push(102.5, 106.5, 102.45, 106.45, 1600.0); // br >= 90%, prev not bear (avoid engulf)
        expect_pattern("BULLISH_MARUBOZU", s);
    }
    {
        auto s = make_base(25, 120.0, -0.1);
        s.push(117.5, 117.6, 117.4, 117.5, 1000.0);
        s.push(117.5, 117.55, 113.5, 113.55, 1600.0);
        expect_pattern("BEARISH_MARUBOZU", s);
    }
    {
        auto s = make_base(25, 130.0, -0.5); // prior trend DOWN
        s.push(115.0, 115.2, 110.0, 114.9, 1000.0);
        s.push(114.0, 114.2, 110.0, 113.0, 1400.0); // body=1.0, lo=3.0 (>2x), up=0.2 (<0.35x)
        expect_pattern("HAMMER", s);
    }
    {
        auto s = make_base(25, 100.0, 0.5); // prior trend UP
        s.push(114.0, 114.2, 110.0, 113.0, 1400.0);
        expect_pattern("HANGING_MAN", s);
    }
    {
        auto s = make_base(25, 130.0, -0.5); // prior trend DOWN
        s.push(115.0, 115.2, 110.0, 114.9, 1000.0);
        s.push(113.0, 117.2, 112.8, 114.0, 1400.0); // body=1.0, up=3.2, lo=0.2
        expect_pattern("INVERTED_HAMMER", s);
    }
    {
        auto s = make_base(25, 100.0, 0.5); // prior trend UP
        s.push(113.0, 117.2, 112.8, 114.0, 1400.0);
        expect_pattern("SHOOTING_STAR", s);
    }
    {
        auto s = make_base(25, 100.0, 0.0);
        s.push(100.0, 103.0, 97.0, 101.2, 1000.0); // body=1.2/6 = 20%, wicks 1.8/6 = 30%
        expect_pattern("SPINNING_TOP", s);
    }
}

void test_edge_cases_and_scoring() {
    // 1. Empty & insufficient
    OhlcSoA empty;
    expect_true("empty unavailable", !scan_recent(empty).available);
    auto tiny = make_base(3, 10.0, 0.5);
    expect_true("3 bars unavailable", !scan_recent(tiny).available);

    // 2. All-flat zero-range bars (no NaN / crash)
    OhlcSoA flat;
    for (int i = 0; i < 40; ++i) flat.push(100.0, 100.0, 100.0, 100.0, 0.0);
    auto r_flat = scan_recent(flat);
    expect_true("flat available & 0 hits", r_flat.available && r_flat.hits.empty());
    expect_true("flat has_volume == false", !r_flat.has_volume);

    // 3. Volume confirmation raises score
    auto low_v = make_base(25, 120.0, -0.4, 1000.0);
    low_v.push(110.0, 110.5, 105.5, 106.0, 1000.0);
    low_v.push(105.0, 112.0, 104.5, 111.5, 400.0); // weak vol
    auto hi_v = make_base(25, 120.0, -0.4, 1000.0);
    hi_v.push(110.0, 110.5, 105.5, 106.0, 1000.0);
    hi_v.push(105.0, 112.0, 104.5, 111.5, 2500.0); // strong vol
    const auto h_lo = scan_bar(low_v, build_indicator_cache(low_v), TrendMode::Ema20_50, low_v.size() - 1);
    const auto h_hi = scan_bar(hi_v, build_indicator_cache(hi_v), TrendMode::Ema20_50, hi_v.size() - 1);
    expect_true("volume confirmation boosts score", !h_lo.empty() && !h_hi.empty() && h_hi[0].vol_confirmed && !h_lo[0].vol_confirmed && h_hi[0].score > h_lo[0].score);

    // 4. SMA50/200 mode detects uptrend on 260 ascending bars
    auto trend_up = make_base(260, 100.0, 0.25, 1500.0);
    auto r_sma = scan_recent(trend_up, TrendMode::Sma50_200, 80, 12, 0);
    expect_true("SMA50/200 uptrend", r_sma.available && r_sma.current_trend == 1);

    // 5. min_score filters properly
    auto r_high = scan_recent(hi_v, TrendMode::Ema20_50, 80, 12, 99);
    for (const auto& h : r_high.hits) {
        expect_true("min_score respected", h.score >= 99);
    }

    // 6. Performance guard on 1200 bars (< 20 ms even on debug/loaded host)
    auto big = make_base(1200, 100.0, 0.05, 5000.0);
    auto r_big = scan_recent(big, TrendMode::Sma50_200, 80, 12, 0);
    expect_true("1200 bars fast (<20ms)", r_big.available && r_big.elapsed_us < 20000);
    std::cout << "[PERF] 1200 bars full EMA/SMA/ATR/Vol scan: " << r_big.elapsed_us << " us\n";

    // 7. 100% catalog coverage check
    std::size_t missing = 0;
    for (const auto& sp : kCatalog) {
        if (!g_covered.count(sp.name)) {
            std::cerr << "[FAIL] catalog pattern not covered by tests: " << sp.name << "\n";
            ++missing;
            ++g_failed;
        }
    }
    expect_true("all 35 catalog patterns covered", missing == 0 && g_covered.size() == kCatalogSize);
}

} // namespace

int main() {
    test_all_35_patterns();
    test_edge_cases_and_scoring();

    std::cout << "[SUMMARY] passed=" << g_passed
              << " failed=" << g_failed
              << " catalog_covered=" << g_covered.size() << "/" << kCatalogSize << "\n";
    return (g_failed == 0) ? 0 : 1;
}
