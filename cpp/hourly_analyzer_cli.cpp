// Standalone C++20 EOD Hourly Distribution & Technical Feature Analyzer CLI.
// Input (stdin): CSV lines `warsaw_hour,open,high,low,close,volume` (optional header).
// Output (stdout): JSON summary with hourly distribution, insights, Bollinger/MACD/Stochastic/VWAP/Z-Score & patterns.

#include "hourly_stats.hpp"
#include "pattern_scanner.hpp"

#include <chrono>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

int main() {
    const auto t0 = std::chrono::steady_clock::now();

    smt::IntradaySeriesSoA series;
    series.reserve(4096);

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        if (line[0] < '0' || line[0] > '9') continue; // skip header/comments

        std::stringstream ss(line);
        std::string tok;
        double vals[6]{};
        int idx = 0;
        while (std::getline(ss, tok, ',') && idx < 6) {
            try { vals[idx] = std::stod(tok); } catch (...) { vals[idx] = 0.0; }
            ++idx;
        }
        if (idx < 5) continue;
        series.push_back(static_cast<int>(vals[0]), vals[1], vals[2], vals[3], vals[4], idx >= 6 ? vals[5] : 0.0);
    }

    const auto report = smt::compute_hourly_distribution(series, 10);
    const auto bb = smt::compute_bollinger(series.close, 20, 2.0);
    const auto macd = smt::compute_macd(series.close, 12, 26, 9);
    const auto stoch = smt::compute_stochastic(series.high, series.low, series.close, 14, 3);
    const double vwap = smt::compute_vwap(series.high, series.low, series.close, series.volume);
    const double obv = smt::compute_obv(series.close, series.volume);
    const double zscore = smt::compute_zscore(series.close, 20);
    const auto regime = smt::compute_sma_regime(series.close);
    const auto risk = smt::compute_risk_metrics(series.close, 252.0);
    const std::string pattern = smt::detect_multibar_pattern(series.open, series.high, series.low, series.close);

    const auto t1 = std::chrono::steady_clock::now();
    const double elapsed_us = std::chrono::duration<double, std::micro>(t1 - t0).count();

    std::cout << std::fixed << std::setprecision(4);
    std::cout << "{"
              << "\"engine\":\"cpp20-hourly-analyzer\","
              << "\"bars\":" << series.size() << ","
              << "\"elapsed_us\":" << elapsed_us << ","
              << "\"pattern\":\"" << pattern << "\","
              << "\"indicators\":{"
              << "\"bollinger_upper\":" << bb.upper << ","
              << "\"bollinger_mid\":" << bb.middle << ","
              << "\"bollinger_lower\":" << bb.lower << ","
              << "\"bollinger_pct_b\":" << bb.percent_b << ","
              << "\"macd\":" << macd.macd << ","
              << "\"macd_signal\":" << macd.signal << ","
              << "\"macd_hist\":" << macd.histogram << ","
              << "\"stoch_k\":" << stoch.k << ","
              << "\"stoch_d\":" << stoch.d << ","
              << "\"vwap\":" << vwap << ","
              << "\"obv\":" << obv << ","
              << "\"zscore20\":" << zscore << ","
              << "\"sma_regime_valid\":" << (regime.valid ? "true" : "false") << ","
              << "\"sma_regime_score\":" << regime.score
              << "},"
              << "\"risk\":{"
              << "\"total_return_pct\":" << risk.total_return_pct << ","
              << "\"ann_vol_pct\":" << risk.annualized_vol_pct << ","
              << "\"sharpe\":" << risk.sharpe << ","
              << "\"sortino\":" << risk.sortino << ","
              << "\"max_drawdown_pct\":" << risk.max_drawdown_pct
              << "},"
              << "\"insights\":{"
              << "\"strongest_up_hour\":" << smt::format_hour_label(report.insights.strongest_up_hour) << ","
              << "\"strongest_up_pct\":" << report.insights.strongest_up_pct << ","
              << "\"strongest_down_hour\":" << smt::format_hour_label(report.insights.strongest_down_hour) << ","
              << "\"strongest_down_pct\":" << report.insights.strongest_down_pct << ","
              << "\"peak_volume_hour\":" << smt::format_hour_label(report.insights.peak_volume_hour) << ","
              << "\"peak_volume\":" << report.insights.peak_volume << ","
              << "\"best_net_hour\":" << smt::format_hour_label(report.insights.best_net_hour) << ","
              << "\"best_net_pct\":" << report.insights.best_net_pct
              << "},"
              << "\"hours\":[";
    for (std::size_t i = 0; i < report.buckets.size(); ++i) {
        const auto& r = report.buckets[i];
        if (i) std::cout << ",";
        std::cout << "{"
                  << "\"hour\":" << r.hour << ","
                  << "\"label\":" << smt::format_hour_label(r.hour) << ","
                  << "\"candles\":" << r.candles << ","
                  << "\"up\":" << r.up << ","
                  << "\"down\":" << r.down << ","
                  << "\"flat\":" << r.flat << ","
                  << "\"up_pct\":" << r.up_pct << ","
                  << "\"down_pct\":" << r.down_pct << ","
                  << "\"flat_pct\":" << r.flat_pct << ","
                  << "\"avg_up_pct\":" << r.avg_up_pct << ","
                  << "\"avg_down_pct\":" << r.avg_down_pct << ","
                  << "\"avg_net_pct\":" << r.avg_net_pct << ","
                  << "\"total_volume\":" << r.total_volume << ","
                  << "\"up_down_edge\":" << r.up_down_edge
                  << "}";
    }
    std::cout << "]}\n";
    return 0;
}
