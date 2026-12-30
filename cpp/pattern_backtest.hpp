#pragma once

#include "pattern_library.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <map>
#include <string>
#include <vector>

/**
 * Clean-room C++20 historical candlestick pattern effectiveness engine (v6.8).
 *
 * Reuses `cpp/pattern_library.hpp` as its single source of truth.
 * Computes forward outcomes over horizons +1 / +5 / +15 bars using Welford's
 * numerically stable online mean/variance algorithm:
 *   - Hit rate (%) and mean signed return (%) for directional patterns
 *   - Mean absolute move (%) for neutral/indecision patterns (never fake win rates)
 *   - MFE (Max Favorable Excursion) & MAE (Max Adverse Excursion) for +1/+5/+15
 *   - One-sample t-statistic on +5 bar returns (testing H0: mean == 0)
 *   - Split cohorts: all, trend_matched, vol_confirmed
 *   - Small-sample guard: `low_confidence = (n < 10)`
 */

namespace smt::backtest {

inline constexpr std::array<int, 3> kHorizons = {1, 5, 15};

struct WelfordStats {
    std::size_t n = 0;
    std::size_t wins = 0;
    double mean = 0.0;
    double m2 = 0.0;
    double mfe_sum = 0.0;
    double mae_sum = 0.0;

    void add(double ret_pct, double mfe_pct, double mae_pct, bool is_win) noexcept {
        ++n;
        if (is_win) ++wins;
        const double delta = ret_pct - mean;
        mean += delta / static_cast<double>(n);
        const double delta2 = ret_pct - mean;
        m2 += delta * delta2;
        mfe_sum += mfe_pct;
        mae_sum += mae_pct;
    }

