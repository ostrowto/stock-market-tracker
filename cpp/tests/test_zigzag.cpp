// Standalone C++20 unit tests for cpp/zigzag_engine.hpp (v6.11).

#include "../zigzag_engine.hpp"

#include <chrono>
#include <cmath>
#include <iostream>
#include <string>
#include <vector>

namespace {

int g_pass = 0;
int g_fail = 0;

void check(bool cond, const std::string& label) {
    if (cond) {
        ++g_pass;
    } else {
        ++g_fail;
        std::cerr << "[FAIL] " << label << "\n";
    }
}

// Build smooth synthetic OHLC path connecting anchor (bar_idx, price) points.
std::vector<smt_zz::Bar> make_path(const std::vector<double>& anchors, int seg = 6) {
    std::vector<smt_zz::Bar> bars;
    for (std::size_t k = 0; k + 1 < anchors.size(); ++k) {
        const double p0 = anchors[k];
        const double p1 = anchors[k + 1];
        for (int s = 0; s < seg; ++s) {
            const double t = static_cast<double>(s) / static_cast<double>(seg);
            const double v = p0 + (p1 - p0) * t;
            bars.push_back(smt_zz::Bar{v, v + 0.05, v - 0.05, v});
        }
    }
    const double last = anchors.back();
    bars.push_back(smt_zz::Bar{last, last + 0.05, last - 0.05, last});
    return bars;
}

bool has_code(const smt_zz::AnalysisResult& r, const std::string& code) {
    for (const auto& f : r.formations) {
        if (f.code == code) return true;
    }
    return false;
}

bool pivots_alternate(const std::vector<smt_zz::Pivot>& p) {
    for (std::size_t i = 1; i < p.size(); ++i) {
        if (p[i].kind == p[i - 1].kind) return false;
        if (p[i].idx <= p[i - 1].idx) return false;
    }
    return true;
}

} // namespace

