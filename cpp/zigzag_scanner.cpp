// Standalone C++20 CLI for ZigZag pivots & Classic / Harmonic Fibonacci formations (v6.11).
// Reads lines: O H L C [V] from stdin, prints single-line strict JSON to stdout.
// Flags: --dev <pct> (default 1.5), --tol <ratio> (default 0.08), --max-bars <N> (default 1200)

#include "zigzag_engine.hpp"

#include <chrono>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace {

void print_pivot(std::ostream& os, const smt_zz::Pivot& p) {
    os << "{\"idx\":" << p.idx
       << ",\"price\":" << std::fixed << std::setprecision(4) << p.price
       << ",\"kind\":\"" << (p.kind > 0 ? "H" : "L") << "\"}";
}

} // namespace

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    double dev_pct = 1.5;
    double fib_tol = 0.08;
    std::size_t max_bars = 1200;

    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--dev" && i + 1 < argc) dev_pct = std::atof(argv[++i]);
        else if (a == "--tol" && i + 1 < argc) fib_tol = std::atof(argv[++i]);
        else if (a == "--max-bars" && i + 1 < argc) {
            long long v = std::atoll(argv[++i]);
            if (v > 10 && v <= 5000) max_bars = static_cast<std::size_t>(v);
        }
    }

    std::vector<smt_zz::Bar> bars;
    bars.reserve(512);
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        std::istringstream iss(line);
        double o = 0, h = 0, l = 0, c = 0;
        if (iss >> o >> h >> l >> c) {
            bars.push_back(smt_zz::Bar{o, h, l, c});
        }
    }
    if (bars.size() > max_bars) {
        bars.erase(bars.begin(), bars.begin() + static_cast<std::ptrdiff_t>(bars.size() - max_bars));
    }

    const auto t0 = std::chrono::steady_clock::now();
    const auto res = smt_zz::analyze_zigzag(bars, dev_pct, fib_tol);
    const auto elapsed_us = std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now() - t0
    ).count();

    std::cout << "{\"available\":true,\"engine\":\"cpp-20\",\"version\":\"v6.11\""
              << ",\"bars\":" << res.bars
              << ",\"dev_pct\":" << std::fixed << std::setprecision(2) << res.dev_pct
              << ",\"fib_tol\":" << std::fixed << std::setprecision(3) << res.fib_tol
              << ",\"elapsed_us\":" << elapsed_us
              << ",\"pivot_count\":" << res.pivots.size()
              << ",\"pivots\":[";
    for (std::size_t i = 0; i < res.pivots.size(); ++i) {
        if (i) std::cout << ',';
        print_pivot(std::cout, res.pivots[i]);
    }
    std::cout << "],\"formations\":[";
    for (std::size_t i = 0; i < res.formations.size(); ++i) {
        if (i) std::cout << ',';
        const auto& f = res.formations[i];
        std::cout << "{\"code\":\"" << f.code << "\""
                  << ",\"category\":\"" << f.category << "\""
                  << ",\"direction\":" << f.direction
                  << ",\"score\":" << f.score
                  << ",\"has_ratios\":" << (f.has_ratios ? "true" : "false")
                  << ",\"ab_xa\":" << std::fixed << std::setprecision(3) << f.ab_xa
                  << ",\"bc_ab\":" << std::fixed << std::setprecision(3) << f.bc_ab
                  << ",\"cd_bc\":" << std::fixed << std::setprecision(3) << f.cd_bc
                  << ",\"ad_xa\":" << std::fixed << std::setprecision(3) << f.ad_xa
                  << ",\"pivots\":[";
        for (std::size_t j = 0; j < f.pivots.size(); ++j) {
            if (j) std::cout << ',';
            print_pivot(std::cout, f.pivots[j]);
        }
        std::cout << "]}";
    }
    std::cout << "]}\n";
    return 0;
}
