#include "pattern_library.hpp"

#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

/**
 * Lightweight read-only C++20 candlestick pattern preview CLI (v6.7).
 *
 * Usage:
 *   pattern_monitor [--trend ema|sma] [--scan N] [--max H] [--min-score S]
 *
 * Reads up to 1200 OHLCV CSV rows from stdin ("open,high,low,close[,volume]")
 * and writes strict JSON to stdout. Zero DB access, zero external deps.
 */

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    using smt::patterns::TrendMode;
    TrendMode trend_mode = TrendMode::Ema20_50;
    std::size_t scan_bars = 80;
    std::size_t max_hits = 12;
    int min_score = 0;

    for (int a = 1; a < argc; ++a) {
        const std::string arg = argv[a];
        if (arg == "--trend" && a + 1 < argc) {
            const std::string val = argv[++a];
            trend_mode = (val == "sma" || val == "SMA") ? TrendMode::Sma50_200 : TrendMode::Ema20_50;
        } else if (arg == "--scan" && a + 1 < argc) {
            scan_bars = static_cast<std::size_t>(std::max(1, std::atoi(argv[++a])));
        } else if (arg == "--max" && a + 1 < argc) {
            max_hits = static_cast<std::size_t>(std::max(1, std::min(50, std::atoi(argv[++a]))));
        } else if (arg == "--min-score" && a + 1 < argc) {
            min_score = std::max(0, std::min(100, std::atoi(argv[++a])));
        }
    }

    smt::patterns::OhlcSoA soa;
    soa.reserve(1200);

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

    soa.trim_tail(1200);

    const auto res = smt::patterns::scan_recent(soa, trend_mode, scan_bars, max_hits, min_score);
    if (!res.available) {
        std::cout << "{\"available\":false,\"engine\":\"cpp-20\",\"version\":\"v6.7\",\"reason\":\""
                  << res.reason << "\",\"bars\":" << res.bars << "}\n";
        return 0;
    }

    const char* trend_str = (res.current_trend > 0) ? "UP" : ((res.current_trend < 0) ? "DOWN" : "NEUTRAL");
    std::cout << std::fixed << std::setprecision(4);
    std::cout << "{"
              << "\"available\":true,"
              << "\"engine\":\"cpp-20\","
              << "\"version\":\"v6.7\","
              << "\"bars\":" << res.bars << ","
              << "\"catalog_size\":" << smt::patterns::kCatalogSize << ","
              << "\"trend\":\"" << trend_str << "\","
              << "\"trend_mode\":\"" << smt::patterns::trend_mode_key(res.trend_mode) << "\","
              << "\"trend_label\":\"" << smt::patterns::trend_mode_label(res.trend_mode) << "\","
              << "\"ema20\":" << res.fast_ma << ","
              << "\"ema50\":" << res.slow_ma << ","
              << "\"fast_ma\":" << res.fast_ma << ","
              << "\"slow_ma\":" << res.slow_ma << ","
              << "\"atr14\":" << res.last_atr14 << ","
              << "\"has_volume\":" << (res.has_volume ? "true" : "false") << ","
              << "\"elapsed_us\":" << res.elapsed_us << ","
              << "\"hits\":[";

    for (std::size_t j = 0; j < res.hits.size(); ++j) {
        const auto& ht = res.hits[j];
        if (j > 0) std::cout << ",";
        std::cout << "{"
                  << "\"idx\":" << ht.idx << ","
                  << "\"offset_from_end\":" << ht.offset_from_end << ","
                  << "\"name\":\"" << ht.name << "\","
                  << "\"direction\":" << ht.direction << ","
                  << "\"bars\":" << ht.bars << ","
                  << "\"trend_matched\":" << (ht.trend_matched ? "true" : "false") << ","
                  << "\"body_ratio\":" << ht.body_ratio << ","
                  << "\"atr_ratio\":" << ht.atr_ratio << ","
                  << "\"vol_ratio\":" << ht.vol_ratio << ","
                  << "\"vol_confirmed\":" << (ht.vol_confirmed ? "true" : "false") << ","
                  << "\"score\":" << ht.score
                  << "}";
    }
    std::cout << "]}\n";
    return 0;
}