int main() {
    // 1. Empty / short / flat guards
    check(smt_zz::analyze_zigzag({}).pivots.empty(), "empty bars -> empty pivots");
    check(smt_zz::analyze_zigzag(make_path({100, 101}, 2)).formations.empty(), "short bars -> no formations");
    std::vector<smt_zz::Bar> flat(40, smt_zz::Bar{100.0, 100.0, 100.0, 100.0});
    check(smt_zz::analyze_zigzag(flat, 1.5, 0.08).pivots.empty(), "flat bars -> no pivots");

    // 2. Double Top (H=110, L=100, H=110.2)
    auto dt = smt_zz::analyze_zigzag(make_path({95, 110, 100, 110.2, 99}), 2.0, 0.08);
    check(pivots_alternate(dt.pivots), "double top pivots alternate");
    check(has_code(dt, "DOUBLE_TOP"), "detects DOUBLE_TOP");

    // 3. Double Bottom (L=90, H=102, L=90.3)
    auto db = smt_zz::analyze_zigzag(make_path({105, 90, 102, 90.3, 104}), 2.0, 0.08);
    check(pivots_alternate(db.pivots), "double bottom pivots alternate");
    check(has_code(db, "DOUBLE_BOTTOM"), "detects DOUBLE_BOTTOM");

    // 4. Head & Shoulders (108 - 98 - 116 - 98.2 - 108.4)
    auto hs = smt_zz::analyze_zigzag(make_path({94, 108, 98, 116, 98.2, 108.4, 96}), 2.0, 0.08);
    check(has_code(hs, "HEAD_AND_SHOULDERS"), "detects HEAD_AND_SHOULDERS");

    // 5. Inverse Head & Shoulders (92 - 102 - 84 - 101.8 - 91.8)
    auto ihs = smt_zz::analyze_zigzag(make_path({106, 92, 102, 84, 101.8, 91.8, 104}), 2.0, 0.08);
    check(has_code(ihs, "INVERSE_HEAD_AND_SHOULDERS"), "detects INVERSE_HEAD_AND_SHOULDERS");

    // 6. Ascending / Descending / Symmetrical Triangles
    auto atri = smt_zz::analyze_zigzag(make_path({90, 110, 94, 110.2, 99, 106}), 2.0, 0.08);
    check(has_code(atri, "ASCENDING_TRIANGLE"), "detects ASCENDING_TRIANGLE");
    auto dtri = smt_zz::analyze_zigzag(make_path({112, 95, 108, 95.2, 103, 98}), 2.0, 0.08);
    check(has_code(dtri, "DESCENDING_TRIANGLE"), "detects DESCENDING_TRIANGLE");
    auto stri = smt_zz::analyze_zigzag(make_path({115, 92, 110, 97, 105, 100}), 2.0, 0.08);
    check(has_code(stri, "SYMMETRICAL_TRIANGLE"), "detects SYMMETRICAL_TRIANGLE");

    // 7. Harmonic Bullish ABCD (A=110, B=100, C=106.18, D=96.18 -> BC/AB=0.618, CD/AB=1.0, CD/BC=1.618)
    auto abcd_bull = smt_zz::analyze_zigzag(make_path({95, 110, 100, 106.18, 96.18, 104}), 2.0, 0.08);
    check(has_code(abcd_bull, "ABCD_BULL"), "detects ABCD_BULL");

    // 8. Harmonic Bearish ABCD (A=100, B=110, C=103.82, D=113.82)
    auto abcd_bear = smt_zz::analyze_zigzag(make_path({112, 100, 110, 103.82, 113.82, 106}), 2.0, 0.08);
    check(has_code(abcd_bear, "ABCD_BEAR"), "detects ABCD_BEAR");

    // 9. Harmonic Bullish Gartley (X=100, A=120, B=107.64 [0.618], C=115.28 [0.618 of AB], D=104.28 [0.786 of XA])
    auto gb = smt_zz::analyze_zigzag(make_path({108, 100, 120, 107.64, 115.28, 104.28, 116}), 2.0, 0.08);
    check(has_code(gb, "GARTLEY_BULL"), "detects GARTLEY_BULL");

    // 10. Harmonic Bearish Gartley (X=120, A=100, B=112.36, C=104.72, D=115.72)
    auto gbr = smt_zz::analyze_zigzag(make_path({112, 120, 100, 112.36, 104.72, 115.72, 105}), 2.0, 0.08);
    check(has_code(gbr, "GARTLEY_BEAR"), "detects GARTLEY_BEAR");

    // 11. Harmonic Bullish Bat (X=100, A=120, B=111.0 [0.45 of XA], C=116.5 [0.61 of AB], D=102.28 [0.886 of XA])
    auto bb = smt_zz::analyze_zigzag(make_path({110, 100, 120, 111.0, 116.5, 102.28, 114}), 2.0, 0.08);
    check(has_code(bb, "BAT_BULL"), "detects BAT_BULL");

    // 12. Strict tolerance rejects distorted Gartley
    auto bad_g = smt_zz::analyze_zigzag(make_path({108, 100, 120, 107.64, 115.28, 101.0, 116}), 2.0, 0.03);
    check(!has_code(bad_g, "GARTLEY_BULL"), "strict tolerance rejects distorted GARTLEY_BULL");

    // 13. 2000-bar performance guard
    std::vector<smt_zz::Bar> perf;
    perf.reserve(2000);
    for (int i = 0; i < 2000; ++i) {
        const double px = 100.0 + 10.0 * std::sin(i * 0.12) + 3.0 * std::cos(i * 0.05);
        perf.push_back(smt_zz::Bar{px, px + 0.5, px - 0.5, px});
    }
    const auto t0 = std::chrono::steady_clock::now();
    const auto pr = smt_zz::analyze_zigzag(perf, 2.0, 0.08);
    const auto us = std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now() - t0
    ).count();
    std::cout << "[PERF] 2000 bars ZigZag+classic+harmonic scan: " << us << " us (pivots="
              << pr.pivots.size() << ", formations=" << pr.formations.size() << ")\n";
    check(pivots_alternate(pr.pivots), "perf run pivots alternate");
    check(us < 20000, "perf run < 20 ms");

    std::cout << "[SUMMARY] passed=" << g_pass << " failed=" << g_fail << "\n";
    return g_fail == 0 ? 0 : 1;
}
