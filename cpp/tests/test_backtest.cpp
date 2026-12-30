#include "../pattern_backtest.hpp"

#include <cmath>
#include <iostream>

using namespace smt::patterns;
using namespace smt::backtest;

namespace {

int g_passed = 0;
int g_failed = 0;

void expect_true(const char* name, bool cond) {
    if (cond) {
        ++g_passed;
    } else {
        std::cerr << "[FAIL] " << name << "\n";
        ++g_failed;
    }
}

void test_welford_math() {
    WelfordStats w;
    w.add(1.0, 2.0, -0.5, true);
    w.add(3.0, 4.0, -1.0, true);
    w.add(-1.0, 0.5, -2.0, false);
    w.add(1.0, 1.5, -0.5, true);

    expect_true("welford n==4", w.n == 4);
    expect_true("welford hit==75%", std::fabs(w.hit_rate_pct() - 75.0) < 1e-9);
    expect_true("welford mean==1.0", std::fabs(w.mean - 1.0) < 1e-9);
    expect_true("welford mfe==2.0", std::fabs(w.avg_mfe_pct() - 2.0) < 1e-9);
    expect_true("welford mae==-1.0", std::fabs(w.avg_mae_pct() - (-1.0)) < 1e-9);
    // sample variance of [1,3,-1,1] = (0+4+4+0)/3 = 8/3 -> sd = sqrt(8/3)
    const double expected_sd = std::sqrt(8.0 / 3.0);
    expect_true("welford stddev exact", std::fabs(w.stddev() - expected_sd) < 1e-9);
    expect_true("welford t_stat finite & >0", std::isfinite(w.t_stat()) && w.t_stat() > 1.0);
}

void test_backtest_on_synthetic_series() {
    OhlcSoA tiny;
    for (int i = 0; i < 10; ++i) tiny.push(100, 101, 99, 100.5, 1000);
    expect_true("insufficient bars (<25)", !run_backtest(tiny).available);

    OhlcSoA s;
    s.reserve(5000);
    double p = 100.0;
    // Construct alternating swings so multiple bullish/bearish/neutral patterns appear with real forward moves
    for (int i = 0; i < 500; ++i) {
        const double wave = std::sin(i * 0.25) * 1.4;
        const double o = p;
        const double c = o + wave + ((i % 7 == 0) ? 2.2 : ((i % 5 == 0) ? -1.8 : 0.0));
        const double hi = std::max(o, c) + ((i % 4 == 0) ? 1.5 : 0.35);
        const double lo = std::min(o, c) - ((i % 3 == 0) ? 1.4 : 0.35);
        const double vol = (i % 6 == 0) ? 2600.0 : 1000.0;
        s.push(o, hi, lo, std::max(1.0, c), vol);
        p = std::max(1.0, c);
    }

    const auto res = run_backtest(s, TrendMode::Ema20_50, 1);
    expect_true("backtest available", res.available);
    expect_true("has rows", !res.rows.empty());
    expect_true("directional events > 0", res.overall_directional_all.h[0].n > 0);
    expect_true("horizon monotonicity n(h1)>=n(h5)>=n(h15)",
                res.overall_directional_all.h[0].n >= res.overall_directional_all.h[1].n &&
                res.overall_directional_all.h[1].n >= res.overall_directional_all.h[2].n);

    bool checked_neutral = false;
    bool checked_dir = false;
    for (const auto& r : res.rows) {
        if (r.is_neutral) {
            checked_neutral = true;
            expect_true("neutral avg_pct >= 0", r.all.h[0].mean >= -1e-12);
            expect_true("neutral mae == 0", std::fabs(r.all.h[0].avg_mae_pct()) < 1e-12);
        } else {
            checked_dir = true;
            expect_true("dir MFE/MAE finite",
                        std::isfinite(r.all.h[1].avg_mfe_pct()) && std::isfinite(r.all.h[1].avg_mae_pct()));
            expect_true("dir t_stat finite", std::isfinite(r.all.h[1].t_stat()));
        }
    }
    expect_true("covered both directional & neutral", checked_dir && checked_neutral);

    // Performance check on 5000 bars
    OhlcSoA big;
    big.reserve(5000);
    double bp = 100.0;
    for (int i = 0; i < 5000; ++i) {
        const double d = std::sin(i * 0.17) * 0.9;
        const double o = bp;
        const double c = std::max(5.0, o + d);
        big.push(o, std::max(o, c) + 0.5, std::min(o, c) - 0.5, c, 1200.0 + (i % 9) * 200.0);
        bp = c;
    }
    const auto r_big = run_backtest(big, TrendMode::Sma50_200, 1);
    std::cout << "[PERF] 5000 bars full backtest (+1/+5/+15, MFE/MAE, Welford t-stat): "
              << r_big.elapsed_us << " us\n";
    expect_true("5000 bars fast (<50ms)", r_big.available && r_big.elapsed_us < 50000);
}

void test_zero_volume_and_flat() {
    OhlcSoA flat;
    for (int i = 0; i < 60; ++i) flat.push(100.0, 100.0, 100.0, 100.0, 0.0);
    const auto r = run_backtest(flat);
    expect_true("flat available & 0 rows", r.available && r.rows.empty() && !r.has_volume);
}

} // namespace

int main() {
    test_welford_math();
    test_backtest_on_synthetic_series();
    test_zero_volume_and_flat();
    std::cout << "[SUMMARY] passed=" << g_passed << " failed=" << g_failed << "\n";
    return (g_failed == 0) ? 0 : 1;
}
