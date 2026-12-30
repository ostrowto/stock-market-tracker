#include "pattern_library.hpp"

#include <chrono>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

/**
 * Lightweight read-only C++20 candlestick pattern CLI (v6.9).
 *
 * Single-instrument mode:
 *   pattern_monitor [--trend ema|sma] [--scan N] [--max H] [--min-score S]
 *
 * Cross-market batch mode (scans all 61 assets in a single process spawn):
 *   pattern_monitor --batch [--trend ema|sma] [--scan N] [--max H] [--min-score S]
 *   Input blocks separated by "@INST <id>" lines.
 */

namespace {

void write_hits_json(std::ostream& os, const std::vector<smt::patterns::PatternHit>& hits) {
    os << "[";
    for (std::size_t j = 0; j < hits.size(); ++j) {
        const auto& ht = hits[j];
        if (j > 0) os << ",";
        os << "{"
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
    os << "]";
}

bool parse_csv_row(const std::string& line, double (&vals)[5], int& out_k) {
    if (line.empty()) return false;
    if (line[0] == 'o' || line[0] == 'O' || line[0] == '#') return false;
    std::stringstream ss(line);
    std::string tok;
    int k = 0;
    while (std::getline(ss, tok, ',') && k < 5) {
        try {
            vals[k] = std::stod(tok);
        } catch (...) {
            return false;
        }
        ++k;
    }
    if (k < 4) return false;
    out_k = k;
    return true;
}

} // namespace

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    using smt::patterns::TrendMode;
    TrendMode trend_mode = TrendMode::Ema20_50;
    std::size_t scan_bars = 80;
    std::size_t max_hits = 12;
    int min_score = 0;
    bool batch_mode = false;

    for (int a = 1; a < argc; ++a) {
        const std::string arg = argv[a];
        if (arg == "--batch") {
            batch_mode = true;
        } else if (arg == "--trend" && a + 1 < argc) {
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

    std::cout << std::fixed << std::setprecision(4);

    if (batch_mode) {
        const auto t0 = std::chrono::steady_clock::now();
        std::string line;
        long long current_id = -1;
        smt::patterns::OhlcSoA soa;
        soa.reserve(400);
        bool first_out = true;

        std::cout << "{"
                  << "\"available\":true,"
                  << "\"engine\":\"cpp-20\","
                  << "\"version\":\"v6.9\","
                  << "\"catalog_size\":" << smt::patterns::kCatalogSize << ","
                  << "\"trend_mode\":\"" << smt::patterns::trend_mode_key(trend_mode) << "\","
                  << "\"trend_label\":\"" << smt::patterns::trend_mode_label(trend_mode) << "\","
                  << "\"instruments\":[";

        auto flush_current = [&]() {
            if (current_id < 0 || soa.size() < 5) {
                soa = smt::patterns::OhlcSoA{};
                soa.reserve(400);
                return;
            }
            soa.trim_tail(1200);
            const auto res = smt::patterns::scan_recent(soa, trend_mode, scan_bars, max_hits, min_score);
            if (!res.available) return;
            const char* trend_str = (res.current_trend > 0) ? "UP" : ((res.current_trend < 0) ? "DOWN" : "NEUTRAL");
            if (!first_out) std::cout << ",";
            first_out = false;
            std::cout << "{"
                      << "\"id\":" << current_id << ","
                      << "\"bars\":" << res.bars << ","
                      << "\"trend\":\"" << trend_str << "\","
                      << "\"atr14\":" << res.last_atr14 << ","
                      << "\"has_volume\":" << (res.has_volume ? "true" : "false") << ","
                      << "\"elapsed_us\":" << res.elapsed_us << ","
                      << "\"hits\":";
            write_hits_json(std::cout, res.hits);
            std::cout << "}";
            soa = smt::patterns::OhlcSoA{};
            soa.reserve(400);
        };

        while (std::getline(std::cin, line)) {
            if (line.rfind("@INST ", 0) == 0) {
                flush_current();
                current_id = std::atoll(line.c_str() + 6);
                continue;
            }
            double vals[5] = {0.0, 0.0, 0.0, 0.0, 0.0};
            int k = 0;
            if (current_id >= 0 && parse_csv_row(line, vals, k)) {
                soa.push(vals[0], vals[1], vals[2], vals[3], k >= 5 ? vals[4] : 0.0);
            }
        }
        flush_current();

        const auto t1 = std::chrono::steady_clock::now();
        const auto total_us = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();
        std::cout << "],\"total_elapsed_us\":" << total_us << "}\n";
        return 0;
    }

    smt::patterns::OhlcSoA soa;
    soa.reserve(1200);
    std::string line;
    while (std::getline(std::cin, line)) {
        double vals[5] = {0.0, 0.0, 0.0, 0.0, 0.0};
        int k = 0;
        if (parse_csv_row(line, vals, k)) {
            soa.push(vals[0], vals[1], vals[2], vals[3], k >= 5 ? vals[4] : 0.0);
        }
    }

    soa.trim_tail(1200);
    const auto res = smt::patterns::scan_recent(soa, trend_mode, scan_bars, max_hits, min_score);
    if (!res.available) {
        std::cout << "{\"available\":false,\"engine\":\"cpp-20\",\"version\":\"v6.9\",\"reason\":\""
                  << res.reason << "\",\"bars\":" << res.bars << "}\n";
        return 0;
    }

    const char* trend_str = (res.current_trend > 0) ? "UP" : ((res.current_trend < 0) ? "DOWN" : "NEUTRAL");
    std::cout << "{"
              << "\"available\":true,"
              << "\"engine\":\"cpp-20\","
              << "\"version\":\"v6.9\","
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
              << "\"hits\":";
    write_hits_json(std::cout, res.hits);
    std::cout << "}\n";
    return 0;
}
