// SPDX-License-Identifier: GPL-3.0-only
// Copyright (c) 2026 25A Research Team
#pragma once

#include <algorithm>
#include <vector>

namespace cumcm25a {

struct Win {
    double s = 0.0, e = 0.0;
};
inline double segLen(const std::vector<Win>& v) {
    double s = 0.0;
    for (const Win& w : v) s += w.e - w.s;
    return s;
}

inline std::vector<Win> mergeWins(const std::vector<Win>& a) {
    std::vector<Win> v = a;
    std::sort(v.begin(), v.end(), [](const Win& x, const Win& y) { return x.s < y.s; });
    std::vector<Win> out;
    for (const Win& w : v) {
        if (!out.empty() && w.s <= out.back().e) {
            if (w.e > out.back().e) out.back().e = w.e;
        } else {
            out.push_back(w);
        }
    }
    return out;
}

struct Seg {
    double s = 0.0, e = 0.0;
    int label = 0;
};

// Input segments must be ordered by start; eps is the maximum gap to bridge.
inline std::vector<Win> mergeSegs(const std::vector<Seg>& segs, int label, double eps) {
    std::vector<Win> out;
    for (const Seg& s : segs) {
        if (s.label != label) continue;
        if (!out.empty() && s.s - out.back().e <= eps) {
            if (s.e > out.back().e) out.back().e = s.e;
        } else {
            out.push_back({s.s, s.e});
        }
    }
    return out;
}

}  // namespace cumcm25a
