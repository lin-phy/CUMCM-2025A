// ===========================================================================
// 精确遮蔽判定内核实现（圆盘 ⊆ 阴影锥，充要条件）
// 详见 occlusion_exact.h 头部说明与 plan_充要条件推导_圆锥截线路线.md 第 2–8 节。
// ===========================================================================
#include "occlusion_exact.h"

#include <algorithm>
#include <cmath>
#include <limits>
#include <vector>

namespace {

constexpr double PI     = 3.141592653589793238462643383279502884;
constexpr double TWO_PI = 6.283185307179586476925286766559005768;

// 判定容差：全部判定量在"相对量级 1e-13"内视为零（仅吸收舍入，见 REPORT 说明）。
double g_tol_rel = 1e-13;
inline bool passGeqZero(double v, double scale) { return v >= -g_tol_rel * scale; }

// ---------------------------------------------------------------------------
// 闭式多项式求根（与裁判 harness run_verdict.py 的 _quad/_cubic/_quartic 同构）
// ---------------------------------------------------------------------------
int solveQuadratic(double a, double b, double cc, double* out) {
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

double cbrtSigned(double x) { return std::copysign(std::pow(std::fabs(x), 1.0 / 3.0), x); }

int solveCubic(double a, double b, double c, double d, double* out) {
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

int solveQuartic(double a4, double a3, double a2, double a1, double a0, double* out) {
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
double minTrigInterval(const Trig& f, double lo, double len, double* argmin, int* nroots,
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
int cosGeqSet(double A, double B, double phi, double* lo, double* len) {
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

}  // namespace

namespace occlx {

// ---------------------------------------------------------------------------
// 主判定
// ---------------------------------------------------------------------------
static bool solveImpl(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r,
                      Diag* Dout, int n_grid, bool use_diag) {
    Diag dg;
    dg.safety_grid = n_grid;

    const Vec3 w = C - M;
    const double c2 = w.dot(w);
    const double c = std::sqrt(c2);
    dg.c = c;

    if (R <= 0.0) {
        // 退化：球收缩为点（K 为测度零集）。点目标按定义 (2.2) 判定；正半径圆盘必 false。
        dg.branch = OC_POINT_DEGEN;
        bool occ = false;
        if (r <= 0.0) {
            const Vec3 x = Pc - M;
            const double L2 = x.dot(x);
            const double p = x.dot(w);
            const bool inS = (Pc - C).norm2() <= 0.0;
            const bool ang = (p >= c * std::sqrt(L2));
            const bool dep = (L2 - p >= 0.0);
            occ = inS || (ang && dep);
        }
        dg.occluded = occ;
        if (Dout && use_diag) *Dout = dg;
        return occ;
    }

    if (c <= R) {                       // M 在闭球内/球面上
        dg.branch = OC_M_IN_BALL;
        dg.occluded = true;
        if (Dout && use_diag) *Dout = dg;
        return true;
    }

    // 盘平面（水平，法向 e_z）内几何
    const double H = Pc.z - M.z;                 // 视点到盘平面高度
    const double wn = w.z;
    const double sigma = std::hypot(w.x, w.y);
    const double k2 = (c - R) * (c + R);         // κ²（稳定形式）
    const double kappa = std::sqrt(k2);
    const Vec3 v0 = Pc - M;
    dg.H = H; dg.wn = wn; dg.sigma = sigma; dg.kappa = kappa;
    dg.alpha = std::asin(std::min(1.0, R / c));

    // 球心到圆盘的最近/最远距离
    const double dz = C.z - Pc.z;                // = wn - H
    const double lS = std::hypot(C.x - Pc.x, C.y - Pc.y);
    const double dmin = std::hypot(dz, std::max(0.0, lS - r));
    const double dmax = std::hypot(dz, lS + r);
    dg.dz = dz; dg.lS = lS; dg.dmin = dmin; dg.dmax = dmax;

    // 判定量量级（容差用）
    const double sclF = std::max(1.0, v0.norm2() * kappa * kappa + (v0.dot(w)) * (v0.dot(w)));
    const double sclL = std::max(1.0, std::fabs(v0.dot(w)) + r * sigma);
    const double sclG = std::max(1.0, c2);

    // 圆 (O=Pc, ρ=r) 上的三个三角多项式
    const double sigma2 = w.x * w.x + w.y * w.y;
    auto makeFtrig = [&](double Ox, double Oy, double Oz, double rho, Trig& f) {
        const Vec3 v(Ox - M.x, Oy - M.y, Oz - M.z);
        const Vec3 Av = w * v.dot(w) - v * k2;   // (w wᵀ - κ²I) v
        f.k0 = v.dot(Av) + rho * rho * (0.5 * sigma2 - k2);
        f.k1 = 2.0 * rho * Av.x;
        f.k2 = 2.0 * rho * Av.y;
        f.k3 = 0.5 * rho * rho * (w.x * w.x - w.y * w.y);
        f.k4 = rho * rho * w.x * w.y;
    };
    auto makeLtrig = [&](double Ox, double Oy, double Oz, double rho, Trig& f) {
        const Vec3 v(Ox - M.x, Oy - M.y, Oz - M.z);
        f.k0 = v.dot(w);
        f.k1 = rho * w.x;
        f.k2 = rho * w.y;
        f.k3 = 0.0;
        f.k4 = 0.0;
    };
    const Vec3 aMid = (M + C) * 0.5;
    auto makeGtrig = [&](double Ox, double Oy, double Oz, double rho, Trig& f) {
        const double dx = Ox - aMid.x, dy = Oy - aMid.y, dzz = Oz - aMid.z;
        f.k0 = dx * dx + dy * dy + dzz * dzz + rho * rho - 0.25 * c2;
        f.k1 = 2.0 * rho * dx;
        f.k2 = 2.0 * rho * dy;
        f.k3 = 0.0;
        f.k4 = 0.0;
    };

    if (dmax <= R) {                     // 圆盘整体在闭球内
        dg.branch = OC_DISK_IN_BALL;
        dg.occluded = true;
        if (Dout && use_diag) *Dout = dg;
        return true;
    }

    if (dmin > R) {
        // ---- 常规支：D ∩ S = ∅，D ⊆ K ⟺ min F ≥ 0 ∧ min ℓ ≥ 0 ∧ min G ≥ 0 ----
        dg.branch = OC_DISJOINT;
        // 前向/深度量闭式先算（单次平方根），任一失败立即拒绝（合取语义，严格等价）
        const double ellmin = v0.dot(w) - r * sigma;   // 线性支撑函数闭式
        const double ap = std::hypot(aMid.x - Pc.x, aMid.y - Pc.y);
        const double dza = aMid.z - Pc.z;
        const double Gmin = dza * dza + std::pow(std::max(0.0, ap - r), 2.0) - 0.25 * c2;
        dg.ellmin = ellmin; dg.Gmin = Gmin;
        // 盘心处 F 值：min_D F ≤ F(Pc)，故 F(Pc) < -tol 时必 false（严格等价，省掉求根）
        const double Fctr = v0.dot(w) * v0.dot(w) - k2 * v0.norm2();
        if (!passGeqZero(ellmin, sclL) || !passGeqZero(Gmin, sclG) ||
            Fctr < -g_tol_rel * sclF) {
            dg.Fmin = Fctr;
            dg.Fmin_center_only = true;
            dg.Farg = 0.0;
            dg.n_roots = 0;
            dg.occluded = false;
            if (Dout && use_diag) *Dout = dg;
            return false;
        }
        Trig fF;
        makeFtrig(Pc.x, Pc.y, Pc.z, r, fF);
        // F 在圆盘上的最小值 = 边界圆周上的最小值（盘平面内二次型非半正定，见 REPORT §2）
        double Farg = 0.0;
        int nr = 0;
        const double Fmin = minTrigInterval(fF, 0.0, TWO_PI, &Farg, &nr, n_grid);
        dg.Fmin = Fmin; dg.Farg = Farg; dg.n_roots = nr;
        const bool ok = passGeqZero(Fmin, sclF);
        dg.occluded = ok;
        if (Dout && use_diag) *Dout = dg;
        return ok;
    }

    // ---- 透镜/相切支：D ∩ S ≠ ∅ 且 D ⊄ S ----
    // D ⊆ K ⟺ 两端弧（∂D 球外部分、球截面圆周落在 D 内部分）上 F,ℓ,G 均 ≥ 0。
    dg.branch = OC_PARTIAL;
    const double rhoS2 = R * R - dz * dz;
    const double rhoS = rhoS2 > 0.0 ? std::sqrt(rhoS2) : 0.0;
    dg.rhoS = rhoS;

    // arc1：∂D 上 B ≥ 0（球外/球面）—— B(θ) = lS² + r² - ρS² + 2 r lS cos(θ-φ1)
    double lo1 = 0.0, len1 = 0.0;
    const int st1 = cosGeqSet(lS * lS + r * r - rhoS2, 2.0 * r * lS,
                              std::atan2(Pc.y - C.y, Pc.x - C.x), &lo1, &len1);
    // arc2：球截面圆周 (C_xy, ρS) 落在 D 内的部分，|X-Pc_xy|² ≤ r²
    double lo2 = 0.0, len2 = 0.0;
    int st2 = 0;
    if (rhoS > 0.0) {
        st2 = cosGeqSet(-(lS * lS + rhoS * rhoS - r * r), -(2.0 * rhoS * lS),
                        std::atan2(C.y - Pc.y, C.x - Pc.x), &lo2, &len2);
    } else {
        // 截面退化为单点 (C_xy, Pc.z)：若落在 D 内，作为零长度弧处理
        if (lS <= r) { st2 = 1; lo2 = 0.0; len2 = 0.0; }
    }

    bool ok = true;
    int n_arcs = 0;
    if (st1 >= 1) {
        ++n_arcs;
        Trig fF, fL, fG;
        makeFtrig(Pc.x, Pc.y, Pc.z, r, fF);
        makeLtrig(Pc.x, Pc.y, Pc.z, r, fL);
        makeGtrig(Pc.x, Pc.y, Pc.z, r, fG);
        int n1 = 0, n2 = 0, n3 = 0;
        dg.Fmin_arc1 = minTrigInterval(fF, lo1, len1, nullptr, &n1, n_grid);
        dg.ellmin_arc1 = minTrigInterval(fL, lo1, len1, nullptr, &n2, n_grid);
        dg.Gmin_arc1 = minTrigInterval(fG, lo1, len1, nullptr, &n3, n_grid);
        dg.n_roots += n1 + n2 + n3;
        dg.arc1_lo = lo1; dg.arc1_len = len1;
        ok = ok && passGeqZero(dg.Fmin_arc1, sclF) && passGeqZero(dg.ellmin_arc1, sclL) &&
             passGeqZero(dg.Gmin_arc1, sclG);
    }
    if (st2 >= 1) {
        ++n_arcs;
        Trig fF, fL, fG;
        if (rhoS > 0.0) {
            makeFtrig(C.x, C.y, Pc.z, rhoS, fF);
            makeLtrig(C.x, C.y, Pc.z, rhoS, fL);
            makeGtrig(C.x, C.y, Pc.z, rhoS, fG);
        } else {
            // 单点：常数三角多项式（k1=k2=k3=k4=0）
            makeFtrig(C.x, C.y, Pc.z, 0.0, fF);
            makeLtrig(C.x, C.y, Pc.z, 0.0, fL);
            makeGtrig(C.x, C.y, Pc.z, 0.0, fG);
        }
        int n1 = 0, n2 = 0, n3 = 0;
        dg.Fmin_arc2 = minTrigInterval(fF, lo2, len2, nullptr, &n1, n_grid);
        dg.ellmin_arc2 = minTrigInterval(fL, lo2, len2, nullptr, &n2, n_grid);
        dg.Gmin_arc2 = minTrigInterval(fG, lo2, len2, nullptr, &n3, n_grid);
        dg.n_roots += n1 + n2 + n3;
        dg.arc2_lo = lo2; dg.arc2_len = len2;
        ok = ok && passGeqZero(dg.Fmin_arc2, sclF) && passGeqZero(dg.ellmin_arc2, sclL) &&
             passGeqZero(dg.Gmin_arc2, sclG);
    }
    dg.n_arcs = n_arcs;
    dg.occluded = ok;
    if (Dout && use_diag) *Dout = dg;
    return ok;
}

void setTolerance(double rel) { g_tol_rel = rel; }
double getTolerance() { return g_tol_rel; }

}  // namespace occlx

// ---------------------------------------------------------------------------
// 生产入口
// ---------------------------------------------------------------------------
bool diskInCone(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r) {
    return occlx::solveImpl(M, C, R, Pc, r, nullptr, 0, false);
}

bool diskInConeDiag(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r,
                    occlx::Diag& diag) {
    return occlx::solveImpl(M, C, R, Pc, r, &diag, 0, true);
}

bool diskInConeVerify(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r,
                      occlx::Diag* diag) {
    occlx::Diag d;
    bool occ = occlx::solveImpl(M, C, R, Pc, r, &d, 48, true);
    if (diag) *diag = d;
    return occ;
}

// ---------------------------------------------------------------------------
// 原语（与旧 occlusion.cpp 逐行一致）
// ---------------------------------------------------------------------------
bool segmentHitsSphere(const Vec3& M, const Vec3& X, const Vec3& C, double R) {
    Vec3 v = X - M;
    Vec3 w = C - M;
    double a = v.dot(v);
    double b = -2.0 * v.dot(w);
    double cc = w.dot(w) - R * R;

    if (cc <= 0.0) return true;              // 视点（线段起点）在球内/球上

    double disc = b * b - 4.0 * a * cc;
    if (disc < 0.0) return false;
    double sq = std::sqrt(disc);
    double s1 = (-b - sq) / (2.0 * a);
    double s2 = (-b + sq) / (2.0 * a);
    return (s2 >= 0.0) && (s1 <= 1.0);
}

bool diskSampled(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r, int n_rays) {
    const double twoPi = 2.0 * std::acos(-1.0);
    for (int i = 0; i < n_rays; ++i) {
        double th = twoPi * static_cast<double>(i) / static_cast<double>(n_rays);
        Vec3 X(Pc.x + r * std::cos(th), Pc.y + r * std::sin(th), Pc.z);
        if (!segmentHitsSphere(M, X, C, R)) return false;
    }
    return true;
}

OcclusionInterval occlusionInterval(const std::function<bool(double)>& fn,
                                    double t0, double t1, double dt, double eps) {
    OcclusionInterval out;
    const int n = static_cast<int>(std::floor((t1 - t0) / dt + 0.5)) + 1;

    std::vector<std::pair<double, double>> segs;
    bool in = false;
    double segStart = 0.0;
    for (int k = 0; k < n; ++k) {
        double t = t0 + static_cast<double>(k) * dt;
        bool b = fn(t);
        if (b) {
            ++out.n_true;
            if (!in) { in = true; segStart = t; }
        } else if (in) {
            segs.emplace_back(segStart, t - dt);
            in = false;
        }
    }
    if (in) segs.emplace_back(segStart, t0 + static_cast<double>(n - 1) * dt);
    out.n_segments = static_cast<int>(segs.size());
    if (segs.empty()) return out;

    const double g0 = segs[0].first;
    const double g1 = segs[0].second;

    double lo = g0 - dt, hi = g0;
    while (fn(lo) && lo > t0) lo -= dt;
    for (int it = 0; it < 200 && (hi - lo) > eps; ++it) {
        double mid = 0.5 * (lo + hi);
        if (fn(mid)) hi = mid; else lo = mid;
    }
    out.start = hi;

    double lo2 = g1, hi2 = g1 + dt;
    while (fn(hi2) && hi2 < t1) hi2 += dt;
    for (int it = 0; it < 200 && (hi2 - lo2) > eps; ++it) {
        double mid = 0.5 * (lo2 + hi2);
        if (fn(mid)) lo2 = mid; else hi2 = mid;
    }
    out.end = lo2;
    out.duration = out.end - out.start;
    return out;
}
