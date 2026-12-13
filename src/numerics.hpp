// SPDX-License-Identifier: GPL-3.0-only
// Copyright (c) 2026 25A Research Team
#pragma once

#include <algorithm>
#include <cmath>
#include "vec3.h"
#include <limits>
#include <vector>

namespace cumcm25a {

using ::Vec3;

constexpr double PI     = 3.141592653589793238462643383279502884;
constexpr double TWO_PI = 6.283185307179586476925286766559005768;

// Real-root routines used by the angular minimizer. See the numerical notes.
inline int solveQuadratic(double a, double b, double cc, double* out) {
    if (a == 0.0) {
        if (b == 0.0) return 0;
        out[0] = -cc / b;
        return 1;
    }
    double disc = b * b - 4.0 * a * cc;
    if (disc < 0.0) return 0;
    double sq = std::sqrt(disc);
    out[0] = (-b - sq) / (2.0 * a);
    out[1] = (-b + sq) / (2.0 * a);
    return 2;
}

inline double cbrtSigned(double x) { return std::copysign(std::pow(std::fabs(x), 1.0 / 3.0), x); }

inline int solveCubic(double a, double b, double c, double d, double* out) {
    if (a == 0.0) return solveQuadratic(b, c, d, out);
    b /= a; c /= a; d /= a;
    double p = c - b * b / 3.0;
    double q = 2.0 * b * b * b / 27.0 - b * c / 3.0 + d;
    double disc = (q / 2.0) * (q / 2.0) + (p / 3.0) * (p / 3.0) * (p / 3.0);
    if (disc > 0.0) {
        double s = std::sqrt(disc);
        out[0] = cbrtSigned(-q / 2.0 + s) + cbrtSigned(-q / 2.0 - s) - b / 3.0;
        return 1;
    }
    double r = std::sqrt(std::max(0.0, -(p * p * p) / 27.0));
    if (r <= 0.0) { out[0] = -b / 3.0; return 1; }
    double arg = std::max(-1.0, std::min(1.0, -q / (2.0 * r)));
    double phi = std::acos(arg);
    double m = 2.0 * std::sqrt(-p / 3.0);
    for (int k = 0; k < 3; ++k) out[k] = m * std::cos((phi + TWO_PI * k) / 3.0) - b / 3.0;
    return 3;
}

inline int solveQuartic(double a4, double a3, double a2, double a1, double a0, double* out) {
    double scale = std::max({std::fabs(a4), std::fabs(a3), std::fabs(a2), std::fabs(a1),
                             std::fabs(a0)});
    if (scale == 0.0) return 0;
    if (std::fabs(a4) <= 1e-13 * scale) {
        if (std::fabs(a3) <= 1e-13 * scale) return solveQuadratic(a2, a1, a0, out);
        return solveCubic(a3, a2, a1, a0, out);
    }
    double b = a3 / a4, c = a2 / a4, d = a1 / a4, e = a0 / a4;
    double p = c - 3.0 * b * b / 8.0;
    double q = d - b * c / 2.0 + b * b * b / 8.0;
    double rr = e - b * d / 4.0 + b * b * c / 16.0 - 3.0 * b * b * b * b / 256.0;

    double tmp[4];
    int n = 0;
    if (std::fabs(q) <= 1e-14 * std::max({1.0, std::fabs(p), std::fabs(rr)})) {
        int nq = solveQuadratic(1.0, p, rr, tmp);        // 双二次
        for (int i = 0; i < nq; ++i) {
            if (tmp[i] >= 0.0) {
                double sw = std::sqrt(tmp[i]);
                if (n < 4) out[n++] = sw;
                if (n < 4) out[n++] = -sw;
            }
        }
    } else {
        double cr[3];
        int nc = solveCubic(1.0, 2.0 * p, p * p - 4.0 * rr, -q * q, cr);
        double s = -std::numeric_limits<double>::infinity();
        for (int i = 0; i < nc; ++i) s = std::max(s, cr[i]);
        if (s > 0.0) {
            double alpha = std::sqrt(s);
            double beta = ((p + s) - q / alpha) / 2.0;
            double gamma = ((p + s) + q / alpha) / 2.0;
            for (int k = 0; k < 2; ++k) {
                double bb = (k == 0) ? alpha : -alpha;
                double ccc = (k == 0) ? beta : gamma;
                double yr[2];
                int ny = solveQuadratic(1.0, bb, ccc, yr);
                for (int i = 0; i < ny; ++i) if (n < 4) out[n++] = yr[i] - b / 4.0;
            }
        }
    }
    // 牛顿抛光（对原四次多项式）
    for (int i = 0; i < n; ++i) {
        double z = out[i];
        for (int it = 0; it < 3; ++it) {
            double val = (((a4 * z + a3) * z + a2) * z + a1) * z + a0;
            double der = ((4.0 * a4 * z + 3.0 * a3) * z + 2.0 * a2) * z + a1;
            if (der == 0.0) break;
            double step = val / der;
            z -= step;
            if (std::fabs(step) <= 1e-16 * (1.0 + std::fabs(z))) break;
        }
        out[i] = z;
    }
    return n;
}

// ---------------------------------------------------------------------------
// 三角多项式 f(θ) = k0 + k1 cosθ + k2 sinθ + k3 cos2θ + k4 sin2θ
// ---------------------------------------------------------------------------
struct Trig {
    double k0 = 0.0, k1 = 0.0, k2 = 0.0, k3 = 0.0, k4 = 0.0;

