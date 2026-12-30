#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <iomanip>
#include <sstream>
#include <string>
#include <vector>

namespace smt {

/**
 * Cache-friendly Structure-of-Arrays (SoA) container for intraday candles
 * used by the end-of-day hourly distribution and pattern discovery engine.
 */
struct IntradaySeriesSoA {
    std::vector<int> warsaw_hour;   // 0..23 CET/CEST
    std::vector<double> open;
    std::vector<double> high;
    std::vector<double> low;
    std::vector<double> close;
    std::vector<double> volume;

    void reserve(std::size_t n) {
        warsaw_hour.reserve(n);
        open.reserve(n);
        high.reserve(n);
        low.reserve(n);
        close.reserve(n);
        volume.reserve(n);
    }

    void push_back(int hour, double o, double h, double l, double c, double v) {
        warsaw_hour.push_back(hour);
        open.push_back(o);
        high.push_back(h);
        low.push_back(l);
        close.push_back(c);
        volume.push_back(v);
    }

    [[nodiscard]] std::size_t size() const noexcept { return close.size(); }
};

struct HourlyBucketSummary {
    int hour = 0;
    std::size_t candles = 0;
    std::size_t up = 0;
    std::size_t down = 0;
    std::size_t flat = 0;
    double up_pct = 0.0;
    double down_pct = 0.0;
    double flat_pct = 0.0;
    double avg_up_pct = 0.0;
    double avg_down_pct = 0.0;
    double avg_net_pct = 0.0;
    double total_volume = 0.0;
    double up_down_edge = 0.0; // (up - down) / total
};

struct HourlyInsights {
    int strongest_up_hour = -1;
    double strongest_up_pct = 0.0;
    int strongest_down_hour = -1;
    double strongest_down_pct = 0.0;
    int peak_volume_hour = -1;
    double peak_volume = 0.0;
    int best_net_hour = -1;
    double best_net_pct = 0.0;
    int worst_net_hour = -1;
    double worst_net_pct = 0.0;
};

struct HourlyReport {
    std::vector<HourlyBucketSummary> buckets;
    HourlyInsights insights;
};

inline int classify_direction(double o, double c) noexcept {
    const double eps = std::max(1e-9, std::abs(o) * 1e-7);
    if (c > o + eps) return 2; // bullish
    if (c < o - eps) return 1; // bearish
    return 0;                  // flat
}

inline HourlyReport compute_hourly_distribution(const IntradaySeriesSoA& s, std::size_t min_bars = 10) {
    struct Acc {
        std::size_t up = 0, down = 0, flat = 0;
        double up_sum = 0.0, down_sum = 0.0, net_sum = 0.0;
        std::size_t up_n = 0, down_n = 0, net_n = 0;
        double vol = 0.0;
    };

    std::array<Acc, 24> bins{};
    const std::size_t n = s.size();
    for (std::size_t i = 0; i < n; ++i) {
        const int h = s.warsaw_hour[i];
        if (h < 0 || h > 23) continue;
        const double o = s.open[i];
        const double c = s.close[i];
        if (!(c > 0.0)) continue;

        Acc& b = bins[static_cast<std::size_t>(h)];
        const int dir = classify_direction(o, c);
        const bool has_pct = o > 0.0;
        const double pct = has_pct ? ((c - o) / o) * 100.0 : 0.0;

        if (dir == 2) {
            ++b.up;
            if (has_pct) { b.up_sum += pct; ++b.up_n; b.net_sum += pct; ++b.net_n; }
        } else if (dir == 1) {
            ++b.down;
            if (has_pct) { b.down_sum += pct; ++b.down_n; b.net_sum += pct; ++b.net_n; }
        } else {
            ++b.flat;
            if (has_pct) { ++b.net_n; }
        }
        if (s.volume[i] >= 0.0) b.vol += s.volume[i];
    }

    HourlyReport report;
    report.buckets.reserve(24);
    for (int h = 0; h < 24; ++h) {
        const Acc& b = bins[static_cast<std::size_t>(h)];
        const std::size_t total = b.up + b.down + b.flat;
        if (total == 0) continue;

        HourlyBucketSummary row;
        row.hour = h;
        row.candles = total;
        row.up = b.up;
        row.down = b.down;
        row.flat = b.flat;
        row.up_pct = (static_cast<double>(b.up) / static_cast<double>(total)) * 100.0;
        row.down_pct = (static_cast<double>(b.down) / static_cast<double>(total)) * 100.0;
        row.flat_pct = (static_cast<double>(b.flat) / static_cast<double>(total)) * 100.0;
        row.avg_up_pct = b.up_n ? (b.up_sum / static_cast<double>(b.up_n)) : 0.0;
        row.avg_down_pct = b.down_n ? (b.down_sum / static_cast<double>(b.down_n)) : 0.0;
        row.avg_net_pct = b.net_n ? (b.net_sum / static_cast<double>(b.net_n)) : 0.0;
        row.total_volume = b.vol;
        row.up_down_edge = (static_cast<double>(b.up) - static_cast<double>(b.down)) / static_cast<double>(total);
        report.buckets.push_back(row);
    }

    // Determine strongest recurring hours meeting minimum sample size
    auto pick_insights = [&](std::size_t threshold) {
        bool any = false;
        for (const auto& r : report.buckets) {
            if (r.candles < threshold) continue;
            if (!any) {
                any = true;
                report.insights.strongest_up_hour = r.hour;
                report.insights.strongest_up_pct = r.up_pct;
                report.insights.strongest_down_hour = r.hour;
                report.insights.strongest_down_pct = r.down_pct;
                report.insights.peak_volume_hour = r.hour;
                report.insights.peak_volume = r.total_volume;
                report.insights.best_net_hour = r.hour;
                report.insights.best_net_pct = r.avg_net_pct;
                report.insights.worst_net_hour = r.hour;
                report.insights.worst_net_pct = r.avg_net_pct;
                continue;
            }
            if (r.up_pct > report.insights.strongest_up_pct) {
                report.insights.strongest_up_hour = r.hour;
                report.insights.strongest_up_pct = r.up_pct;
            }
            if (r.down_pct > report.insights.strongest_down_pct) {
                report.insights.strongest_down_hour = r.hour;
                report.insights.strongest_down_pct = r.down_pct;
            }
            if (r.total_volume > report.insights.peak_volume) {
                report.insights.peak_volume_hour = r.hour;
                report.insights.peak_volume = r.total_volume;
            }
            if (r.avg_net_pct > report.insights.best_net_pct) {
                report.insights.best_net_hour = r.hour;
                report.insights.best_net_pct = r.avg_net_pct;
            }
            if (r.avg_net_pct < report.insights.worst_net_pct) {
                report.insights.worst_net_hour = r.hour;
                report.insights.worst_net_pct = r.avg_net_pct;
            }
        }
        return any;
    };

    if (!pick_insights(min_bars)) {
        pick_insights(1);
    }
    return report;
}

inline std::string format_hour_label(int h) {
    if (h < 0 || h > 23) return "null";
    std::ostringstream oss;
    oss << "\"" << std::setw(2) << std::setfill('0') << h << ":00\"";
    return oss.str();
}

} // namespace smt
