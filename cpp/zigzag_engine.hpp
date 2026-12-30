#pragma once
// Clean-room C++20 ZigZag Pivot Extractor & Classic / Harmonic Fibonacci Formation Engine (v6.11).
// Conceptual reference (MIT): https://github.com/przemyslawbak/OHLC_Candlestick_Patterns
// Zero external dependencies; header-only for CLI, unit tests, and reuse.

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <string>
#include <vector>

namespace smt_zz {

struct Bar {
    double open = 0.0;
    double high = 0.0;
    double low = 0.0;
    double close = 0.0;
};

struct Pivot {
    std::size_t idx = 0;
    double price = 0.0;
    int kind = 0; // +1 = High, -1 = Low
};

struct Formation {
    std::string code;
    std::string category; // "classic" | "harmonic"
    int direction = 0;    // +1 bullish, -1 bearish, 0 neutral
    int score = 0;        // 0..99 structural confidence
    std::vector<Pivot> pivots;
    double ab_xa = 0.0;
    double bc_ab = 0.0;
    double cd_bc = 0.0;
    double ad_xa = 0.0;
    bool has_ratios = false;
};

struct AnalysisResult {
    std::size_t bars = 0;
    double dev_pct = 1.5;
    double fib_tol = 0.08;
    std::vector<Pivot> pivots;
    std::vector<Formation> formations;
};

inline bool near_ratio(double val, double target, double tol) {
    if (target <= 0.0 || !std::isfinite(val)) return false;
    return std::fabs(val - target) <= tol;
}

inline bool in_band(double val, double lo, double hi, double tol) {
    if (!std::isfinite(val)) return false;
    return val >= (lo - tol) && val <= (hi + tol);
}

inline double ratio_err_score(double err_sum, int count, double tol) {
    if (count <= 0 || tol <= 0.0) return 60.0;
    const double avg = err_sum / static_cast<double>(count);
    const double norm = std::clamp(avg / tol, 0.0, 1.5);
    return std::clamp(95.0 - norm * 35.0, 40.0, 96.0);
}

// Percentage-deviation ZigZag pivot extractor.
// Guarantees strictly alternating HIGH (+1) / LOW (-1) pivots.
inline std::vector<Pivot> extract_zigzag_pivots(const std::vector<Bar>& bars, double dev_pct = 1.5) {
    std::vector<Pivot> out;
    if (bars.size() < 3) return out;
    const double dev = std::clamp(dev_pct, 0.1, 25.0) / 100.0;

    std::size_t hi_idx = 0, lo_idx = 0;
    double hi_px = bars[0].high, lo_px = bars[0].low;
    int dir = 0; // 0 = undetermined, +1 = searching high, -1 = searching low

    for (std::size_t i = 1; i < bars.size(); ++i) {
        const double h = bars[i].high;
        const double l = bars[i].low;
        if (dir == 0) {
            if (h > hi_px) { hi_px = h; hi_idx = i; }
            if (l < lo_px) { lo_px = l; lo_idx = i; }
            if (lo_px > 0.0 && (h - lo_px) / lo_px >= dev && i > lo_idx) {
                out.push_back(Pivot{lo_idx, lo_px, -1});
                dir = 1;
                hi_idx = i;
                hi_px = h;
            } else if (hi_px > 0.0 && (hi_px - l) / hi_px >= dev && i > hi_idx) {
                out.push_back(Pivot{hi_idx, hi_px, +1});
                dir = -1;
                lo_idx = i;
                lo_px = l;
            }
        } else if (dir == 1) {
            if (h >= hi_px) {
                hi_px = h;
                hi_idx = i;
            } else if (hi_px > 0.0 && (hi_px - l) / hi_px >= dev) {
                out.push_back(Pivot{hi_idx, hi_px, +1});
                dir = -1;
                lo_idx = i;
                lo_px = l;
            }
        } else {
            if (l <= lo_px) {
                lo_px = l;
                lo_idx = i;
            } else if (lo_px > 0.0 && (h - lo_px) / lo_px >= dev) {
                out.push_back(Pivot{lo_idx, lo_px, -1});
                dir = 1;
                hi_idx = i;
                hi_px = h;
            }
        }
    }

    // Append current unconfirmed swing extreme so the latest leg is visible
    if (dir == 1) {
        if (out.empty() || out.back().idx != hi_idx) {
            out.push_back(Pivot{hi_idx, hi_px, +1});
        }
    } else if (dir == -1) {
        if (out.empty() || out.back().idx != lo_idx) {
            out.push_back(Pivot{lo_idx, lo_px, -1});
        }
    }
    return out;
}

inline AnalysisResult analyze_zigzag(const std::vector<Bar>& bars, double dev_pct = 1.5, double fib_tol = 0.08) {
    AnalysisResult res;
    res.bars = bars.size();
    res.dev_pct = std::clamp(dev_pct, 0.1, 25.0);
    res.fib_tol = std::clamp(fib_tol, 0.01, 0.25);

    if (bars.size() < 5) return res;
    res.pivots = extract_zigzag_pivots(bars, res.dev_pct);
    const auto& p = res.pivots;
    const std::size_t n = p.size();
    if (n < 3) return res;

    // Price-equality tolerance for classic chart formations derived smoothly from fib_tol
    const double px_tol = std::clamp(res.fib_tol * 0.25, 0.008, 0.05);

    auto add_formation = [&](Formation f) {
        res.formations.push_back(std::move(f));
    };

    // 1. 3-pivot classic: DOUBLE_TOP / DOUBLE_BOTTOM
    for (std::size_t i = 0; i + 2 < n; ++i) {
        const auto& a = p[i];
        const auto& b = p[i + 1];
        const auto& c = p[i + 2];
        if (a.kind == 1 && b.kind == -1 && c.kind == 1) {
            const double avg_h = 0.5 * (a.price + c.price);
            const double rel_diff = avg_h > 0.0 ? std::fabs(a.price - c.price) / avg_h : 1.0;
            const double depth = avg_h > 0.0 ? (avg_h - b.price) / avg_h : 0.0;
            if (rel_diff <= px_tol && depth >= res.dev_pct / 100.0) {
                const int sc = static_cast<int>(std::clamp(90.0 - (rel_diff / px_tol) * 30.0, 50.0, 92.0));
                add_formation(Formation{"DOUBLE_TOP", "classic", -1, sc, {a, b, c}});
            }
        } else if (a.kind == -1 && b.kind == 1 && c.kind == -1) {
            const double avg_l = 0.5 * (a.price + c.price);
            const double rel_diff = avg_l > 0.0 ? std::fabs(a.price - c.price) / avg_l : 1.0;
            const double bounce = avg_l > 0.0 ? (b.price - avg_l) / avg_l : 0.0;
            if (rel_diff <= px_tol && bounce >= res.dev_pct / 100.0) {
                const int sc = static_cast<int>(std::clamp(90.0 - (rel_diff / px_tol) * 30.0, 50.0, 92.0));
                add_formation(Formation{"DOUBLE_BOTTOM", "classic", +1, sc, {a, b, c}});
            }
        }
    }

    // 2. 4-pivot patterns: Triangles & AB=CD harmonics
    for (std::size_t i = 0; i + 3 < n; ++i) {
        const auto& a = p[i];
        const auto& b = p[i + 1];
        const auto& c = p[i + 2];
        const auto& d = p[i + 3];

        // Triangles (check pair of highs and pair of lows)
        if (a.kind == 1 && b.kind == -1 && c.kind == 1 && d.kind == -1) {
            const double h_diff = a.price > 0.0 ? (c.price - a.price) / a.price : 0.0;
            const double l_diff = b.price > 0.0 ? (d.price - b.price) / b.price : 0.0;
            if (std::fabs(h_diff) <= px_tol * 1.2 && l_diff > 0.005) {
                add_formation(Formation{"ASCENDING_TRIANGLE", "classic", +1, 72, {a, b, c, d}});
            } else if (std::fabs(l_diff) <= px_tol * 1.2 && h_diff < -0.005) {
                add_formation(Formation{"DESCENDING_TRIANGLE", "classic", -1, 72, {a, b, c, d}});
            } else if (h_diff < -0.005 && l_diff > 0.005) {
                add_formation(Formation{"SYMMETRICAL_TRIANGLE", "classic", 0, 68, {a, b, c, d}});
            }
        } else if (a.kind == -1 && b.kind == 1 && c.kind == -1 && d.kind == 1) {
            const double l_diff = a.price > 0.0 ? (c.price - a.price) / a.price : 0.0;
            const double h_diff = b.price > 0.0 ? (d.price - b.price) / b.price : 0.0;
            if (std::fabs(h_diff) <= px_tol * 1.2 && l_diff > 0.005) {
                add_formation(Formation{"ASCENDING_TRIANGLE", "classic", +1, 72, {a, b, c, d}});
            } else if (std::fabs(l_diff) <= px_tol * 1.2 && h_diff < -0.005) {
                add_formation(Formation{"DESCENDING_TRIANGLE", "classic", -1, 72, {a, b, c, d}});
            } else if (h_diff < -0.005 && l_diff > 0.005) {
                add_formation(Formation{"SYMMETRICAL_TRIANGLE", "classic", 0, 68, {a, b, c, d}});
            }
        }

        // AB=CD Harmonic
        const double ab = std::fabs(b.price - a.price);
        const double bc = std::fabs(c.price - b.price);
        const double cd = std::fabs(d.price - c.price);
        if (ab > 1e-9 && bc > 1e-9 && cd > 1e-9) {
            const double bc_ab = bc / ab;
            const double cd_bc = cd / bc;
            const double cd_ab = cd / ab;
            const bool valid_legs =
                ((a.kind == 1 && b.kind == -1 && c.kind == 1 && d.kind == -1 && c.price < a.price && d.price < b.price) ||
                 (a.kind == -1 && b.kind == 1 && c.kind == -1 && d.kind == 1 && c.price > a.price && d.price > b.price));
            if (valid_legs &&
                in_band(bc_ab, 0.382, 0.886, res.fib_tol) &&
                in_band(cd_bc, 1.13, 2.618, res.fib_tol) &&
                near_ratio(cd_ab, 1.0, res.fib_tol * 1.5)) {
                const bool bull = (a.kind == 1); // D is swing low -> bullish reversal
                const double err = std::fabs(cd_ab - 1.0);
                const int sc = static_cast<int>(ratio_err_score(err, 1, res.fib_tol * 1.5));
                Formation f{bull ? "ABCD_BULL" : "ABCD_BEAR", "harmonic", bull ? +1 : -1, sc, {a, b, c, d}};
                f.has_ratios = true;
                f.bc_ab = bc_ab;
                f.cd_bc = cd_bc;
                f.ad_xa = cd_ab;
                add_formation(std::move(f));
            }
        }
    }

    // 3. 5-pivot patterns: Head & Shoulders / Inverse H&S + Gartley / Bat
    for (std::size_t i = 0; i + 4 < n; ++i) {
        const auto& x = p[i];
        const auto& a = p[i + 1];
        const auto& b = p[i + 2];
        const auto& c = p[i + 3];
        const auto& d = p[i + 4];

        // Classic H&S (H-L-H-L-H)
        if (x.kind == 1 && a.kind == -1 && b.kind == 1 && c.kind == -1 && d.kind == 1) {
            const double avg_sh = 0.5 * (x.price + d.price);
            const double sh_diff = avg_sh > 0.0 ? std::fabs(x.price - d.price) / avg_sh : 1.0;
            const double avg_nk = 0.5 * (a.price + c.price);
            const double nk_diff = avg_nk > 0.0 ? std::fabs(a.price - c.price) / avg_nk : 1.0;
            if (b.price > x.price && b.price > d.price && sh_diff <= px_tol * 1.6 && nk_diff <= px_tol * 1.6) {
                const int sc = static_cast<int>(std::clamp(92.0 - ((sh_diff + nk_diff) / (px_tol * 3.2)) * 28.0, 56.0, 93.0));
                add_formation(Formation{"HEAD_AND_SHOULDERS", "classic", -1, sc, {x, a, b, c, d}});
            }
        } else if (x.kind == -1 && a.kind == 1 && b.kind == -1 && c.kind == 1 && d.kind == -1) {
            const double avg_sh = 0.5 * (x.price + d.price);
            const double sh_diff = avg_sh > 0.0 ? std::fabs(x.price - d.price) / avg_sh : 1.0;
            const double avg_nk = 0.5 * (a.price + c.price);
            const double nk_diff = avg_nk > 0.0 ? std::fabs(a.price - c.price) / avg_nk : 1.0;
            if (b.price < x.price && b.price < d.price && sh_diff <= px_tol * 1.6 && nk_diff <= px_tol * 1.6) {
                const int sc = static_cast<int>(std::clamp(92.0 - ((sh_diff + nk_diff) / (px_tol * 3.2)) * 28.0, 56.0, 93.0));
                add_formation(Formation{"INVERSE_HEAD_AND_SHOULDERS", "classic", +1, sc, {x, a, b, c, d}});
            }
        }

        // Harmonics: X-A-B-C-D
        const bool is_bull = (x.kind == -1 && a.kind == 1 && b.kind == -1 && c.kind == 1 && d.kind == -1);
        const bool is_bear = (x.kind == 1 && a.kind == -1 && b.kind == 1 && c.kind == -1 && d.kind == 1);
        if (!is_bull && !is_bear) continue;

        const double xa = std::fabs(a.price - x.price);
        const double ab = std::fabs(b.price - a.price);
        const double bc = std::fabs(c.price - b.price);
        const double cd = std::fabs(d.price - c.price);
        const double ad = std::fabs(a.price - d.price);
        if (xa <= 1e-9 || ab <= 1e-9 || bc <= 1e-9) continue;

        // D must retrace inside XA leg (for Gartley/Bat)
        const bool d_inside = is_bull ? (d.price > x.price && d.price < a.price)
                                      : (d.price < x.price && d.price > a.price);
        if (!d_inside) continue;

        const double ab_xa = ab / xa;
        const double bc_ab = bc / ab;
        const double cd_bc = cd / bc;
        const double ad_xa = ad / xa;

        // Gartley: AB/XA ≈ 0.618, BC/AB ∈ [0.382, 0.886], AD/XA ≈ 0.786
        if (near_ratio(ab_xa, 0.618, res.fib_tol) &&
            in_band(bc_ab, 0.382, 0.886, res.fib_tol) &&
            near_ratio(ad_xa, 0.786, res.fib_tol)) {
            const double err = std::fabs(ab_xa - 0.618) + std::fabs(ad_xa - 0.786);
            const int sc = static_cast<int>(ratio_err_score(err, 2, res.fib_tol));
            Formation f{is_bull ? "GARTLEY_BULL" : "GARTLEY_BEAR", "harmonic", is_bull ? +1 : -1, sc, {x, a, b, c, d}};
            f.has_ratios = true;
            f.ab_xa = ab_xa;
            f.bc_ab = bc_ab;
            f.cd_bc = cd_bc;
            f.ad_xa = ad_xa;
            add_formation(std::move(f));
        }

        // Bat: AB/XA ∈ [0.382, 0.50], BC/AB ∈ [0.382, 0.886], AD/XA ≈ 0.886
        if (in_band(ab_xa, 0.382, 0.50, res.fib_tol) &&
            in_band(bc_ab, 0.382, 0.886, res.fib_tol) &&
            near_ratio(ad_xa, 0.886, res.fib_tol)) {
            const double err = std::fabs(ad_xa - 0.886);
            const int sc = static_cast<int>(ratio_err_score(err, 1, res.fib_tol));
            Formation f{is_bull ? "BAT_BULL" : "BAT_BEAR", "harmonic", is_bull ? +1 : -1, sc, {x, a, b, c, d}};
            f.has_ratios = true;
            f.ab_xa = ab_xa;
            f.bc_ab = bc_ab;
            f.cd_bc = cd_bc;
            f.ad_xa = ad_xa;
            add_formation(std::move(f));
        }
    }

    // Sort newest-ending formations first, then highest score
    std::sort(res.formations.begin(), res.formations.end(), [](const Formation& a, const Formation& b) {
        const std::size_t ea = a.pivots.empty() ? 0 : a.pivots.back().idx;
        const std::size_t eb = b.pivots.empty() ? 0 : b.pivots.back().idx;
        if (ea != eb) return ea > eb;
        return a.score > b.score;
    });

    if (res.formations.size() > 24) res.formations.resize(24);
    return res;
}

} // namespace smt_zz