    double hit_rate_pct() const noexcept {
        return (n > 0) ? (100.0 * static_cast<double>(wins) / static_cast<double>(n)) : 0.0;
    }
    double avg_mfe_pct() const noexcept {
        return (n > 0) ? (mfe_sum / static_cast<double>(n)) : 0.0;
    }
    double avg_mae_pct() const noexcept {
        return (n > 0) ? (mae_sum / static_cast<double>(n)) : 0.0;
    }
    double stddev() const noexcept {
        return (n >= 2) ? std::sqrt(std::max(0.0, m2 / static_cast<double>(n - 1))) : 0.0;
    }
    double t_stat() const noexcept {
        if (n < 3) return 0.0;
        const double sd = stddev();
        if (sd <= 1e-12) return 0.0;
        return mean / (sd / std::sqrt(static_cast<double>(n)));
    }
};

struct CohortStats {
    std::array<WelfordStats, 3> h; // index 0:+1, 1:+5, 2:+15
};

struct PatternBacktestRow {
    const char* name = "";
    int direction = 0;
    int bars = 1;
    bool is_neutral = false;
    std::size_t occurrences = 0; // total detected with at least +1 forward bar
    CohortStats all;
    CohortStats trend_matched;
    CohortStats vol_confirmed;
};

struct BacktestSummary {
    bool available = false;
    const char* reason = "";
    std::size_t bars = 0;
    smt::patterns::TrendMode trend_mode = smt::patterns::TrendMode::Ema20_50;
    bool has_volume = false;
    long long elapsed_us = 0;
    CohortStats overall_directional_all;
    CohortStats overall_directional_trend;
    CohortStats overall_directional_vol;
    std::vector<PatternBacktestRow> rows;
};

inline void accumulate_horizons(
    CohortStats& target,
    const smt::patterns::OhlcSoA& s,
    std::size_t i,
    int direction
) noexcept {
    const std::size_t n = s.size();
    const double entry = s.c[i];
    if (entry <= 1e-12) return;
    const bool is_neutral = (direction == 0);

    for (std::size_t hi = 0; hi < kHorizons.size(); ++hi) {
        const std::size_t horizon = static_cast<std::size_t>(kHorizons[hi]);
        if (i + horizon >= n) continue;

        const double exit_px = s.c[i + horizon];
        const double raw_ret = (exit_px - entry) / entry * 100.0;
        const double eval_ret = is_neutral ? std::fabs(raw_ret) : (static_cast<double>(direction) * raw_ret);

        // Scan forward path for MFE/MAE
        double max_hi = s.h[i + 1];
        double min_lo = s.l[i + 1];
        for (std::size_t k = i + 2; k <= i + horizon; ++k) {
            if (s.h[k] > max_hi) max_hi = s.h[k];
            if (s.l[k] < min_lo) min_lo = s.l[k];
        }

        double mfe = 0.0;
        double mae = 0.0;
        if (is_neutral) {
            // For indecision bars: MFE = max absolute excursion, MAE = 0
            mfe = std::max(std::fabs((max_hi - entry) / entry * 100.0),
                           std::fabs((min_lo - entry) / entry * 100.0));
            mae = 0.0;
        } else if (direction > 0) {
            mfe = (max_hi - entry) / entry * 100.0;
            mae = (min_lo - entry) / entry * 100.0;
        } else {
            mfe = (entry - min_lo) / entry * 100.0;
            mae = (entry - max_hi) / entry * 100.0;
        }

        const bool is_win = is_neutral ? (eval_ret > 0.05) : (eval_ret > 0.0);
        target.h[hi].add(eval_ret, mfe, mae, is_win);
    }
}

inline BacktestSummary run_backtest(
    const smt::patterns::OhlcSoA& s,
    smt::patterns::TrendMode mode = smt::patterns::TrendMode::Ema20_50,
    std::size_t min_n = 1
) {
    const auto t0 = std::chrono::steady_clock::now();
    BacktestSummary out;
    out.bars = s.size();
    out.trend_mode = mode;

    if (s.size() < 25) {
        out.available = false;
        out.reason = "insufficient_bars";
        return out;
    }

    const auto ic = smt::patterns::build_indicator_cache(s);
    out.has_volume = ic.has_volume;

    // Warm-up start avoids measuring patterns before EMA/ATR settle
    const std::size_t start_i = 15;
    const std::size_t end_i = s.size() - 1; // need at least +1 forward bar

    std::array<PatternBacktestRow, smt::patterns::kCatalogSize> table{};
    for (std::size_t ci = 0; ci < smt::patterns::kCatalogSize; ++ci) {
        const auto& sp = smt::patterns::kCatalog[ci];
        table[ci].name = sp.name;
        table[ci].direction = sp.direction;
        table[ci].bars = sp.bars;
        table[ci].is_neutral = (sp.direction == 0);
    }

    std::map<std::string_view, std::size_t> name_to_idx;
    for (std::size_t ci = 0; ci < smt::patterns::kCatalogSize; ++ci) {
        name_to_idx.emplace(smt::patterns::kCatalog[ci].name, ci);
    }

    for (std::size_t i = start_i; i < end_i; ++i) {
        const auto hits = smt::patterns::scan_bar(s, ic, mode, i);
        for (const auto& ht : hits) {
            const auto it = name_to_idx.find(ht.name);
            if (it == name_to_idx.end()) continue;
            auto& row = table[it->second];
            ++row.occurrences;
            accumulate_horizons(row.all, s, i, ht.direction);
            if (ht.trend_matched) {
                accumulate_horizons(row.trend_matched, s, i, ht.direction);
            }
            if (ht.vol_confirmed) {
                accumulate_horizons(row.vol_confirmed, s, i, ht.direction);
            }

            if (ht.direction != 0) {
                accumulate_horizons(out.overall_directional_all, s, i, ht.direction);
                if (ht.trend_matched) {
                    accumulate_horizons(out.overall_directional_trend, s, i, ht.direction);
                }
                if (ht.vol_confirmed) {
                    accumulate_horizons(out.overall_directional_vol, s, i, ht.direction);
                }
            }
        }
    }

    out.rows.reserve(smt::patterns::kCatalogSize);
    for (auto& row : table) {
        if (row.occurrences >= min_n && row.all.h[0].n > 0) {
            out.rows.push_back(std::move(row));
        }
    }

    // Sort: directional first (higher n & +5 hit rate), then neutral
    std::sort(out.rows.begin(), out.rows.end(), [](const PatternBacktestRow& a, const PatternBacktestRow& b) {
        if (a.is_neutral != b.is_neutral) return !a.is_neutral;
        const bool a_conf = (a.all.h[1].n >= 10);
        const bool b_conf = (b.all.h[1].n >= 10);
        if (a_conf != b_conf) return a_conf;
        if (a.all.h[1].n > 0 && b.all.h[1].n > 0) {
            const double ah = a.all.h[1].mean;
            const double bh = b.all.h[1].mean;
            if (std::fabs(ah - bh) > 1e-6) return ah > bh;
        }
        return a.occurrences > b.occurrences;
    });

    const auto t1 = std::chrono::steady_clock::now();
    out.elapsed_us = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();
    out.available = true;
    return out;
}

} // namespace smt::backtest
