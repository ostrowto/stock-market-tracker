#include "pattern_backtest.hpp"

#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

/**
 * Isolated read-only C++20 historical pattern effectiveness CLI (v6.8).
 *
 * Usage:
 *   pattern_backtest [--trend ema|sma] [--min-n K]
 *
 * Reads up to 5000 chronological OHLCV CSV rows from stdin
 * ("open,high,low,close[,volume]") and emits strict JSON with Welford stats,
 * MFE/MAE, +5 t-stat, and cohort splits (all / trend_matched / vol_confirmed).
 */

namespace {

void write_welford_json(std::ostream& os, const smt::backtest::WelfordStats& w) {
    os << "{"
       << "\"n\":" << w.n << ","
       << "\"hit_pct\":" << w.hit_rate_pct() << ","
       << "\"avg_pct\":" << w.mean << ","
       << "\"std_pct\":" << w.stddev() << ","
       << "\"mfe_pct\":" << w.avg_mfe_pct() << ","
       << "\"mae_pct\":" << w.avg_mae_pct() << ","
       << "\"t_stat\":" << w.t_stat()
       << "}";
}

void write_cohort_json(std::ostream& os, const smt::backtest::CohortStats& c) {
    os << "{\"h1\":";
    write_welford_json(os, c.h[0]);
    os << ",\"h5\":";
    write_welford_json(os, c.h[1]);
    os << ",\"h15\":";
    write_welford_json(os, c.h[2]);
    os << "}";
}

} // namespace

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    using smt::patterns::TrendMode;
    TrendMode trend_mode = TrendMode::Ema20_50;
    std::size_t min_n = 1;

    for (int a = 1; a < argc; ++a) {
        const std::string arg = argv[a];
        if (arg == "--trend" && a + 1 < argc) {
            const std::string val = argv[++a];
            trend_mode = (val == "sma" || val == "SMA") ? TrendMode::Sma50_200 : TrendMode::Ema20_50;
        } else if (arg == "--min-n" && a + 1 < argc) {
            min_n = static_cast<std::size_t>(std::max(1, std::atoi(argv[++a])));
        }
    }

    smt::patterns::OhlcSoA soa;
    soa.reserve(5000);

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
        soa.push(vals[0], vals[1], vals[2], vals[3], k >= 5 ? vals[4] : 0.0);
    }

    soa.trim_tail(5000);
    const auto res = smt::backtest::run_backtest(soa, trend_mode, min_n);
    if (!res.available) {
        std::cout << "{\"available\":false,\"engine\":\"cpp-20\",\"version\":\"v6.8\",\"reason\":\""
                  << res.reason << "\",\"bars\":" << res.bars << "}\n";
        return 0;
    }

    std::cout << std::fixed << std::setprecision(4);
    std::cout << "{"
              << "\"available\":true,"
              << "\"engine\":\"cpp-20\","
              << "\"version\":\"v6.8\","
              << "\"bars\":" << res.bars << ","
              << "\"catalog_size\":" << smt::patterns::kCatalogSize << ","
              << "\"trend_mode\":\"" << smt::patterns::trend_mode_key(res.trend_mode) << "\","
              << "\"trend_label\":\"" << smt::patterns::trend_mode_label(res.trend_mode) << "\","
              << "\"has_volume\":" << (res.has_volume ? "true" : "false") << ","
              << "\"elapsed_us\":" << res.elapsed_us << ","
              << "\"summary\":{"
              << "\"all\":";
    write_cohort_json(std::cout, res.overall_directional_all);
    std::cout << ",\"trend\":";
    write_cohort_json(std::cout, res.overall_directional_trend);
    std::cout << ",\"vol\":";
    write_cohort_json(std::cout, res.overall_directional_vol);
    std::cout << "},\"patterns\":[";

    for (std::size_t j = 0; j < res.rows.size(); ++j) {
        const auto& r = res.rows[j];
        if (j > 0) std::cout << ",";
        std::cout << "{"
                  << "\"name\":\"" << r.name << "\","
                  << "\"direction\":" << r.direction << ","
                  << "\"bars\":" << r.bars << ","
                  << "\"is_neutral\":" << (r.is_neutral ? "true" : "false") << ","
                  << "\"occurrences\":" << r.occurrences << ","
                  << "\"low_confidence\":" << (r.all.h[1].n < 10 ? "true" : "false") << ","
                  << "\"all\":";
        write_cohort_json(std::cout, r.all);
        std::cout << ",\"trend\":";
        write_cohort_json(std::cout, r.trend_matched);
        std::cout << ",\"vol\":";
        write_cohort_json(std::cout, r.vol_confirmed);
        std::cout << "}";
    }
    std::cout << "]}\n";
    return 0;
}