    inline double eval(double th) const {
        const double s = std::sin(th), c = std::cos(th);
        return k0 + k1 * c + k2 * s + k3 * (c * c - s * s) + k4 * (2.0 * s * c);
    }
    inline double d1(double th) const {
        const double s = std::sin(th), c = std::cos(th);
        return -k1 * s + k2 * c - 4.0 * k3 * s * c + 2.0 * k4 * (c * c - s * s);
    }
    inline double d2(double th) const {
        const double s = std::sin(th), c = std::cos(th);
        return -k1 * c - k2 * s - 4.0 * k3 * (c * c - s * s) - 8.0 * k4 * s * c;
    }
};

// 在角区间 [lo, lo+len]（len ∈ (0, 2π]）上求 f 的最小值。
// 驻点 = 半角代换 u=tan(θ/2) 的四次方程实根 + u→∞（θ=π）候选；再并入区间端点。
// n_grid > 0 时叠加均匀网格 + 保护型牛顿的安全网（自检模式）。
inline double minTrigInterval(const Trig& f, double lo, double len, double* argmin, int* nroots,
                       int n_grid) {
    double best = f.eval(lo);
    double bestT = lo;
    auto consider = [&](double th) {
        double x = th - lo;
        x = std::fmod(x, TWO_PI);
        if (x < 0.0) x += TWO_PI;
        if (x <= len + 1e-15) {
            double v = f.eval(th);
            if (v < best) { best = v; bestT = th; }
        }
    };
    consider(lo);
    consider(lo + len);

    const double a4 = 2.0 * f.k4 - f.k2;
    const double a3 = 8.0 * f.k3 - 2.0 * f.k1;
    const double a2 = -12.0 * f.k4;
    const double a1 = -2.0 * f.k1 - 8.0 * f.k3;
    const double a0 = f.k2 + 2.0 * f.k4;
    int nr = 0;
    if (std::max({std::fabs(a4), std::fabs(a3), std::fabs(a2), std::fabs(a1), std::fabs(a0)}) >
        0.0) {
        double roots[4];
        nr = solveQuartic(a4, a3, a2, a1, a0, roots);
        for (int i = 0; i < nr; ++i) {
            double u = roots[i];
            if (!std::isfinite(u)) continue;
            double th = 2.0 * std::atan(u);
            for (int it = 0; it < 3; ++it) {          // 对 f' 的牛顿抛光
                double g = f.d1(th), h = f.d2(th);
                if (h == 0.0) break;
                double step = g / h;
                th -= step;
                if (std::fabs(step) <= 1e-16) break;
            }
            consider(th);
        }
    }
    consider(PI);                                    // u → ∞

    if (n_grid > 0) {
        const int NG = n_grid;
        std::vector<double> vals(NG + 1);
        for (int i = 0; i <= NG; ++i) vals[i] = f.eval(lo + len * i / NG);
        for (int i = 0; i <= NG; ++i) {
            double vl = (i > 0) ? vals[i - 1] : vals[NG - 1];
            double vr = (i < NG) ? vals[i + 1] : vals[1 % (NG + 1)];
            if (vals[i] <= vl && vals[i] <= vr) {
                double th = lo + len * static_cast<double>(i) / NG;
                for (int it = 0; it < 60; ++it) {
                    double g = f.d1(th), h = f.d2(th);
                    if (h == 0.0) break;
                    double step = g / h;
                    if (std::fabs(step) > 0.5) step = std::copysign(0.5, step);
                    th -= step;
                    if (std::fabs(step) <= 1e-15) break;
                }
                consider(th);
            }
        }
    }
    if (nroots) *nroots = nr;
    if (argmin) *argmin = bestT;
    return best;
}

// 角集合 { θ : A + B·cos(θ-φ) ≥ 0 } 的区间表示。
// 返回 0 = 空集，1 = 单区间（lo/len），2 = 全集。
inline int cosGeqSet(double A, double B, double phi, double* lo, double* len) {
    if (B < 0.0) { B = -B; phi += PI; }
    if (B <= 0.0) {
        if (A >= 0.0) { *lo = 0.0; *len = TWO_PI; return 2; }
        return 0;
    }
    double ratio = -A / B;
    if (ratio <= -1.0) { *lo = 0.0; *len = TWO_PI; return 2; }
    if (ratio > 1.0) return 0;
    double psi = std::acos(ratio);
    *lo = phi - psi;
    *len = 2.0 * psi;
    return 1;
}

}  // namespace cumcm25a
