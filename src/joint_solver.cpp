// ===========================================================================
// joint_solver.cpp — 通用最小覆盖阶求解器（HIGHORDER-SCALE-2026-11-04）
//
// 继承 order_study_2026-11-04/solver/joint_solver.cpp 的物理与网格代码，
// 把 R1/R2/R3/RGE4 特判替换为通用 r=k 内核（design/GENERIC_ORDER_DESIGN.md §1–§3）：
//   r=1  单球解析（occlusion_exact::diskInCone 双盘，权威）
//   r=k  k=2..15 逐层 bitset 预筛 + MRV/分支定界枚举 + 通用 coverSubset guard
//        只有所有更低阶子集都失败才返回 Rk（互斥最低阶）
//   另外 R_INCONS(16) 数值矛盾 / R_UNRESOLVED(17) 预算或精度未决
//
// 语义（与 model_occlusion.md / verify_final.py 一致）：
//   V_m(t) = M0_m + u_m * v_m * t,  u_m = (aim - M0_m)/|aim - M0_m|
//   C_i(t) = C_det_i - (0,0,w_sink*(t - t_det_i)),  t_det = t_d + t_f
//   valid_i(t): t_det <= t <= t_det + T_eff 且 t <= t_hit_m
//   m_i(P,t) = R^2 - dist^2(C_i(t), segment[V_m(t), P])   （有限线段，clip[0,1]）
//
// 输出：generic schema（T1..T15 / T_incons / T_unresolved / T_full_determinate /
// T_full / 区间 / status / 诊断计数），T_ge4 仅作 legacy 派生。
// ===========================================================================
#include <omp.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include "occlusion_exact.h"

namespace {

constexpr double PI = 3.141592653589793238462643383279502884;
constexpr int MAXB = 64;

// ---------------------------------------------------------------------------
// 基本结构
// ---------------------------------------------------------------------------
struct Missile {
    std::string name;
    Vec3 start;
    Vec3 dir;
    double t_hit = 0.0;
};

struct UAV {
    std::string id;
    Vec3 start;
    double theta_deg = 0.0, v = 0.0;
};

struct Bomb {
    int uav = 0;
    int idx = 0;
    double td = 0.0, tf = 0.0;
    double tdet = 0.0;
    Vec3 Cdet;
    double tend = 0.0;
};

// patch: 0 = 侧面 (u=phi, v=z); 1 = 下盘 (u=rho, v=phi); 2 = 上盘 (u=rho, v=phi)
struct Cell {
    int p[5] = {-1, -1, -1, -1, -1};
    int np = 0;
    double h = 0.0;   // 单元覆盖半径（probe 到单元内任一点的最大距离）
    int patch = 0;
    double u0 = 0, u1 = 0, v0 = 0, v1 = 0;
};

struct Mesh {
    int npts = 0;
    std::vector<double> px, py, pz;
    std::vector<Cell> cells;
    int add(double x, double y, double z) {
        px.push_back(x);
        py.push_back(y);
        pz.push_back(z);
        return npts++;
    }
};

struct MeshSpec {
    int n_phi_side, n_z, n_r, n_phi_disk;
};

struct Geom {
    Vec3 O{0, 200, 0};
    double rT = 7.0, hT = 10.0;
};

inline Vec3 sidePoint(const Geom& g, double phi, double z) {
    return Vec3(g.O.x + g.rT * std::cos(phi), g.O.y + g.rT * std::sin(phi), g.O.z + z);
}
inline Vec3 diskPoint(const Geom& g, double rho, double phi, double z) {
    return Vec3(g.O.x + rho * std::cos(phi), g.O.y + rho * std::sin(phi), g.O.z + z);
}
inline Vec3 patchPoint(const Geom& g, int patch, double u, double v) {
    if (patch == 0) return sidePoint(g, u, v);
    return diskPoint(g, u, v, patch == 1 ? 0.0 : g.hT);
}

// ---------------------------------------------------------------------------
// 网格构造：侧面 (phi,z) 网格 + 上下盘极坐标环；probe = 顶点 + 单元中心
// ---------------------------------------------------------------------------
Mesh buildMesh(const Geom& g, const MeshSpec& sp) {
    Mesh m;
    const int np = sp.n_phi_side, nz = sp.n_z, nr = sp.n_r, npd = sp.n_phi_disk;
    std::vector<int> vidx((size_t)(nz + 1) * np);
    for (int j = 0; j <= nz; ++j) {
        double z = g.hT * j / nz;
        for (int i = 0; i < np; ++i) {
            Vec3 P = sidePoint(g, 2.0 * PI * i / np, z);
            vidx[(size_t)j * np + i] = m.add(P.x, P.y, P.z);
        }
    }
    const double dz = g.hT / nz, darc = 2.0 * PI * g.rT / np;
    const double h_side = 0.25 * std::sqrt(darc * darc + dz * dz);
    for (int j = 0; j < nz; ++j) {
        for (int i = 0; i < np; ++i) {
            int i2 = (i + 1) % np;
            Cell c;
            c.p[0] = vidx[(size_t)j * np + i];
            c.p[1] = vidx[(size_t)j * np + i2];
            c.p[2] = vidx[(size_t)(j + 1) * np + i2];
            c.p[3] = vidx[(size_t)(j + 1) * np + i];
            double phi_m = 2.0 * PI * (i + 0.5) / np, z_m = g.hT * (j + 0.5) / nz;
            Vec3 P = sidePoint(g, phi_m, z_m);
            c.p[4] = m.add(P.x, P.y, P.z);
            c.np = 5;
            c.h = h_side;
            c.patch = 0;
            c.u0 = 2.0 * PI * i / np;
            c.u1 = 2.0 * PI * (i + 1) / np;
            c.v0 = g.hT * j / nz;
            c.v1 = g.hT * (j + 1) / nz;
            m.cells.push_back(c);
        }
    }
    for (int side = 0; side < 2; ++side) {
        const double z0 = (side == 0) ? 0.0 : g.hT;
        const int patch = side == 0 ? 1 : 2;
        int center = m.add(g.O.x, g.O.y, g.O.z + z0);
        std::vector<std::vector<int>> ring(nr + 1);
        ring[0].assign(1, center);
        for (int k = 1; k <= nr; ++k) {
            double rho = g.rT * k / nr;
            ring[k].resize(npd);
            for (int i = 0; i < npd; ++i) {
                Vec3 P = diskPoint(g, rho, 2.0 * PI * i / npd, z0);
                ring[k][i] = m.add(P.x, P.y, P.z);
            }
        }
        const double dr = g.rT / nr;
        for (int i = 0; i < npd; ++i) {
            int i2 = (i + 1) % npd;
            Cell c;
            c.p[0] = center;
            c.p[1] = ring[1][i];
            c.p[2] = ring[1][i2];
            Vec3 P = diskPoint(g, (2.0 / 3.0) * dr, 2.0 * PI * (i + 0.5) / npd, z0);
            c.p[3] = m.add(P.x, P.y, P.z);
            c.np = 4;
            double arc = 2.0 * PI * dr / npd;
            c.h = 0.25 * std::sqrt(dr * dr + arc * arc);
            c.patch = patch;
            c.u0 = 0.0;
            c.u1 = dr;
            c.v0 = 2.0 * PI * i / npd;
            c.v1 = 2.0 * PI * (i + 1) / npd;
            m.cells.push_back(c);
        }
        for (int k = 1; k < nr; ++k) {
            double rho_in = g.rT * k / nr;
            for (int i = 0; i < npd; ++i) {
                int i2 = (i + 1) % npd;
                Cell c;
                c.p[0] = ring[k][i];
                c.p[1] = ring[k][i2];
                c.p[2] = ring[k + 1][i2];
                c.p[3] = ring[k + 1][i];
                Vec3 P = diskPoint(g, rho_in + 0.5 * dr, 2.0 * PI * (i + 0.5) / npd, z0);
                c.p[4] = m.add(P.x, P.y, P.z);
                c.np = 5;
                double arc = 2.0 * PI * (rho_in + dr) / npd;
                c.h = 0.25 * std::sqrt(dr * dr + arc * arc);
                c.patch = patch;
                c.u0 = rho_in;
                c.u1 = rho_in + dr;
                c.v0 = 2.0 * PI * i / npd;
                c.v1 = 2.0 * PI * (i + 1) / npd;
                m.cells.push_back(c);
            }
        }
    }
    return m;
}

// 单元加密 probe：参数域 2x2 的边中点 + 子中心（三角形单元为 3 边中点 + 3 子中心）
void cellRefine(const Geom& g, const Cell& c, std::vector<Vec3>& out) {
    const double du = c.u1 - c.u0, dv = c.v1 - c.v0;
    const double um = c.u0 + 0.5 * du, vm = c.v0 + 0.5 * dv;
    out.clear();
    if (c.np == 4) {  // 三角形（中心 + 两条 ring1 顶点）
        out.push_back(patchPoint(g, c.patch, c.u0 + 0.5 * du, c.v0 + 0.5 * dv));
        out.push_back(patchPoint(g, c.patch, c.u0 + 0.5 * du, c.v0));
        out.push_back(patchPoint(g, c.patch, c.u0 + 0.5 * du, c.v1));
        out.push_back(patchPoint(g, c.patch, c.u0 + du / 6.0, c.v0 + dv / 3.0));
        out.push_back(patchPoint(g, c.patch, c.u0 + du / 6.0, c.v1 - dv / 3.0));
        out.push_back(patchPoint(g, c.patch, c.u0 + 2.0 * du / 3.0, vm));
        return;
    }
    out.push_back(patchPoint(g, c.patch, um, c.v0));
    out.push_back(patchPoint(g, c.patch, c.u1, vm));
    out.push_back(patchPoint(g, c.patch, um, c.v1));
    out.push_back(patchPoint(g, c.patch, c.u0, vm));
    out.push_back(patchPoint(g, c.patch, c.u0 + 0.25 * du, c.v0 + 0.25 * dv));
    out.push_back(patchPoint(g, c.patch, c.u0 + 0.75 * du, c.v0 + 0.25 * dv));
    out.push_back(patchPoint(g, c.patch, c.u0 + 0.75 * du, c.v0 + 0.75 * dv));
    out.push_back(patchPoint(g, c.patch, c.u0 + 0.25 * du, c.v0 + 0.75 * dv));
}

// ---------------------------------------------------------------------------
// 点 margin（有限线段，clip[0,1]）
// ---------------------------------------------------------------------------
inline double pointMargin(const Vec3& V, const Vec3& C, double R2, double px, double py,
                          double pz) {
    const double ax = px - V.x, ay = py - V.y, az = pz - V.z;
    const double bx = C.x - V.x, by = C.y - V.y, bz = C.z - V.z;
    const double l2 = ax * ax + ay * ay + az * az;
    double d2;
    if (l2 <= 1e-18) {
        d2 = bx * bx + by * by + bz * bz;
    } else {
        double s = (bx * ax + by * ay + bz * az) / l2;
        s = s < 0.0 ? 0.0 : (s > 1.0 ? 1.0 : s);
        const double dx = bx - s * ax, dy = by - s * ay, dz = bz - s * az;
        d2 = dx * dx + dy * dy + dz * dz;
    }
    return R2 - d2;
}
inline double pointMargin(const Vec3& V, const Vec3& C, double R2, const Vec3& P) {
    return pointMargin(V, C, R2, P.x, P.y, P.z);
}

// 包围球粗筛：该球不可能覆盖任何目标表面点（只用于拒绝，不作接受条件）
inline bool sphereReject(const Vec3& V, const Vec3& C, double R, const Vec3& O, double rT,
                         double hT, double tau) {
    const Vec3 OB(O.x, O.y, O.z + 0.5 * hT);
    const double rhoB = std::sqrt(rT * rT + 0.25 * hT * hT);
    const double ax = OB.x - V.x, ay = OB.y - V.y, az = OB.z - V.z;
    const double bx = C.x - V.x, by = C.y - V.y, bz = C.z - V.z;
    const double l2 = ax * ax + ay * ay + az * az;
    double d2;
    if (l2 <= 1e-18) {
        d2 = bx * bx + by * by + bz * bz;
    } else {
        double s = (bx * ax + by * ay + bz * az) / l2;
        s = s < 0.0 ? 0.0 : (s > 1.0 ? 1.0 : s);
        const double dx = bx - s * ax, dy = by - s * ay, dz = bz - s * az;
        d2 = dx * dx + dy * dy + dz * dz;
    }
    return (std::sqrt(d2) - rhoB) > R + tau;
}

// ---------------------------------------------------------------------------
// 选项 / 求解器
// ---------------------------------------------------------------------------
struct Options {
    std::string planPath, outJson, outCsv, mode = "VERIFY", meshName = "", tag = "", planId;
    std::string winsCsv;
    double dt = 0.02, epsT = 1e-4;
    int threads = 24;
    int phases = 2;
    bool t1Only = false, refinePairs = true, useBBox = true;
    int maxRefineIter = 2;
    double tauTime = 2.0;
    int maxCellsRefine = 20000;  // 单次 classify 的局部加密 cell 上限（超出 -> R_UNRESOLVED）
    int maxInsertProbes = 60000;
    bool proxyScan = false;
    double proxyDt = 0.05, proxyEps = 0.0;
    std::vector<double> atTimes;  // --at：逐时刻真实分类诊断
    // ---- 通用阶次内核（design §2）----
    int maxOrder = 15;              // 最高枚举阶；超出返回 R_UNRESOLVED(17)
    int maxSubsetTests = 0;         // 每次 classifyAt 的 coverSubset 测试预算（0=按模式自动）
    double tauCov = 0.0;            // 附加覆盖容差（要求 m >= tauCov）
    double tauExcl = 0.0;           // 低阶排除诊断阈值（只写诊断，不改标签）
    bool selfCheck = false;         // 索引回归自检（--self-check）
    int witnessPerOrder = 1;        // 每个 (m,k) 保存的 witness 数
    // 合成环 kernel 自检（只测分类内核几何，不代表物理可行方案）
    int synthK = 0;
    double synthA = 0.0, synthPhaseDeg = 0.0, synthT = 10.0;
    int synthExtra = 0;             // 额外冗余球（重复某个环中心）
    int synthLayers = 2;            // 深度层数（多层环，避免单平面环覆盖不到前后侧）
    double synthDepth = 8.0;        // 层间总深度跨度（沿视轴）
    double synthShell = 0.0;        // >0：改用贴表面外法向偏移 d 的壳层构造
};

struct Scratch {
    int np = 0, W = 0, cap = 0;
    std::vector<double> m, gm;
    std::vector<int> gmi;
    std::vector<uint64_t> bits, unc, ball, mask;
    std::vector<uint64_t> ubuf;  // 子集搜索：每层并集 bitset（(16)*W）
    std::vector<uint64_t> seen;  // 子集搜索：2^na 去重表（≤512 words）
    long long n_point_evals = 0, n_single = 0;
    long long n_subset_tests = 0, n_subset_cand = 0, n_subset_pruned = 0;
    long long n_subset_tests_by_order[16] = {};
    long long n_subset_cand_by_order[16] = {};
    long long n_budget_hits = 0, n_unresolved = 0, n_incons = 0;
    long long n_guard_cells_refined = 0, n_cells_refined = 0, n_low_margin = 0, n_classify = 0;
    void init(int np_, int cap_) {
        np = np_;
        cap = cap_;
        W = (np + 63) / 64;
        m.assign((size_t)cap * np, 0.0);
        gm.assign(np, 0.0);
        gmi.assign(np, 0);
        bits.assign((size_t)cap * W, 0);
        unc.assign((size_t)cap * W, 0);
        ball.assign(W, 0);
        mask.assign(W, ~0ull);
        ubuf.assign((size_t)17 * W, 0);
        seen.assign(512, 0);
        int rem = np & 63;
        if (rem) mask[W - 1] = (1ull << rem) - 1;
    }
};

// 标签：0 INCOMPLETE，1..15 R1..R15，16 R_INCONS，17 R_UNRESOLVED
constexpr int L_INCONS = 16;
constexpr int L_UNRESOLVED = 17;
constexpr int MAXORDER = 15;

struct Cls {
    int label = 0;
    double q = -1e300;    // q_full：全体有效球并集的采样最坏余量
    double qw = -1e300;   // witness 子集（或 R1）的采样最坏余量
    int n_active = 0;
    int wsize = 0;
    int w[MAXORDER] = {};  // witness 子集（原始 bomb index，升序）
    const char* reason = "";
};

// --at / witness 详细诊断
struct GenDetail {
    int label = 0;
    int n_active = 0;
    std::vector<int> active;
    double q_full = -1e300, q_witness = -1e300;
    double Q[MAXORDER + 1];
    int Qn[MAXORDER + 1];
    int cand[MAXORDER + 1];
    int tested[MAXORDER + 1];
    int pruned = 0;
    int nlow = 0, nrefined = 0;
    int guard_status = 0;  // 0 未运行 / 1 pass / 2 gap / 3 refine cap
    int wsize = 0;
    int witness[MAXORDER] = {};
    int necessary[MAXORDER] = {};
    int crit_probe[MAXORDER] = {};
    double low_q_max = -1e300;   // max_{j<k} Q_j（已测试候选代理）
    bool low_mesh_cover = false; // 存在 j<k 的 bitset 覆盖候选（其 guard 失败）
    const char* reason = "";
    void reset() {
        label = 0;
        n_active = 0;
        active.clear();
        q_full = q_witness = -1e300;
        for (int j = 0; j <= MAXORDER; ++j) {
            Q[j] = -1e300;
            Qn[j] = cand[j] = tested[j] = 0;
        }
        pruned = nlow = nrefined = guard_status = wsize = 0;
        for (int j = 0; j < MAXORDER; ++j) witness[j] = necessary[j] = crit_probe[j] = 0;
        low_q_max = -1e300;
        low_mesh_cover = false;
        reason = "";
    }
};

struct Solver {
    double G = 9.8, R = 10.0, V_SINK = 3.0, T_EFF = 20.0, VM = 300.0;
    Vec3 aim{0, 0, 0};
    Geom geom;
    std::vector<Missile> missiles;
    std::vector<UAV> uavs;
    std::vector<Bomb> bombs;
    Mesh mesh;
    Options opt;

    inline Vec3 missilePos(int mi, double t) const {
        const Missile& M = missiles[mi];
        return Vec3(M.start.x + M.dir.x * VM * t, M.start.y + M.dir.y * VM * t,
                    M.start.z + M.dir.z * VM * t);
    }
    inline bool cloudPos(const Bomb& b, double t, Vec3& C) const {
        if (t < b.tdet || t > b.tend) return false;
        C = Vec3(b.Cdet.x, b.Cdet.y, b.Cdet.z - V_SINK * (t - b.tdet));
        return true;
    }
    inline bool singleFull(const Vec3& V, const Vec3& C) const {
        const Vec3 Pc0(geom.O.x, geom.O.y, geom.O.z);
        const Vec3 Pc1(geom.O.x, geom.O.y, geom.O.z + geom.hT);
        return diskInCone(V, C, R, Pc0, geom.rT) && diskInCone(V, C, R, Pc1, geom.rT);
    }
};

bool gVerbose = false;  // --at 诊断时打印子集判定细节

inline double epsM(double R, double c2) { return std::max(1e-10, 1e-12 * (R * R + c2)); }

// ---------------------------------------------------------------------------
// 覆盖判定辅助：单元 guard（Lipschitz 数值接受准则）
//   g(P) = max_i m_i(P)。|grad m_i| <= 2*(d_i + h) <= 2*(R + 3h)（只统计可能贡献的球）
//   cell covered  <=> min_probe g >= 2*(R+3h)*h + tau
// ---------------------------------------------------------------------------
inline double guardNeed(double R, double h, double tau) {
    return 2.0 * (R + 3.0 * h) * h + tau;
}

// ---------------------------------------------------------------------------
// 通用子集覆盖判定 coverSubset(S)：cell guard + 低余量局部加密
//   输入 idx[q] 为 sc.m / Cs 中的**有效球序号**（局部行号，不是 bomb index）
//   所有访问必须走 Cs[idx[q]] 与 sc.m[idx[q]*np]，保留真实索引映射
//   qout 返回该子集的采样最坏余量 min_p max_{q} m[idx[q]][p]（Q_j 代理）
// ---------------------------------------------------------------------------
bool coverSubset(const Solver& S, const Vec3& V, const Vec3* Cs, const int* idx, int n,
                 double R2, double thr, Scratch& sc, double* qout = nullptr) {
    const Mesh& me = S.mesh;
    const int np = me.npts;
    const double* row[MAXORDER];
    for (int q = 0; q < n; ++q) row[q] = &sc.m[(size_t)idx[q] * np];
    auto gmax = [&](int p) {
        double v = row[0][p];
        for (int q = 1; q < n; ++q)
            if (row[q][p] > v) v = row[q][p];
        return v;
    };
    // 快速路径：所有 probe 的 max margin 均 >= 保守全局阈值（h<=0.5）-> 直接通过
    const double needGlobal = guardNeed(S.R, 0.5, thr);
    double gmin = 1e300;
    int argmin = -1;
    for (int p = 0; p < np; ++p) {
        const double v = gmax(p);
        if (v < gmin) {
            gmin = v;
            argmin = p;
        }
    }
    if (qout) *qout = gmin;
    if (gmin >= needGlobal) return true;
    std::vector<Vec3> buf;
    double gcell = 1e300;
    for (int ci = 0; ci < (int)me.cells.size(); ++ci) {
        const Cell& c = me.cells[ci];
        double cmin = 1e300;
        for (int k = 0; k < c.np; ++k) {
            const double v = gmax(c.p[k]);
            if (v < cmin) cmin = v;
        }
        if (cmin < thr) {
            if (gVerbose)
                fprintf(stderr, "[verbose]   fail cell %d cmin=%.6f (<thr %.6f)\n", ci, cmin,
                        thr);
            if (qout) *qout = cmin < gmin ? cmin : gmin;
            return false;
        }
        if (cmin < guardNeed(S.R, c.h, thr) && S.opt.refinePairs) {
            cellRefine(S.geom, c, buf);
            for (const Vec3& P : buf) {
                double v = -1e300;
                for (int q = 0; q < n; ++q) {
                    const double mm = pointMargin(V, Cs[idx[q]], R2, P);
                    if (mm > v) v = mm;
                }
                sc.n_point_evals += n;
                if (v < thr) {
                    if (gVerbose)
                        fprintf(stderr, "[verbose]   fail at P=(%.6f,%.6f,%.6f) "
                                        "maxmargin=%.6f (thr=%.6f)\n", P.x, P.y, P.z, v, thr);
                    if (qout) *qout = v < gmin ? v : gmin;
                    return false;
                }
            }
            ++sc.n_cells_refined;
            if (cmin < gcell) gcell = cmin;
        }
    }
    (void)argmin;
    if (qout) *qout = gcell < gmin ? gcell : gmin;
    return true;
}

// ---------------------------------------------------------------------------
// 全体有效球并集的 guard（design §2.2 步骤 4）
//   通过 = 每个 cell 的 probe 最小值 >= thr 且低余量 cell 的加密点也 >= thr
//   capped = 需要加密的 cell 数超过 --max-cells，无法安全判定 -> R_UNRESOLVED
// ---------------------------------------------------------------------------
struct GuardRes {
    bool pass = false;
    bool capped = false;
    double qmin = 1e300;
    int nlow = 0;
    int nrefined = 0;
};

GuardRes guardUnion(Solver& S, const Vec3& V, int na, const Vec3* Cs, double thr, Scratch& sc) {
    GuardRes g;
    const Mesh& me = S.mesh;
    const double R2 = S.R * S.R;
    std::vector<Vec3> buf;
    for (int ci = 0; ci < (int)me.cells.size(); ++ci) {
        const Cell& c = me.cells[ci];
        double cmin = 1e300;
        for (int k = 0; k < c.np; ++k) {
            const double v = sc.gm[c.p[k]];
            if (v < cmin) cmin = v;
        }
        if (cmin < thr) {
            g.qmin = std::min(g.qmin, cmin);
            g.pass = false;
            return g;
        }
        if (cmin < guardNeed(S.R, c.h, thr) && S.opt.refinePairs) {
            ++g.nlow;
            if (g.nrefined >= S.opt.maxCellsRefine) {
                g.capped = true;
                return g;
            }
            cellRefine(S.geom, c, buf);
            ++g.nrefined;
            for (const Vec3& P : buf) {
                double v = -1e300;
                for (int k = 0; k < na; ++k) {
                    const double mm = pointMargin(V, Cs[k], R2, P);
                    if (mm > v) v = mm;
                }
                sc.n_point_evals += na;
                if (v < thr) {
                    g.qmin = std::min(g.qmin, v);
                    g.pass = false;
                    return g;
                }
            }
        }
    }
    g.qmin = std::min(g.qmin, 1e300);
    g.pass = true;
    return g;
}

// 有效球（有效期 + mask/bbox 粗筛）；返回 na，V 为导弹位置
int activeBalls(const Solver& S, int mi, double t, Vec3& Vout, int* act, Vec3* Cs,
                double* eps) {
    const Missile& M = S.missiles[mi];
    const Vec3 V = S.missilePos(mi, t);
    Vout = V;
    if (t > M.t_hit) return 0;
    int na = 0;
    for (int i = 0; i < (int)S.bombs.size(); ++i) {
        const Bomb& b = S.bombs[i];
        Vec3 C;
        if (!S.cloudPos(b, t, C)) continue;
        if (S.opt.useBBox &&
            sphereReject(V, C, S.R, S.geom.O, S.geom.rT, S.geom.hT, 1e-9))
            continue;
        act[na] = i;
        Cs[na] = C;
        eps[na] = epsM(S.R, (C - V).norm2());
        ++na;
    }
    return na;
}

// 每球 margin 矩阵 + bitset + 全体并集 + 逐点最大 margin
void makeMargins(const Solver& S, const Vec3& V, int na, const Vec3* Cs, const double* eps,
                 Scratch& sc) {
    const Mesh& me = S.mesh;
    const int np = me.npts, W = sc.W;
    const double R2 = S.R * S.R;
    for (int p = 0; p < np; ++p) {
        sc.gm[p] = -1e300;
        sc.gmi[p] = 0;
    }
    for (int k = 0; k < na; ++k) {
        const Vec3 C = Cs[k];
        const double em = eps[k], taum = 10.0 * em;
        double* mk = &sc.m[(size_t)k * np];
        uint64_t* bk = &sc.bits[(size_t)k * W];
        uint64_t* uk = &sc.unc[(size_t)k * W];
        std::memset(bk, 0, sizeof(uint64_t) * W);
        std::memset(uk, 0, sizeof(uint64_t) * W);
        const double* px = me.px.data();
        const double* py = me.py.data();
        const double* pz = me.pz.data();
        for (int p = 0; p < np; ++p) {
            const double mm = pointMargin(V, C, R2, px[p], py[p], pz[p]);
            mk[p] = mm;
            const int w = p >> 6;
            const uint64_t bit = 1ull << (p & 63);
            if (mm >= -em) bk[w] |= bit;
            if (mm >= -taum && mm <= taum) uk[w] |= bit;
            if (mm > sc.gm[p]) {
                sc.gm[p] = mm;
                sc.gmi[p] = k;
            }
        }
    }
    sc.n_point_evals += (long long)na * np;
    for (int w = 0; w < W; ++w) sc.ball[w] = 0;
    for (int k = 0; k < na; ++k)
        for (int w = 0; w < W; ++w) sc.ball[w] |= sc.bits[(size_t)k * W + w];
}

// ---------------------------------------------------------------------------
// 通用最小覆盖阶内核（design §1–§2）
//   r=1 单球解析；r=k (2..15) 逐层 bitset 预筛 + MRV/分支定界 + coverSubset guard；
//   只有所有更低阶都失败才返回 Rk。label 16=R_INCONS，17=R_UNRESOLVED。
// ---------------------------------------------------------------------------

// 子集搜索上下文（一次 classifyAt 内复用，避免逐子集重复分配）
struct SubsetCtx {
    Solver* S = nullptr;
    Scratch* sc = nullptr;
    Vec3 V;
    int na = 0;
    const Vec3* Cs = nullptr;
    double R2 = 0.0, thr = 0.0;
    int W = 0;
    int np = 0;
    bool no_guard = false;  // true：代理模式，只算 Q_j，不做 guard、不判定通过
    int budget = 0;      // 每次 classifyAt 的 guard 测试预算
    int used = 0;
    bool budget_hit = false;
    bool pass = false;
    int w[MAXORDER] = {};  // witness 局部有效序号
    int wsize = 0;
    double qw = -1e300;
    int cand[MAXORDER + 1] = {};
    int tested[MAXORDER + 1] = {};
    int pruned = 0;
    double Q[MAXORDER + 1];
    int Qn[MAXORDER + 1];
    int wAll[MAXORDER + 1][MAXORDER];  // 代理模式：各层最优子集（局部序号）
    int wsizeAll[MAXORDER + 1] = {};
    void resetQ() {
        for (int j = 0; j <= MAXORDER; ++j) {
            Q[j] = -1e300;
            Qn[j] = 0;
            wsizeAll[j] = 0;
        }
    }
};

// 层 j 的子集 DFS。
//   prefix: 已选局部球掩码；U: prefix 的 bitset 并集；avail: 未选球掩码。
//   必要性预筛：缺口 D=mask\U 必须仍能被 avail 覆盖（否则该节点所有超集都不可覆盖）。
//   必要贡献点（MRV）：取剩余覆盖球最少的缺口 probe，只在该 probe 的候选球上分支。
//   去重：prefix 唯一决定 (avail,U)，用 2^na bit 表标记，保证每个子集只测试一次。
bool subsetDfs(SubsetCtx& C, int j, int s, uint32_t prefix, const uint64_t* U,
               uint32_t avail) {
    if (C.budget_hit) return false;
    Scratch& sc = *C.sc;
    const int W = C.W;
    uint64_t* seenw = &sc.seen[prefix >> 6];
    const uint64_t sb = 1ull << (prefix & 63);
    if (*seenw & sb) return false;
    *seenw |= sb;

    // 剩余球数不足 -> 剪枝
    if (__builtin_popcount(avail) < j - s) {
        ++C.pruned;
        return false;
    }

    // 缺口扫描（同时做“剩余球并集”分支上界）
    int nSamp = 0;
    int sampP[32];
    for (int w = 0; w < W; ++w) {
        const uint64_t d = sc.mask[w] & ~U[w];
        if (!d) continue;
        uint64_t ur = 0;
        for (uint32_t a = avail; a; a &= a - 1)
            ur |= sc.bits[(size_t)__builtin_ctz(a) * W + w];
        if (d & ~ur) {  // 该缺口任何超集都无法覆盖
            ++C.pruned;
            return false;
        }
        uint64_t dd = d;
        while (dd && nSamp < 32) {
            const int b = __builtin_ctzll(dd);
            dd &= dd - 1;
            sampP[nSamp++] = w * 64 + b;
        }
    }

    if (s == j) {
        if (nSamp > 0) return false;  // 仍有缺口 -> 不是候选
        ++C.cand[j];
        ++sc.n_subset_cand;
        ++sc.n_subset_cand_by_order[j];
        if (C.used >= C.budget) {
            C.budget_hit = true;
            ++sc.n_budget_hits;
            return false;
        }
        ++C.used;
        ++C.tested[j];
        ++sc.n_subset_tests;
        ++sc.n_subset_tests_by_order[j];
        int idx[MAXORDER];
        int n = 0;
        for (int i = 0; i < C.na; ++i)
            if ((prefix >> i) & 1u) idx[n++] = i;
        if (C.no_guard) {  // 代理模式：只更新 Q_j 代理，不做 guard、不判定通过
            double qm = 1e300;
            for (int p = 0; p < C.np; ++p) {
                double v = -1e300;
                for (int q = 0; q < n; ++q) {
                    const double mm = sc.m[(size_t)idx[q] * C.np + p];
                    if (mm > v) v = mm;
                }
                if (v < qm) qm = v;
            }
            if (qm > C.Q[j]) {
                C.Q[j] = qm;
                C.wsizeAll[j] = n;
                for (int q = 0; q < n; ++q) C.wAll[j][q] = idx[q];
            }
            ++C.Qn[j];
            return false;
        }
        double qm = -1e300;
        const bool ok = coverSubset(*C.S, C.V, C.Cs, idx, n, C.R2, C.thr, sc, &qm);
        if (qm > C.Q[j]) C.Q[j] = qm;
        ++C.Qn[j];
        if (!ok) return false;
        C.pass = true;
        C.wsize = n;
        C.qw = qm;
        for (int t = 0; t < n; ++t) C.w[t] = idx[t];
        return true;
    }

    if (nSamp == 0) {
        // prefix 已覆盖 bitset：枚举全部超集（低阶 guard 失败后才可能走到这里）
        for (int i = 0; i < C.na; ++i) {
            if (!((avail >> i) & 1u)) continue;
            uint64_t* U2 = &sc.ubuf[(size_t)(s + 1) * W];
            const uint64_t* row = &sc.bits[(size_t)i * W];
            for (int w = 0; w < W; ++w) U2[w] = U[w] | row[w];
            if (subsetDfs(C, j, s + 1, prefix | (1u << i), U2, avail & ~(1u << i)))
                return true;
            if (C.budget_hit) return false;
        }
        return false;
    }

    // MRV：覆盖球最少的缺口 probe + 互不重叠缺口 pivot 的基数下界
    int bestP = -1, bestCnt = 1 << 30;
    uint32_t usedm = 0;
    int lb = 0;
    for (int k = 0; k < nSamp; ++k) {
        const int p = sampP[k], w = p >> 6, b = p & 63;
        int cnt = 0;
        uint32_t cm = 0;
        for (uint32_t a = avail; a; a &= a - 1) {
            const int i = __builtin_ctz(a);
            if ((sc.bits[(size_t)i * W + w] >> b) & 1ull) {
                ++cnt;
                cm |= 1u << i;
            }
        }
        if (cnt == 0) {
            ++C.pruned;
            return false;
        }
        if (cnt < bestCnt) {
            bestCnt = cnt;
            bestP = p;
        }
        if (cm && (cm & usedm) == 0) {
            usedm |= cm;
            ++lb;
        }
    }
    if (bestP < 0) {
        ++C.pruned;
        return false;
    }
    if (s + lb > j) {  // 覆盖增益下界不足
        ++C.pruned;
        return false;
    }

    // 候选球（覆盖 pivot）按新增覆盖 bit 数降序分支
    const int pw = bestP >> 6, pb = bestP & 63;
    int order[MAXORDER], gain[MAXORDER], m = 0;
    for (int i = 0; i < C.na; ++i) {
        if (!((avail >> i) & 1u)) continue;
        const uint64_t* row = &sc.bits[(size_t)i * W];
        if (!((row[pw] >> pb) & 1ull)) continue;
        int g = 0;
        for (int w = 0; w < W; ++w) g += __builtin_popcountll(row[w] & ~U[w]);
        int a = m++;
        while (a > 0 && gain[a - 1] < g) {
            gain[a] = gain[a - 1];
            order[a] = order[a - 1];
            --a;
        }
        gain[a] = g;
        order[a] = i;
    }
    for (int a = 0; a < m; ++a) {
        const int i = order[a];
        uint64_t* U2 = &sc.ubuf[(size_t)(s + 1) * W];
        const uint64_t* row = &sc.bits[(size_t)i * W];
        for (int w = 0; w < W; ++w) U2[w] = U[w] | row[w];
        if (subsetDfs(C, j, s + 1, prefix | (1u << i), U2, avail & ~(1u << i))) return true;
        if (C.budget_hit) return false;
    }
    return false;
}

bool searchLevel(SubsetCtx& C, int j) {
    Scratch& sc = *C.sc;
    const size_t nwords = (((size_t)1 << C.na) + 63) / 64;
    std::memset(sc.seen.data(), 0, sizeof(uint64_t) * nwords);
    uint64_t* U0 = sc.ubuf.data();
    for (int w = 0; w < C.W; ++w) U0[w] = 0;
    const uint32_t all = (1u << C.na) - 1u;
    return subsetDfs(C, j, 0, 0u, U0, all);
}

// witness 逐球必要贡献诊断：去掉该球后的采样最坏余量与缺口 probe
void witnessNecessary(Solver& S, const int* wl, int n, Scratch& sc, GenDetail* det) {
    if (!det) return;
    const int np = S.mesh.npts;
    for (int q = 0; q < n; ++q) {
        double qmin = 1e300;
        int ap = -1;
        for (int p = 0; p < np; ++p) {
            double v = -1e300;
            for (int t = 0; t < n; ++t) {
                if (t == q) continue;
                const double mm = sc.m[(size_t)wl[t] * np + p];
                if (mm > v) v = mm;
            }
            if (v < qmin) {
                qmin = v;
                ap = p;
            }
        }
        det->necessary[q] = (qmin < 0.0) ? 1 : 0;
        det->crit_probe[q] = ap;
    }
}

// 固定 (m,t) 的通用分类
Cls classifyAtGeneric(Solver& S, int mi, double t, Scratch& sc, GenDetail* det = nullptr) {
    Cls r;
    const int np = S.mesh.npts, W = sc.W;
    ++sc.n_classify;
    if (det) det->reset();

    int act[MAXB];
    Vec3 Cs[MAXB];
    double eps[MAXB];
    Vec3 V;
    const int na = activeBalls(S, mi, t, V, act, Cs, eps);
    r.n_active = na;
    if (det) {
        det->n_active = na;
        det->active.assign(act, act + na);
    }
    if (na == 0) {
        r.reason = "no_active_ball";
        if (det) det->reason = r.reason;
        return r;
    }

    // ---- r=1：单球解析（权威）----
    for (int k = 0; k < na; ++k) {
        ++sc.n_single;
        if (S.singleFull(V, Cs[k])) {
            r.label = 1;
            r.q = 1e300;
            r.qw = 1e300;
            r.wsize = 1;
            r.w[0] = act[k];
            if (det) {
                det->label = 1;
                det->q_full = 1e300;
                det->q_witness = 1e300;
                det->wsize = 1;
                det->witness[0] = act[k];
                det->guard_status = 1;
            }
            return r;
        }
    }

    // ---- 共享 margin 矩阵 / bitset / 全体并集 ----
    const double R2 = S.R * S.R;
    makeMargins(S, V, na, Cs, eps, sc);
    double qfull = 1e300;
    for (int p = 0; p < np; ++p)
        if (sc.gm[p] < qfull) qfull = sc.gm[p];
    r.q = qfull;
    if (det) {
        det->q_full = qfull;
        // Q1 代理：max_i min_p m_i（精确，供 witness 报告 Q1..Qk）
        for (int k = 0; k < na; ++k) {
            const double* mk = &sc.m[(size_t)k * np];
            double mm = 1e300;
            for (int p = 0; p < np; ++p)
                if (mk[p] < mm) mm = mk[p];
            if (mm > det->Q[1]) det->Q[1] = mm;
            ++det->Qn[1];
        }
    }
    bool full = true;
    for (int w = 0; w < W; ++w)
        if (sc.ball[w] != sc.mask[w]) {
            full = false;
            break;
        }
    if (!full) {
        r.label = 0;  // 采样并集不满：真实缺口，不枚举任何子集
        r.reason = "union_incomplete";
        if (det) {
            det->label = 0;
            det->reason = r.reason;
            det->guard_status = 2;
        }
        return r;
    }

    // 覆盖阈值：默认 thr = -taumax（数值容差），--tau-cov 提高要求
    double taumax = 0.0;
    for (int k = 0; k < na; ++k) taumax = std::max(taumax, 10.0 * eps[k]);
    const double thr = S.opt.tauCov - taumax;

    // ---- 全体并集 guard（必须通过才能谈阶次）----
    const GuardRes gr = guardUnion(S, V, na, Cs, thr, sc);
    if (det) {
        det->nlow = gr.nlow;
        det->nrefined = gr.nrefined;
        det->guard_status = gr.capped ? 3 : (gr.pass ? 1 : 2);
    }
    if (gr.capped) {
        r.label = L_UNRESOLVED;
        r.reason = "full_guard_refine_cap";
        ++sc.n_unresolved;
        if (det) {
            det->label = r.label;
            det->reason = r.reason;
        }
        return r;
    }
    if (!gr.pass) {
        r.label = 0;
        r.q = std::min(qfull, gr.qmin);
        r.reason = "union_guard_gap";
        if (det) {
            det->label = 0;
            det->reason = r.reason;
        }
        return r;
    }
    if (na == 1) {
        // 单球解析失败但采样/guard 认为覆盖：两条路径矛盾
        r.label = L_INCONS;
        r.reason = "single_analytic_vs_mesh";
        ++sc.n_incons;
        if (det) {
            det->label = r.label;
            det->reason = r.reason;
        }
        return r;
    }

    // ---- 逐层最小阶搜索（design §2.3）：低阶必须全部失败 ----
    SubsetCtx C;
    C.S = &S;
    C.sc = &sc;
    C.V = V;
    C.na = na;
    C.Cs = Cs;
    C.R2 = R2;
    C.thr = thr;
    C.W = W;
    C.budget = S.opt.maxSubsetTests;
    C.resetQ();
    const int jmax = std::min(na, S.opt.maxOrder);
    for (int j = 2; j <= jmax; ++j) {
        if (searchLevel(C, j)) {
            r.label = j;
            r.qw = C.qw;
            r.wsize = j;
            for (int q = 0; q < j; ++q) r.w[q] = act[C.w[q]];
            if (det) {
                det->label = j;
                det->q_witness = C.qw;
                det->wsize = j;
                for (int q = 0; q < j; ++q) det->witness[q] = act[C.w[q]];
                det->pruned = C.pruned;
                for (int q = 2; q <= MAXORDER; ++q) {
                    det->cand[q] = C.cand[q];
                    det->tested[q] = C.tested[q];
                    det->Q[q] = C.Q[q];
                    det->Qn[q] = C.Qn[q];
                }
                for (int q = 2; q < j; ++q) {
                    det->low_q_max = std::max(det->low_q_max, C.Q[q]);
                    if (C.cand[q] > 0) det->low_mesh_cover = true;
                }
                witnessNecessary(S, C.w, j, sc, det);
            }
            return r;
        }
        if (C.budget_hit) {
            r.label = L_UNRESOLVED;
            r.reason = "subset_budget";
            ++sc.n_unresolved;
            if (det) {
                det->label = r.label;
                det->reason = r.reason;
                det->pruned = C.pruned;
                for (int q = 2; q <= MAXORDER; ++q) {
                    det->cand[q] = C.cand[q];
                    det->tested[q] = C.tested[q];
                    det->Q[q] = C.Q[q];
                    det->Qn[q] = C.Qn[q];
                }
            }
            return r;
        }
    }
    if (jmax < na) {  // 未到 na 即被 --max-order 截断：不得冒充更高阶
        r.label = L_UNRESOLVED;
        r.reason = "order_cap";
        ++sc.n_unresolved;
        if (det) {
            det->label = r.label;
            det->reason = r.reason;
            det->pruned = C.pruned;
            for (int q = 2; q <= MAXORDER; ++q) {
                det->cand[q] = C.cand[q];
                det->tested[q] = C.tested[q];
                det->Q[q] = C.Q[q];
                det->Qn[q] = C.Qn[q];
            }
        }
        return r;
    }
    // 全体并集 guard 通过、但全体有效球（j=na）也未通过子集 guard：数值矛盾
    r.label = L_INCONS;
    r.reason = "union_guard_vs_full_subset";
    ++sc.n_incons;
    if (det) {
        det->label = r.label;
        det->reason = r.reason;
        det->pruned = C.pruned;
    }
    return r;
}

// ---------------------------------------------------------------------------
// 通用阶次代理（design §2.6）
//   Q_j(t) = max_{S: |S|=j, U(S)=mask} min_p max_{i∈S} m_i(P_p)
//   只枚举 bitset 覆盖候选（覆盖的必要条件），不做 guard、不产生标签或时长。
//   J_k = min(q_full, Q_k, -Q_{k-1}) 只用于 FAST 排序与候选时刻触发。
// ---------------------------------------------------------------------------
struct ProxyRes {
    int na = 0;
    double qfull = -1e300;
    double Q[MAXORDER + 1];
    int wsize[MAXORDER + 1];
    int w[MAXORDER + 1][MAXORDER];
    int cand[MAXORDER + 1];
    int tested[MAXORDER + 1];
    double J[MAXORDER + 1];
    bool budget_hit = false;
    void reset() {
        na = 0;
        qfull = -1e300;
        budget_hit = false;
        for (int j = 0; j <= MAXORDER; ++j) {
            Q[j] = -1e300;
            wsize[j] = 0;
            cand[j] = tested[j] = 0;
            J[j] = -1e300;
            for (int t = 0; t < MAXORDER; ++t) w[j][t] = -1;
        }
    }
};

void proxyAt(Solver& S, int mi, double t, Scratch& sc, ProxyRes& o, int budget) {
    o.reset();
    const int np = S.mesh.npts, W = sc.W;
    int act[MAXB];
    Vec3 Cs[MAXB];
    double eps[MAXB];
    Vec3 V;
    const int na = activeBalls(S, mi, t, V, act, Cs, eps);
    o.na = na;
    if (na == 0) return;
    makeMargins(S, V, na, Cs, eps, sc);
    double qfull = 1e300;
    for (int p = 0; p < np; ++p)
        if (sc.gm[p] < qfull) qfull = sc.gm[p];
    o.qfull = qfull;

    // Q1：单球代理
    for (int k = 0; k < na; ++k) {
        const double* mk = &sc.m[(size_t)k * np];
        double m = 1e300;
        for (int p = 0; p < np; ++p)
            if (mk[p] < m) m = mk[p];
        if (m > o.Q[1]) {
            o.Q[1] = m;
            o.wsize[1] = 1;
            o.w[1][0] = act[k];
        }
    }
    o.cand[1] = o.tested[1] = na;

    bool full = true;
    for (int w = 0; w < W; ++w)
        if (sc.ball[w] != sc.mask[w]) {
            full = false;
            break;
        }
    if (full && na >= 2) {
        SubsetCtx C;
        C.S = &S;
        C.sc = &sc;
        C.V = V;
        C.na = na;
        C.Cs = Cs;
        C.R2 = S.R * S.R;
        C.thr = 0.0;
        C.W = W;
        C.np = np;
        C.budget = budget;
        C.no_guard = true;
        C.resetQ();
        const int jmax = std::min(na, S.opt.maxOrder);
        for (int j = 2; j <= jmax; ++j) {
            searchLevel(C, j);
            if (C.budget_hit) break;
        }
        o.budget_hit = C.budget_hit;
        for (int j = 2; j <= jmax; ++j) {
            o.Q[j] = C.Q[j];
            o.cand[j] = C.cand[j];
            o.tested[j] = C.tested[j];
            o.wsize[j] = C.wsizeAll[j];
            for (int q = 0; q < C.wsizeAll[j]; ++q) o.w[j][q] = act[C.wAll[j][q]];
        }
    }
    for (int k = 2; k <= MAXORDER; ++k)
        o.J[k] = std::min(std::min(qfull, o.Q[k]), -o.Q[k - 1]);
}

}  // namespace

namespace {

// ---------------------------------------------------------------------------
// 单球解析窗口：复现 verify_final.windows 口径
//   [t_det, min(t_det+T_eff, t_hit)] 上 dt 全段收集 + 起止端点二分 eps
// ---------------------------------------------------------------------------
struct Win {
    double s = 0.0, e = 0.0;
};
inline double segLen(const std::vector<Win>& v) {
    double s = 0.0;
    for (const Win& w : v) s += w.e - w.s;
    return s;
}

std::vector<Win> singleWindows(const Solver& S, int bombIdx, int mi, double DT, double EPS) {
    std::vector<Win> out;
    const Bomb& b = S.bombs[bombIdx];
    const Missile& M = S.missiles[mi];
    const double t_det = b.tdet;
    const double t1 = std::min(b.tend, M.t_hit);
    if (t1 <= t_det + 1e-12) return out;
    auto f = [&](double t) {
        Vec3 C;
        if (!S.cloudPos(b, t, C)) return false;
        return S.singleFull(S.missilePos(mi, t), C);
    };
    const int n = (int)std::floor((t1 - t_det) / DT + 1e-9) + 1;
    std::vector<char> occ(n);
    for (int k = 0; k < n; ++k) occ[k] = f(t_det + k * DT) ? 1 : 0;
    std::vector<std::pair<double, double>> raw;
    bool in = false;
    double s0 = 0.0;
    for (int k = 0; k < n; ++k) {
        double t = t_det + k * DT;
        if (occ[k] && !in) {
            in = true;
            s0 = t;
        } else if (!occ[k] && in) {
            raw.push_back({s0, t_det + (k - 1) * DT});
            in = false;
        }
    }
    if (in) raw.push_back({s0, t_det + (n - 1) * DT});
    for (auto& g : raw) {
        double lo = g.first - DT;
        while (lo > t_det && f(lo)) lo -= DT;
        double hi = g.first;
        for (int it = 0; it < 300 && hi - lo > EPS; ++it) {
            double mid = 0.5 * (lo + hi);
            if (f(mid)) hi = mid; else lo = mid;
        }
        double s0b = std::max(hi, t_det);
        double lo2 = g.second, hi2 = g.second + DT;
        while (hi2 < t1 && f(hi2)) hi2 += DT;
        for (int it = 0; it < 300 && hi2 - lo2 > EPS; ++it) {
            double mid = 0.5 * (lo2 + hi2);
            if (f(mid)) lo2 = mid; else hi2 = mid;
        }
        double e0 = std::min(lo2, t1);
        if (e0 - s0b >= 1e-6) out.push_back({s0b, e0});
    }
    return out;
}

std::vector<Win> mergeWins(const std::vector<Win>& a) {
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

// ---------------------------------------------------------------------------
// 时间扫描
// ---------------------------------------------------------------------------
struct Seg {
    double s = 0.0, e = 0.0;
    int label = 0;
};

std::vector<double> buildProbeTimes(const Solver& S, int mi, const Options& opt) {
    const Missile& M = S.missiles[mi];
    const double th = M.t_hit;
    std::vector<double> T;
    T.reserve((size_t)(th / opt.dt * opt.phases) + 64);
    T.push_back(0.0);
    T.push_back(th);
    for (const Bomb& b : S.bombs) {
        if (b.tdet > 0.0 && b.tdet < th) T.push_back(b.tdet);
        if (b.tend > 0.0 && b.tend < th) T.push_back(b.tend);
    }
    const int n = (int)std::floor(th / opt.dt);
    for (int k = 0; k <= n; ++k) {
        for (int p = 0; p < opt.phases; ++p) {
            double t = k * opt.dt + p * opt.dt / opt.phases;
            if (t <= th) T.push_back(t);
        }
    }
    std::sort(T.begin(), T.end());
    std::vector<double> out;
    out.reserve(T.size());
    for (double t : T)
        if (out.empty() || t - out.back() > 1e-12) out.push_back(t);
    return out;
}

void evalTodo(Solver& S, int mi, std::vector<double>& T, std::vector<Cls>& R,
              std::vector<char>& done, std::vector<int>& todo, std::vector<Scratch>& sc) {
#pragma omp parallel for schedule(dynamic, 16)
    for (int j = 0; j < (int)todo.size(); ++j) {
        int k = todo[j];
        R[k] = classifyAtGeneric(S, mi, T[k], sc[omp_get_thread_num()]);
        done[k] = 1;
    }
    todo.clear();
}

void refineTimes(Solver& S, int mi, const Options& opt, std::vector<double>& T,
                 std::vector<Cls>& R, std::vector<char>& done, std::vector<int>& todo,
                 std::vector<Scratch>& sc) {
    int inserted = 0;
    for (int iter = 0; iter < opt.maxRefineIter; ++iter) {
        std::vector<double> add;
        for (int k = 0; k + 1 < (int)T.size(); ++k) {
            if ((R[k].label == 0 || R[k].label == L_UNRESOLVED) &&
                (R[k + 1].label == 0 || R[k + 1].label == L_UNRESOLVED)) {
                double qmax = std::max(R[k].q, R[k + 1].q);
                if (qmax > -opt.tauTime) {
                    double a = T[k], b = T[k + 1], d = (b - a) / 4.0;
                    for (int j = 1; j < 4; ++j) add.push_back(a + j * d);
                }
            }
        }
        if (add.empty() || inserted + (int)add.size() > opt.maxInsertProbes) break;
        inserted += (int)add.size();
        std::vector<std::pair<double, Cls>> comb;
        comb.reserve(T.size() + add.size());
        for (int k = 0; k < (int)T.size(); ++k) comb.push_back({T[k], R[k]});
        for (double t : add) {
            Cls c;
            c.label = -1;  // 待算标记
            comb.push_back({t, c});
        }
        std::sort(comb.begin(), comb.end(),
                  [](const std::pair<double, Cls>& x, const std::pair<double, Cls>& y) {
                      return x.first < y.first;
                  });
        std::vector<double> T2;
        std::vector<Cls> R2;
        std::vector<char> D2;
        todo.clear();
        for (auto& pr : comb) {
            if (!T2.empty() && pr.first - T2.back() <= 1e-12) {
                if (R2.back().label == -1 && pr.second.label != -1) {
                    R2.back() = pr.second;
                    D2.back() = 1;
                    todo.pop_back();
                }
                continue;
            }
            T2.push_back(pr.first);
            R2.push_back(pr.second);
            D2.push_back(pr.second.label != -1 ? 1 : 0);
            if (pr.second.label == -1) todo.push_back((int)T2.size() - 1);
        }
        T.swap(T2);
        R.swap(R2);
        done.swap(D2);
        evalTodo(S, mi, T, R, done, todo, sc);
    }
}

void splitSeg(Solver& S, int mi, double a, double b, int la, int lb, int depth,
              std::vector<Seg>& out, Scratch& sc, double epsT) {
    if (la == lb) {
        out.push_back({a, b, la});
        return;
    }
    if (b - a <= epsT || depth >= 44) {
        out.push_back({a, b, la});
        return;
    }
    const double m = 0.5 * (a + b);
    Cls c = classifyAtGeneric(S, mi, m, sc);
    splitSeg(S, mi, a, m, la, c.label, depth + 1, out, sc, epsT);
    splitSeg(S, mi, m, b, c.label, lb, depth + 1, out, sc, epsT);
}

std::vector<Win> mergeSegs(const std::vector<Seg>& segs, int label, double eps) {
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
std::vector<Win> mergeAllSegs(const std::vector<Seg>& segs, double eps) {
    std::vector<Win> v;
    for (const Seg& s : segs)
        if (s.label >= 1 && s.label <= MAXORDER + 1) v.push_back({s.s, s.e});  // R1..R15 + R_INCONS
    std::sort(v.begin(), v.end(), [](const Win& x, const Win& y) { return x.s < y.s; });
    std::vector<Win> out;
    for (const Win& w : v) {
        if (!out.empty() && w.s - out.back().e <= eps) {
            if (w.e > out.back().e) out.back().e = w.e;
        } else {
            out.push_back(w);
        }
    }
    return out;
}

// 每阶代表 witness（区间中点重分类的完整诊断）
struct WitnessRec {
    double t = 0.0;
    Win win;
    GenDetail det;
};

struct TargetResult {
    std::string name;
    double T[MAXORDER + 1] = {};  // T1..T15
    std::vector<Win> wins[MAXORDER + 1];
    std::vector<WitnessRec> wit[MAXORDER + 1];
    double Tincons = 0.0, Tunres = 0.0, Tfull = 0.0, Tdet = 0.0, T1analytic = 0.0;
    std::vector<Win> rincons, runres, full;
    long long probes = 0, point_evals = 0, single_calls = 0;
    long long subset_tests = 0, subset_cand = 0, subset_pruned = 0, budget_hits = 0;
    long long subset_tests_by_order[MAXORDER + 1] = {};
    long long subset_cand_by_order[MAXORDER + 1] = {};
    long long cells_refined = 0, low_margin_probes = 0, classify_calls = 0;
    long long n_incomplete_probes = 0;
    long long n_order_probes[MAXORDER + 1] = {};
    long long n_incons_probes = 0, n_unresolved_probes = 0;
    long long active_hist[MAXB + 1] = {};
    double max_q_incomplete = -1e300;  // INCOMPLETE probe 的最大覆盖余量（漏窗风险指标）
    double max_q_incomplete_interior = -1e300;  // 深洞内部 INCOMPLETE probe 的最大余量
    double wall = 0.0;
};

void sumScratch(const std::vector<Scratch>& sc, TargetResult& tr) {
    tr.point_evals = tr.single_calls = tr.subset_tests = tr.subset_cand = 0;
    tr.subset_pruned = tr.budget_hits = 0;
    tr.cells_refined = tr.low_margin_probes = tr.classify_calls = 0;
    for (int j = 0; j <= MAXORDER; ++j) tr.subset_tests_by_order[j] = tr.subset_cand_by_order[j] = 0;
    for (const Scratch& s : sc) {
        tr.point_evals += s.n_point_evals;
        tr.single_calls += s.n_single;
        tr.subset_tests += s.n_subset_tests;
        tr.subset_cand += s.n_subset_cand;
        tr.subset_pruned += s.n_subset_pruned;
        tr.budget_hits += s.n_budget_hits;
        for (int j = 0; j <= MAXORDER; ++j) {
            tr.subset_tests_by_order[j] += s.n_subset_tests_by_order[j];
            tr.subset_cand_by_order[j] += s.n_subset_cand_by_order[j];
        }
        tr.cells_refined += s.n_cells_refined;
        tr.low_margin_probes += s.n_low_margin;
        tr.classify_calls += s.n_classify;
    }
}

}  // namespace

namespace {

// ---------------------------------------------------------------------------
// 输入
// ---------------------------------------------------------------------------
bool loadPlan(Solver& S, const std::string& path) {
    std::ifstream fh(path);
    if (!fh) {
        std::cerr << "cannot open plan: " << path << "\n";
        return false;
    }
    std::map<std::string, int> uavIdx;
    std::string line;
    std::vector<std::pair<std::string, std::array<double, 3>>> missileRaw;
    std::vector<std::pair<std::string, std::array<double, 2>>> uavRaw;
    std::vector<std::array<double, 4>> bombRaw;  // uav idx, idx, td, tf  (uav idx resolved later)
    std::vector<std::string> bombUav;
    while (std::getline(fh, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream is(line);
        std::string key;
        is >> key;
        if (key == "g") is >> S.G;
        else if (key == "cloud_radius") is >> S.R;
        else if (key == "sink_speed") is >> S.V_SINK;
        else if (key == "effective") is >> S.T_EFF;
        else if (key == "target_center") is >> S.geom.O.x >> S.geom.O.y >> S.geom.O.z;
        else if (key == "target_radius") is >> S.geom.rT;
        else if (key == "target_height") is >> S.geom.hT;
        else if (key == "missile_speed") is >> S.VM;
        else if (key == "aim") is >> S.aim.x >> S.aim.y >> S.aim.z;
        else if (key == "missile") {
            std::string name;
            double x, y, z;
            is >> name >> x >> y >> z;
            missileRaw.push_back({name, {x, y, z}});
        } else if (key == "uav") {
            std::string id;
            double x, y, z, th, v;
            is >> id >> x >> y >> z >> th >> v;
            uavIdx[id] = (int)uavRaw.size();
            uavRaw.push_back({id, {th, v}});
            UAV u;
            u.id = id;
            u.start = Vec3(x, y, z);
            u.theta_deg = th;
            u.v = v;
            S.uavs.push_back(u);
        } else if (key == "bomb") {
            std::string uid;
            double idx, td, tf;
            is >> uid >> idx >> td >> tf;
            bombUav.push_back(uid);
            bombRaw.push_back({(double)idx, td, tf, 0.0});
        }
    }
    // 导弹
    for (auto& mr : missileRaw) {
        Missile M;
        M.name = mr.first;
        M.start = Vec3(mr.second[0], mr.second[1], mr.second[2]);
        Vec3 d = S.aim - M.start;
        double L = d.norm();
        M.dir = d / L;
        M.t_hit = L / S.VM;
        S.missiles.push_back(M);
    }
    // 弹
    for (size_t i = 0; i < bombRaw.size(); ++i) {
        auto it = uavIdx.find(bombUav[i]);
        if (it == uavIdx.end()) {
            std::cerr << "unknown uav in bomb line: " << bombUav[i] << "\n";
            return false;
        }
        const UAV& u = S.uavs[it->second];
        Bomb b;
        b.uav = it->second;
        b.idx = (int)bombRaw[i][0];
        b.td = bombRaw[i][1];
        b.tf = bombRaw[i][2];
        b.tdet = b.td + b.tf;
        const double th = u.theta_deg * PI / 180.0;
        Vec3 d(std::cos(th), std::sin(th), 0.0);
        b.Cdet = Vec3(u.start.x + u.v * d.x * b.tdet, u.start.y + u.v * d.y * b.tdet,
                      u.start.z - 0.5 * S.G * b.tf * b.tf);
        b.tend = b.tdet + S.T_EFF;
        S.bombs.push_back(b);
    }
    return true;
}

MeshSpec specFor(const std::string& name) {
    if (name == "F0") return {48, 4, 3, 48};
    if (name == "S0") return {96, 8, 4, 96};
    if (name == "S1") return {192, 16, 6, 192};
    if (name == "S2") return {288, 24, 8, 288};
    std::cerr << "unknown mesh " << name << ", fallback S0\n";
    return {96, 8, 4, 96};
}

// ---------------------------------------------------------------------------
// 输出
// ---------------------------------------------------------------------------
void writeIntervals(FILE* f, const std::vector<Win>& v) {
    fprintf(f, "[");
    for (size_t i = 0; i < v.size(); ++i)
        fprintf(f, "%s[%.9f,%.9f]", i ? "," : "", v[i].s, v[i].e);
    fprintf(f, "]");
}

// JSON 数值：哨兵 −1e300 / 1e300 输出 null（未计算/不适用），避免非法巨数
inline std::string jnum(double v) {
    if (v < -1e299 || v > 1e299) return std::string("null");
    char b[48];
    snprintf(b, sizeof(b), "%.9f", v);
    return std::string(b);
}
inline double fin(double v) { return v < -1e299 ? -999.0 : v; }

void writeJson(const Solver& S, const std::string& path, const std::vector<TargetResult>& tr,
               double wallTotal, double t1Wall, long long meshPoints, int nthreads,
               bool complete, bool indexGuardPassed) {
    FILE* f = fopen(path.c_str(), "w");
    if (!f) {
        std::cerr << "cannot write " << path << "\n";
        return;
    }
    fprintf(f, "{\n");
    fprintf(f, " \"schema_version\": \"joint_occlusion.generic_order.v1\",\n");
    fprintf(f, " \"run_id\": \"%s\",\n", S.opt.tag.empty() ? "run" : S.opt.tag.c_str());
    fprintf(f, " \"plan_id\": \"%s\",\n", S.opt.planId.c_str());
    fprintf(f, " \"plan_path\": \"%s\",\n", S.opt.planPath.c_str());
    fprintf(f, " \"mode\": \"%s\",\n", S.opt.t1Only ? "T1_ONLY" : S.opt.mode.c_str());
    fprintf(f, " \"complete\": %s,\n", complete ? "true" : "false");
    fprintf(f, " \"precision\": {\"mesh\": \"%s\", \"space_points\": %lld, \"dt\": %.9g, "
               "\"eps_t\": %.9g, \"phases\": %d, \"refine\": %d, \"max_order\": %d, "
               "\"max_subset_tests\": %d, \"tau_cov\": %.9g, \"tau_excl\": %.9g, "
               "\"tau_time\": %.9g, \"max_cells_refine\": %d, \"threads\": %d},\n",
            S.opt.meshName.c_str(), meshPoints, S.opt.dt, S.opt.epsT, S.opt.phases,
            S.opt.refinePairs ? 1 : 0, S.opt.maxOrder, S.opt.maxSubsetTests, S.opt.tauCov,
            S.opt.tauExcl, S.opt.tauTime, S.opt.maxCellsRefine, nthreads);
    fprintf(f, " \"physics\": {\"g\": %.17g, \"cloud_radius\": %.17g, \"sink_speed\": %.17g, "
               "\"effective_seconds\": %.17g, \"missile_speed\": %.17g, "
               "\"target_center\": [%.17g,%.17g,%.17g], \"target_radius\": %.17g, "
               "\"target_height\": %.17g},\n",
            S.G, S.R, S.V_SINK, S.T_EFF, S.VM, S.geom.O.x, S.geom.O.y, S.geom.O.z,
            S.geom.rT, S.geom.hT);
    fprintf(f, " \"labels\": {\"0\": \"INCOMPLETE\", \"16\": \"R_INCONS\", "
               "\"17\": \"R_UNRESOLVED\"},\n");
    fprintf(f, " \"targets\": {\n");
    for (size_t i = 0; i < tr.size(); ++i) {
        const TargetResult& t = tr[i];
        fprintf(f, "  \"%s\": {\n", t.name.c_str());
        fprintf(f, "   \"orders\": {\n");
        for (int k = 1; k <= MAXORDER; ++k) {
            const double dur = t.T[k];
            const char* st = S.opt.t1Only && k > 1
                                 ? "NOT_EVALUATED"
                                 : (dur > 0.0
                                        ? "DETECTED"
                                        : (t.n_order_probes[k] > 0 ? "BELOW_RESOLUTION"
                                                                   : "NOT_DETECTED"));
            fprintf(f, "    \"%d\": {\"duration\": %.9f, \"status\": \"%s\", "
                       "\"n_intervals\": %zu, \"intervals\": ",
                    k, dur, st, t.wins[k].size());
            writeIntervals(f, t.wins[k]);
            fprintf(f, ", \"witness\": ");
            if (!t.wit[k].empty()) {
                const WitnessRec& W = t.wit[k][0];
                const GenDetail& d = W.det;
                fprintf(f, "{\"t_star\": %.9f, \"window\": [%.9f,%.9f], "
                           "\"active\": [", W.t, W.win.s, W.win.e);
                for (size_t q = 0; q < d.active.size(); ++q)
                    fprintf(f, "%s%d", q ? "," : "", d.active[q]);
                fprintf(f, "], \"subset\": [");
                for (int q = 0; q < d.wsize; ++q)
                    fprintf(f, "%s%d", q ? "," : "", d.witness[q]);
                fprintf(f, "], \"q_full\": %s, \"q_witness\": %s, \"Q\": [",
                        jnum(d.q_full).c_str(), jnum(d.q_witness).c_str());
                for (int q = 1; q <= std::min(d.label, MAXORDER); ++q)
                    fprintf(f, "%s%s", q > 1 ? "," : "", jnum(d.Q[q]).c_str());
                fprintf(f, "], \"necessary\": [");
                for (int q = 0; q < d.wsize; ++q)
                    fprintf(f, "%s%d", q ? "," : "", d.necessary[q]);
                fprintf(f, "], \"critical_probe\": [");
                for (int q = 0; q < d.wsize; ++q)
                    fprintf(f, "%s%d", q ? "," : "", d.crit_probe[q]);
                fprintf(f, "], \"cand_by_order\": {");
                bool first = true;
                for (int q = 2; q <= MAXORDER; ++q)
                    if (d.cand[q] > 0) {
                        fprintf(f, "%s\"%d\":%d", first ? "" : ",", q, d.cand[q]);
                        first = false;
                    }
                fprintf(f, "}, \"tested_by_order\": {");
                first = true;
                for (int q = 2; q <= MAXORDER; ++q)
                    if (d.tested[q] > 0) {
                        fprintf(f, "%s\"%d\":%d", first ? "" : ",", q, d.tested[q]);
                        first = false;
                    }
                fprintf(f, "}, \"pruned_bnb\": %d, \"low_margin_cells\": %d, "
                           "\"cells_refined\": %d, \"guard_status\": %d, "
                           "\"low_q_max_proxy\": %s, \"low_mesh_cover\": %s}\n",
                        d.pruned, d.nlow, d.nrefined, d.guard_status,
                        jnum(d.low_q_max).c_str(), d.low_mesh_cover ? "true" : "false");
            } else {
                fprintf(f, "null\n");
            }
            fprintf(f, "    }%s\n", k < MAXORDER ? "," : "");
        }
        fprintf(f, "   },\n");
        fprintf(f, "   \"T_incons\": %.9f, \"T_unresolved\": %.9f, "
                   "\"T_full_determinate\": %.9f, \"T_full\": %.9f, "
                   "\"T1_analytic\": %.9f,\n",
                t.Tincons, t.Tunres, t.Tdet, t.Tfull, t.T1analytic);
        fprintf(f, "   \"intervals_incons\": ");
        writeIntervals(f, t.rincons);
        fprintf(f, ", \"intervals_unresolved\": ");
        writeIntervals(f, t.runres);
        fprintf(f, ", \"intervals_full\": ");
        writeIntervals(f, t.full);
        fprintf(f, ",\n");
        fprintf(f, "   \"resolution\": {\"space_points\": %lld, \"time_probes\": %lld, "
                   "\"t_hit\": %.9f, \"unresolved_intervals\": %zu, "
                   "\"order_probes\": {",
                meshPoints, t.probes, S.missiles[i].t_hit, t.runres.size());
        for (int k = 1; k <= MAXORDER; ++k)
            fprintf(f, "%s\"%d\":%lld", k > 1 ? "," : "", k, t.n_order_probes[k]);
        fprintf(f, "}},\n");
        fprintf(f, "   \"diagnostics\": {\"classify_calls\": %lld, "
                   "\"active_histogram\": {",
                t.classify_calls);
        {
            bool first = true;
            for (int k = 0; k <= MAXB; ++k)
                if (t.active_hist[k] > 0) {
                    fprintf(f, "%s\"%d\":%lld", first ? "" : ",", k, t.active_hist[k]);
                    first = false;
                }
        }
        fprintf(f, "}, \"subset_candidates_by_order\": {");
        for (int k = 2; k <= MAXORDER; ++k)
            fprintf(f, "%s\"%d\":%lld", k > 2 ? "," : "", k, t.subset_cand_by_order[k]);
        fprintf(f, "}, \"subset_tested_by_order\": {");
        for (int k = 2; k <= MAXORDER; ++k)
            fprintf(f, "%s\"%d\":%lld", k > 2 ? "," : "", k, t.subset_tests_by_order[k]);
        fprintf(f, "}, \"subset_tests\": %lld, \"subset_candidates\": %lld, "
                   "\"subset_pruned_bnb\": %lld, \"subset_budget_hits\": %lld, "
                   "\"point_evals\": %lld, \"single_calls\": %lld, "
                   "\"cells_refined\": %lld, \"low_margin_probes\": %lld, "
                   "\"cache_hits\": 0, \"incomplete_probes\": %lld, "
                   "\"incons_probes\": %lld, \"unresolved_probes\": %lld, "
                   "\"max_q_incomplete\": %.6f, \"max_q_incomplete_interior\": %.6f, "
                   "\"wall_s\": %.6f}\n",
                t.subset_tests, t.subset_cand, t.subset_pruned, t.budget_hits,
                t.point_evals, t.single_calls, t.cells_refined, t.low_margin_probes,
                t.n_incomplete_probes, t.n_incons_probes, t.n_unresolved_probes,
                t.max_q_incomplete, t.max_q_incomplete_interior, t.wall);
        fprintf(f, "  }%s\n", i + 1 < tr.size() ? "," : "");
    }
    fprintf(f, " },\n");
    double T[MAXORDER + 1] = {};
    double Tic = 0, Tun = 0, Tf = 0, Tdet = 0, T1a = 0;
    for (const auto& t : tr) {
        for (int k = 1; k <= MAXORDER; ++k) T[k] += t.T[k];
        Tic += t.Tincons;
        Tun += t.Tunres;
        Tf += t.Tfull;
        Tdet += t.Tdet;
        T1a += t.T1analytic;
    }
    fprintf(f, " \"total\": {");
    for (int k = 1; k <= MAXORDER; ++k) fprintf(f, "\"T%d\": %.9f, ", k, T[k]);
    double Tge4 = 0.0;
    for (int k = 4; k <= MAXORDER; ++k) Tge4 += T[k];
    fprintf(f, "\"T_incons\": %.9f, \"T_unresolved\": %.9f, "
               "\"T_full_determinate\": %.9f, \"T_full\": %.9f, \"T1_analytic\": %.9f, "
               "\"legacy_T_ge4\": %.9f},\n",
            Tic, Tun, Tdet, Tf, T1a, Tge4);
    fprintf(f, " \"total_status\": {");
    for (int k = 1; k <= MAXORDER; ++k)
        fprintf(f, "%s\"%d\": \"%s\"", k > 1 ? ", " : "", k,
                (S.opt.t1Only && k > 1)
                    ? "NOT_EVALUATED"
                    : (T[k] > 0.0 ? "DETECTED" : "NOT_DETECTED"));
    fprintf(f, "},\n");
    double sumk = 0.0;
    for (int k = 1; k <= MAXORDER; ++k) sumk += T[k];
    fprintf(f, " \"checks\": {\"decomposition_diff\": %.12g, "
               "\"determinate_decomposition_diff\": %.12g, "
               "\"legacy_Tge3_derived\": %.9f, \"legacy_Tge4_derived\": %.9f, "
               "\"full_minus_T1\": %.12g, \"t1_analytic_diff\": %.12g, "
               "\"index_guard_passed\": %s},\n",
            Tf - (sumk + Tic), Tdet - sumk, T[3] + Tge4, Tge4, Tf - T[1], T[1] - T1a,
            indexGuardPassed ? "true" : "false");
    fprintf(f, " \"runtime\": {\"wall_s\": %.6f, \"t1_wall_s\": %.6f, \"threads\": %d}\n",
            wallTotal, t1Wall, nthreads);
    fprintf(f, "}\n");
    fclose(f);
}

void writeCsv(const std::string& path, const std::vector<TargetResult>& tr, const Solver& S) {
    FILE* f = fopen(path.c_str(), "w");
    if (!f) return;
    fprintf(f, "target");
    for (int k = 1; k <= MAXORDER; ++k) fprintf(f, ",T%d", k);
    fprintf(f, ",T_incons,T_unresolved,T_full_determinate,T_full,T1_analytic,"
               "time_probes,space_points,subset_tests,subset_candidates,point_evals,wall_s\n");
    for (size_t i = 0; i < tr.size(); ++i) {
        const TargetResult& t = tr[i];
        fprintf(f, "%s", t.name.c_str());
        for (int k = 1; k <= MAXORDER; ++k) fprintf(f, ",%.6f", t.T[k]);
        fprintf(f, ",%.6f,%.6f,%.6f,%.6f,%.6f,%lld,%lld,%lld,%lld,%lld,%.3f\n", t.Tincons,
                t.Tunres, t.Tdet, t.Tfull, t.T1analytic, t.probes, (long long)S.mesh.npts,
                t.subset_tests, t.subset_cand, t.point_evals, t.wall);
    }
    double T[MAXORDER + 1] = {};
    double Tic = 0, Tun = 0, Tf = 0, Tdet = 0;
    for (const auto& t : tr) {
        for (int k = 1; k <= MAXORDER; ++k) T[k] += t.T[k];
        Tic += t.Tincons;
        Tun += t.Tunres;
        Tf += t.Tfull;
        Tdet += t.Tdet;
    }
    fprintf(f, "TOTAL");
    double sumk = 0;
    double T1a = 0;
    long long probes = 0, stests = 0, scand = 0, pev = 0;
    double wtot = 0.0;
    for (const auto& t : tr) {
        T1a += t.T1analytic;
        probes += t.probes;
        stests += t.subset_tests;
        scand += t.subset_cand;
        pev += t.point_evals;
        wtot += t.wall;
    }
    for (int k = 1; k <= MAXORDER; ++k) {
        fprintf(f, ",%.6f", T[k]);
        sumk += T[k];
    }
    fprintf(f, ",%.6f,%.6f,%.6f,%.6f,%.6f,%lld,%lld,%lld,%lld,%lld,%.3f\n", Tic, Tun, Tdet,
            Tf, T1a, probes, (long long)S.mesh.npts, stests, scand, pev, wtot);
    (void)sumk;
    fclose(f);
}

// ---------------------------------------------------------------------------
// 代理扫描输出（generic：Q1..Q_max_order、J_k、候选/预算计数）
// ---------------------------------------------------------------------------
void writeProxyJson(const std::string& path, const Solver& S, const std::vector<ProxyRes>& pt,
                    const std::vector<std::string>& names, double wall, int nthreads) {
    FILE* f = fopen(path.c_str(), "w");
    if (!f) {
        std::cerr << "cannot write " << path << "\n";
        return;
    }
    fprintf(f, "{\n \"schema_version\": \"joint_occlusion.order_proxy.v2\",\n");
    fprintf(f, " \"tag\": \"%s\",\n", S.opt.tag.c_str());
    fprintf(f, " \"precision\": {\"mesh\": \"%s\", \"proxy_dt\": %.9g, "
               "\"space_points\": %d, \"max_order\": %d},\n",
            S.opt.meshName.c_str(), S.opt.proxyDt, S.mesh.npts, S.opt.maxOrder);
    fprintf(f, " \"targets\": {\n");
    for (size_t i = 0; i < pt.size(); ++i) {
        const ProxyRes& t = pt[i];
        fprintf(f, "  \"%s\": {\"Q\": [", names[i].c_str());
        for (int k = 1; k <= MAXORDER; ++k)
            fprintf(f, "%s%s", k > 1 ? "," : "", jnum(t.Q[k]).c_str());
        fprintf(f, "], \"J\": [");
        for (int k = 1; k <= MAXORDER; ++k)
            fprintf(f, "%s%s", k > 1 ? "," : "", jnum(t.J[k]).c_str());
        fprintf(f, "], \"subset\": [");
        for (int q = 0; q < t.wsize[2]; ++q) fprintf(f, "%s%d", q ? "," : "", t.w[2][q]);
        fprintf(f, "], \"cand\": [");
        for (int k = 1; k <= MAXORDER; ++k)
            fprintf(f, "%s%d", k > 1 ? "," : "", t.cand[k]);
        fprintf(f, "], \"tested\": [");
        for (int k = 1; k <= MAXORDER; ++k)
            fprintf(f, "%s%d", k > 1 ? "," : "", t.tested[k]);
        fprintf(f, "], \"budget_hit\": %s}%s\n", t.budget_hit ? "true" : "false",
                i + 1 < pt.size() ? "," : "");
    }
    fprintf(f, " },\n \"runtime\": {\"wall_s\": %.6f, \"threads\": %d}\n", wall, nthreads);
    fprintf(f, "}\n");
    fclose(f);
}

}  // namespace

const char* labelName(int l) {
    static const char* N[18] = {"INCOMPLETE", "R1",  "R2",  "R3",  "R4",  "R5",  "R6",
                                "R7",         "R8",  "R9",  "R10", "R11", "R12", "R13",
                                "R14",        "R15", "R_INCONS", "R_UNRESOLVED"};
    return (l >= 0 && l <= 17) ? N[l] : "UNKNOWN";
}

// ---------------------------------------------------------------------------
// 索引回归自检（design §2.2 / §10.4 风险 1）
//   (1) sc.m 行 k 必须对应 Cs[k] 的点 margin
//   (2) act[k] 对应的 bombs[act[k]] 云团中心必须等于 Cs[k]
//   (3) 子集 idx 映射下的采样最坏余量必须等于直接按 Cs[idx[q]] 计算的结果
//   (4) witness 原始 index 必须能回代到同一云团
// ---------------------------------------------------------------------------
struct SelfCheck {
    long long points = 0, subsets = 0, witnesses = 0;
    double row_vs_cs = 0.0, act_vs_bomb = 0.0, subset_margin = 0.0, witness_map = 0.0;
    bool ok() const {
        return row_vs_cs <= 1e-12 && act_vs_bomb <= 1e-9 && subset_margin <= 1e-12 &&
               witness_map <= 1e-9;
    }
};

void indexSelfCheck(Solver& S, Scratch& sc, const std::vector<double>& times, SelfCheck& o) {
    const int np = S.mesh.npts;
    const double R2 = S.R * S.R;
    for (int mi = 0; mi < (int)S.missiles.size(); ++mi) {
        for (double t : times) {
            int act[MAXB];
            Vec3 Cs[MAXB];
            double eps[MAXB];
            Vec3 V;
            const int na = activeBalls(S, mi, t, V, act, Cs, eps);
            if (na < 2) continue;
            makeMargins(S, V, na, Cs, eps, sc);
            for (int k = 0; k < na; ++k) {
                for (int p = 0; p < np; p += 13) {
                    const double ref = pointMargin(V, Cs[k], R2, S.mesh.px[p], S.mesh.py[p],
                                                   S.mesh.pz[p]);
                    const double got = sc.m[(size_t)k * np + p];
                    o.row_vs_cs = std::max(o.row_vs_cs, std::fabs(ref - got));
                    ++o.points;
                }
                Vec3 Cb;
                if (S.cloudPos(S.bombs[act[k]], t, Cb)) {
                    o.act_vs_bomb = std::max(o.act_vs_bomb, (Cb - Cs[k]).norm());
                    ++o.points;
                }
            }
            // 子集映射：不同基数下比较 idx 路径与直接 Cs 路径
            for (int j = 2; j <= std::min(na, 5); ++j) {
                int idx[MAXORDER];
                for (int q = 0; q < j; ++q) idx[q] = (q * 3 + 1) % na;
                bool dup = false;
                for (int a = 0; a < j && !dup; ++a)
                    for (int b = a + 1; b < j; ++b)
                        if (idx[a] == idx[b]) dup = true;
                if (dup) continue;
                double qm = -1e300;
                coverSubset(S, V, Cs, idx, j, R2, -1e300, sc, &qm);
                double ref = 1e300;
                for (int p = 0; p < np; ++p) {
                    double v = -1e300;
                    for (int q = 0; q < j; ++q) {
                        const double mm = pointMargin(V, Cs[idx[q]], R2, S.mesh.px[p],
                                                      S.mesh.py[p], S.mesh.pz[p]);
                        if (mm > v) v = mm;
                    }
                    if (v < ref) ref = v;
                }
                if (qm > -1e299) o.subset_margin = std::max(o.subset_margin, std::fabs(qm - ref));
                ++o.subsets;
            }
            // witness 回代：witness 原始 index 的云团中心必须是该时刻活跃球之一
            GenDetail d;
            Cls c = classifyAtGeneric(S, mi, t, sc, &d);
            if (c.label >= 1 && c.label <= MAXORDER) {
                for (int q = 0; q < c.wsize; ++q) {
                    Vec3 Cb;
                    double best = 1e300;
                    if (S.cloudPos(S.bombs[c.w[q]], t, Cb)) {
                        for (int k = 0; k < na; ++k) best = std::min(best, (Cb - Cs[k]).norm());
                        o.witness_map = std::max(o.witness_map, best);
                    } else {
                        o.witness_map = 1e300;
                    }
                    ++o.witnesses;
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// 参考实现：对固定 (m,t) 暴力枚举所有子集，返回真正的最小覆盖阶
//   仅用于小网格自检（--synth-ring / --brute），不进入生产扫描。
// ---------------------------------------------------------------------------
struct BruteRes {
    int label = 0;          // 0=INCOMPLETE（全 15 球并集也不覆盖）
    int wsize = 0;
    int w[MAXORDER] = {};
    long long tested = 0;
    bool union_full = false;  // 采样 bitset 全体并集是否满
};

BruteRes bruteMinOrder(Solver& S, int mi, double t, Scratch& sc) {
    BruteRes r;
    int act[MAXB];
    Vec3 Cs[MAXB];
    double eps[MAXB];
    Vec3 V;
    const int na = activeBalls(S, mi, t, V, act, Cs, eps);
    if (na == 0) return r;
    const double R2 = S.R * S.R;
    double taumax = 0.0;
    for (int k = 0; k < na; ++k) taumax = std::max(taumax, 10.0 * eps[k]);
    const double thr = S.opt.tauCov - taumax;
    for (int k = 0; k < na; ++k) {
        if (S.singleFull(V, Cs[k])) {
            r.label = 1;
            r.wsize = 1;
            r.w[0] = act[k];
            r.union_full = true;
            return r;
        }
    }
    makeMargins(S, V, na, Cs, eps, sc);
    bool full = true;
    for (int w = 0; w < sc.W; ++w)
        if (sc.ball[w] != sc.mask[w]) {
            full = false;
            break;
        }
    if (!full) return r;  // INCOMPLETE
    r.union_full = true;
    int idx[MAXORDER];
    for (int j = 2; j <= na; ++j) {
        // 字典序枚举全部 j 子集（局部有效序号）
        for (int q = 0; q < j; ++q) idx[q] = q;
        while (true) {
            ++r.tested;
            if (coverSubset(S, V, Cs, idx, j, R2, thr, sc, nullptr)) {
                r.label = j;
                r.wsize = j;
                for (int q = 0; q < j; ++q) r.w[q] = act[idx[q]];
                return r;
            }
            int a = j - 1;
            while (a >= 0 && idx[a] == na - j + a) --a;
            if (a < 0) break;
            ++idx[a];
            for (int b = a + 1; b < j; ++b) idx[b] = idx[b - 1] + 1;
        }
    }
    return r;
}

int main(int argc, char** argv) {
    Options opt;
    bool verbose = false;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto nxt = [&]() -> std::string { return (i + 1 < argc) ? argv[++i] : std::string(); };
        if (a == "--plan") opt.planPath = nxt();
        else if (a == "--mode") opt.mode = nxt();
        else if (a == "--mesh") opt.meshName = nxt();
        else if (a == "--dt") opt.dt = std::atof(nxt().c_str());
        else if (a == "--eps-t") opt.epsT = std::atof(nxt().c_str());
        else if (a == "--threads") opt.threads = std::atoi(nxt().c_str());
        else if (a == "--phases") opt.phases = std::atoi(nxt().c_str());
        else if (a == "--out") opt.outJson = nxt();
        else if (a == "--csv") opt.outCsv = nxt();
        else if (a == "--tag") opt.tag = nxt();
        else if (a == "--plan-id") opt.planId = nxt();
        else if (a == "--wins-csv") opt.winsCsv = nxt();
        else if (a == "--t1-only") opt.t1Only = true;
        else if (a == "--no-refine") opt.refinePairs = false;
        else if (a == "--no-bbox") opt.useBBox = false;
        else if (a == "--max-refine-iter") opt.maxRefineIter = std::atoi(nxt().c_str());
        else if (a == "--tau-time") opt.tauTime = std::atof(nxt().c_str());
        else if (a == "--tau-cov") opt.tauCov = std::atof(nxt().c_str());
        else if (a == "--tau-excl") opt.tauExcl = std::atof(nxt().c_str());
        else if (a == "--max-cells") opt.maxCellsRefine = std::atoi(nxt().c_str());
        else if (a == "--max-order") opt.maxOrder = std::atoi(nxt().c_str());
        else if (a == "--max-subset-tests") opt.maxSubsetTests = std::atoi(nxt().c_str());
        else if (a == "--no-triple") opt.maxOrder = 3;  // 兼容旧名：只枚举到 R3
        else if (a == "--self-check") opt.selfCheck = true;
        else if (a == "--synth-ring") {
            std::string v = nxt();
            size_t c = v.find(',');
            opt.synthK = std::atoi(v.substr(0, c).c_str());
            opt.synthA = (c == std::string::npos) ? 0.0 : std::atof(v.substr(c + 1).c_str());
        }
        else if (a == "--synth-phase") opt.synthPhaseDeg = std::atof(nxt().c_str());
        else if (a == "--synth-t") opt.synthT = std::atof(nxt().c_str());
        else if (a == "--synth-extra") opt.synthExtra = std::atoi(nxt().c_str());
        else if (a == "--synth-layers") opt.synthLayers = std::atoi(nxt().c_str());
        else if (a == "--synth-depth") opt.synthDepth = std::atof(nxt().c_str());
        else if (a == "--synth-shell") opt.synthShell = std::atof(nxt().c_str());
        else if (a == "--verbose") verbose = true;
        else if (a == "--proxy-scan") opt.proxyScan = true;
        else if (a == "--proxy-dt") opt.proxyDt = std::atof(nxt().c_str());
        else if (a == "--proxy-eps") opt.proxyEps = std::atof(nxt().c_str());
        else if (a == "--at") {
            std::string v = nxt();
            size_t pos = 0;
            while (pos <= v.size()) {
                size_t c = v.find(',', pos);
                std::string tok =
                    v.substr(pos, c == std::string::npos ? std::string::npos : c - pos);
                if (!tok.empty()) opt.atTimes.push_back(std::atof(tok.c_str()));
                if (c == std::string::npos) break;
                pos = c + 1;
            }
        } else {
            std::cerr << "unknown arg " << a << "\n";
            return 2;
        }
    }
    if (opt.planPath.empty() && opt.synthK <= 0) {
        std::cerr
            << "usage: joint_solver --plan plan.txt [--mode FAST|VERIFY] [--mesh F0|S0|S1|S2]\n"
               "       [--dt 0.02] [--eps-t 1e-4] [--threads N] [--max-order 15]\n"
               "       [--max-subset-tests N] [--out out.json] [--csv out.csv]\n"
               "       [--at t1,t2,...] [--t1-only] [--proxy-scan --proxy-dt 0.05]\n"
               "       [--synth-ring k,a [--synth-phase deg] [--synth-t t] [--synth-extra n]]\n"
               "       [--self-check] [--verbose]\n";
        return 2;
    }
    if (opt.meshName.empty()) opt.meshName = (opt.mode == "FAST") ? "F0" : "S0";
    if (opt.maxSubsetTests <= 0)  // FAST 只做发现/排序，预算收窄；VERIFY 给足
        opt.maxSubsetTests = (opt.mode == "FAST") ? 1000 : 4000;
    if (opt.maxOrder < 1) opt.maxOrder = 1;
    if (opt.maxOrder > MAXORDER) opt.maxOrder = MAXORDER;
    if (opt.planId.empty()) {
        std::string p = opt.planPath;
        size_t sl = p.find_last_of('/');
        if (sl != std::string::npos) p = p.substr(sl + 1);
        size_t dot = p.find_last_of('.');
        if (dot != std::string::npos) p = p.substr(0, dot);
        opt.planId = p;
    }
    omp_set_num_threads(opt.threads);
    Solver S;
    S.opt = opt;
    if (opt.synthK > 0) {
        // 合成环：每球中心放在目标轴周围的半径 a 圆环上（t* 时刻），
        // 只用于分类内核几何自检，不是物理可行方案（td=tf=0，无 UAV 运动学约束）。
        S.missiles.clear();
        for (int m = 0; m < 3; ++m) {
            Missile M;
            const char* nm[3] = {"M1", "M2", "M3"};
            const double st[3][3] = {{20000, 0, 2000}, {19000, 600, 2100}, {18000, -600, 1900}};
            M.name = nm[m];
            M.start = Vec3(st[m][0], st[m][1], st[m][2]);
            Vec3 d = S.aim - M.start;
            M.t_hit = d.norm() / S.VM;
            M.dir = d / d.norm();
            S.missiles.push_back(M);
        }
        const double t = opt.synthT;
        auto addCenter = [&](double cx, double cy, double cz) {
            Bomb b;
            b.uav = 0;
            b.idx = (int)S.bombs.size();
            b.td = 0.0;
            b.tf = 0.0;
            b.tdet = 0.0;
            b.Cdet = Vec3(cx, cy, cz + S.V_SINK * t);
            b.tend = S.T_EFF;
            S.bombs.push_back(b);
        };
        const double phase = opt.synthPhaseDeg * PI / 180.0;
        // 视线坐标系（design §4.1）：环平面垂直于 M1 视轴，避免环落在视轴方向上
        const Vec3 Oc(S.geom.O.x, S.geom.O.y, S.geom.O.z + 0.5 * S.geom.hT);
        const Vec3 V1 = S.missilePos(0, t);
        const Vec3 e = (Oc - V1).normalized();
        const Vec3 up(0, 0, 1);
        Vec3 e1 = Vec3(e.y * up.z - e.z * up.y, e.z * up.x - e.x * up.z, e.x * up.y - e.y * up.x);
        e1 = e1.normalized();
        Vec3 e2(e.y * e1.z - e.z * e1.y, e.z * e1.x - e.x * e1.z, e.x * e1.y - e.y * e1.x);
        auto ringCenterL = [&](int i, int k) {
            const double phi = 2.0 * PI * i / k + phase;
            const int L = std::max(1, opt.synthLayers);
            const double frac = (L == 1) ? 0.0 : (double)(i % L) / (double)(L - 1) - 0.5;
            const double depth = opt.synthDepth * frac;
            return Oc + e1 * (opt.synthA * std::cos(phi)) + e2 * (opt.synthA * std::sin(phi)) +
                   e * depth;
        };
        // 壳层构造：每个球贴着目标表面外法向偏移 d（用于高最小阶 kernel 测试）
        auto shellCenter = [&](int i, int k) {
            const double d = opt.synthShell;
            const int nTop = std::max(1, k / 5), nBot = std::max(1, k / 5);
            const int nSide = std::max(1, k - nTop - nBot);
            const double golden = 2.39996322972865332;
            if (i < nSide) {
                const int q = i;
                const int row = q / 3, col = q % 3;
                const double phi = 2.0 * PI * col / 3.0 + (row % 2 ? PI / 3.0 : 0.0) + phase;
                const double z = S.geom.hT * (row + 0.5) / std::max(1, (nSide + 2) / 3);
                (void)golden;
                const Vec3 P(S.geom.O.x + S.geom.rT * std::cos(phi),
                             S.geom.O.y + S.geom.rT * std::sin(phi), S.geom.O.z + z);
                const Vec3 nrm = (V1 - P).normalized();  // 沿视线前置的小遮挡盘
                return P + nrm * d;
            }
            const int q = i - nSide;
            const bool top = q < nTop;
            const int j = top ? q : q - nTop;
            const int nj = top ? nTop : nBot;
            const double rho = S.geom.rT * 0.55;
            const double phi = 2.0 * PI * j / nj + phase;
            const Vec3 P(S.geom.O.x + rho * std::cos(phi), S.geom.O.y + rho * std::sin(phi),
                         S.geom.O.z + (top ? S.geom.hT : 0.0));
            return P + (V1 - P).normalized() * d;
        };
        for (int i = 0; i < opt.synthK && i < MAXORDER; ++i) {
            const Vec3 C = (opt.synthShell > 0.0) ? shellCenter(i, opt.synthK)
                                                  : ringCenterL(i, opt.synthK);
            addCenter(C.x, C.y, C.z);
        }
        for (int q = 0; q < opt.synthExtra; ++q) {
            const Vec3 C = (opt.synthShell > 0.0) ? shellCenter(0, opt.synthK)
                                                  : ringCenterL(0, opt.synthK);
            addCenter(C.x, C.y, C.z);
        }
        while ((int)S.bombs.size() < MAXORDER) {  // 未用槽位：永久不活跃
            Bomb b;
            b.uav = 0;
            b.idx = (int)S.bombs.size();
            b.td = 0.0;
            b.tf = 0.0;
            b.tdet = 1e9;
            b.tend = 1e9 + S.T_EFF;
            b.Cdet = Vec3(0, 0, -1e9);
            S.bombs.push_back(b);
        }
        opt.planId = "synthetic_ring";
    } else if (!loadPlan(S, opt.planPath)) {
        return 2;
    }
    S.mesh = buildMesh(S.geom, specFor(opt.meshName));
    gVerbose = verbose;
    // --at / --synth-ring 模式 stdout 只输出 JSON：信息行改走 stderr，便于管道解析
    FILE* inf = (opt.atTimes.empty() && opt.synthK <= 0) ? stdout : stderr;
    fprintf(inf, "[plan] %d bombs, %d missiles, mesh %s = %d probes, %zu cells, "
                 "max_order=%d, max_subset_tests=%d\n",
            (int)S.bombs.size(), (int)S.missiles.size(), opt.meshName.c_str(), S.mesh.npts,
            S.mesh.cells.size(), opt.maxOrder, opt.maxSubsetTests);
    for (const auto& M : S.missiles)
        fprintf(inf, "  %s t_hit=%.9f\n", M.name.c_str(), M.t_hit);
    fflush(inf);

    auto t0 = std::chrono::steady_clock::now();
    const int nthreads = omp_get_max_threads();
    std::vector<Scratch> sc(nthreads);
    for (auto& s : sc) s.init(S.mesh.npts, (int)S.bombs.size());

    // ---- 索引回归自检（每次运行都做，结果写入 checks.index_guard_passed）----
    bool indexGuardPassed = false;
    if (opt.synthK <= 0) {
        std::vector<double> times = opt.atTimes;
        if (times.empty()) {
            for (int mi = 0; mi < (int)S.missiles.size(); ++mi) {
                const double th = S.missiles[mi].t_hit;
                for (int k = 1; k <= 9; ++k) times.push_back(th * k / 10.0);
                for (const Bomb& b : S.bombs) times.push_back(b.tdet + 0.5);
            }
        }
        SelfCheck chk;
        indexSelfCheck(S, sc[0], times, chk);
        indexGuardPassed = chk.ok();
        fprintf(inf,
                "[self-check] points=%lld subsets=%lld witnesses=%lld "
                "row_vs_Cs=%.3g act_vs_bomb=%.3g subset_margin=%.3g witness_map=%.3g -> %s\n",
                chk.points, chk.subsets, chk.witnesses, chk.row_vs_cs, chk.act_vs_bomb,
                chk.subset_margin, chk.witness_map, indexGuardPassed ? "PASS" : "FAIL");
        fflush(inf);
        if (opt.selfCheck && !indexGuardPassed) {
            std::cerr << "[self-check] FAILED: index guard mismatch (abort)\n";
            return 3;
        }
    }

    // ---- 合成环内核自检：kernel 标签 vs 暴力参考实现 ----
    if (opt.synthK > 0) {
        printf("{\n \"schema_version\": \"joint_occlusion.synth_ring.v1\",\n");
        printf(" \"k\": %d, \"radius\": %.9f, \"phase_deg\": %.9f, \"t\": %.9f, "
               "\"extra\": %d, \"shell\": %.9f, \"mesh\": \"%s\", \"space_points\": %d,\n",
               opt.synthK, opt.synthA, opt.synthPhaseDeg, opt.synthT, opt.synthExtra,
               opt.synthShell, opt.meshName.c_str(), S.mesh.npts);
        printf(" \"centers\": [");
        for (int i = 0; i < opt.synthK; ++i) {
            Vec3 C;
            if (S.cloudPos(S.bombs[i], opt.synthT, C))
                printf("%s[%.6f,%.6f,%.6f]", i ? "," : "", C.x, C.y, C.z);
            else
                printf("%snull", i ? "," : "");
        }
        printf("],\n");
        printf(" \"targets\": [\n");
        bool firstP = true;
        for (int mi = 0; mi < (int)S.missiles.size(); ++mi) {
            GenDetail d;
            Cls c = classifyAtGeneric(S, mi, opt.synthT, sc[0], &d);
            BruteRes b = bruteMinOrder(S, mi, opt.synthT, sc[0]);
            if (!firstP) printf(",\n");
            firstP = false;
            printf("  {\"target\": \"%s\", \"kernel_label\": %d, \"kernel_cls\": \"%s\", "
                   "\"brute_label\": %d, \"match\": %s, \"n_active\": %d, \"witness\": [",
                   S.missiles[mi].name.c_str(), c.label, labelName(c.label), b.label,
                   (c.label == b.label) ? "true" : "false", c.n_active);
            for (int q = 0; q < c.wsize; ++q) printf("%s%d", q ? "," : "", c.w[q]);
            printf("], \"brute_witness\": [");
            for (int q = 0; q < b.wsize; ++q) printf("%s%d", q ? "," : "", b.w[q]);
            printf("], \"q_full\": %s, \"q_witness\": %s, \"Q\": [",
                   jnum(d.q_full).c_str(), jnum(d.q_witness).c_str());
            for (int q = 1; q <= std::min(c.label, MAXORDER); ++q)
                printf("%s%s", q > 1 ? "," : "", jnum(d.Q[q]).c_str());
            printf("], \"subset_candidates\": {");
            bool first = true;
            for (int q = 2; q <= MAXORDER; ++q)
                if (d.cand[q] > 0) {
                    printf("%s\"%d\":%d", first ? "" : ",", q, d.cand[q]);
                    first = false;
                }
            printf("}, \"subset_tested\": {");
            first = true;
            for (int q = 2; q <= MAXORDER; ++q)
                if (d.tested[q] > 0) {
                    printf("%s\"%d\":%d", first ? "" : ",", q, d.tested[q]);
                    first = false;
                }
            printf("}, \"pruned_bnb\": %d, \"brute_tested\": %lld, \"reason\": \"%s\"}",
                   d.pruned, b.tested, d.reason);
        }
        printf("\n ]\n}\n");
        return 0;
    }

    // ---- 逐时刻真实分类诊断（--at）----
    if (!opt.atTimes.empty()) {
        printf("{\n \"schema_version\": \"joint_occlusion.at_probe.v1\",\n");
        printf(" \"plan_id\": \"%s\", \"mode\": \"%s\", \"mesh\": \"%s\", "
               "\"space_points\": %d, \"max_order\": %d,\n",
               opt.planId.c_str(), opt.mode.c_str(), opt.meshName.c_str(), S.mesh.npts,
               opt.maxOrder);
        printf(" \"probes\": [\n");
        bool firstP = true;
        for (int mi = 0; mi < (int)S.missiles.size(); ++mi) {
            for (size_t k = 0; k < opt.atTimes.size(); ++k) {
                const double t = opt.atTimes[k];
                GenDetail d;
                Cls c = classifyAtGeneric(S, mi, t, sc[0], &d);
                if (!firstP) printf(",\n");
                firstP = false;
                printf("  {\"target\": \"%s\", \"t\": %.9f, \"label\": %d, \"cls\": \"%s\", "
                       "\"minimal_order\": %d, \"n_active\": %d, \"active\": [",
                       S.missiles[mi].name.c_str(), t, c.label, labelName(c.label),
                       (c.label >= 1 && c.label <= MAXORDER) ? c.label : -1, c.n_active);
                for (size_t q = 0; q < d.active.size(); ++q)
                    printf("%s%d", q ? "," : "", d.active[q]);
                printf("], \"witness\": [");
                for (int q = 0; q < d.wsize; ++q)
                    printf("%s%d", q ? "," : "", d.witness[q]);
                printf("], \"q_full\": %s, \"q_witness\": %s, \"Q\": [",
                       jnum(d.q_full).c_str(), jnum(d.q_witness).c_str());
                for (int q = 1; q <= std::min(c.label, MAXORDER); ++q)
                    printf("%s%s", q > 1 ? "," : "", jnum(d.Q[q]).c_str());
                printf("], \"subset_candidates\": {");
                bool first = true;
                for (int q = 2; q <= MAXORDER; ++q)
                    if (d.cand[q] > 0) {
                        printf("%s\"%d\":%d", first ? "" : ",", q, d.cand[q]);
                        first = false;
                    }
                printf("}, \"subset_tested\": {");
                first = true;
                for (int q = 2; q <= MAXORDER; ++q)
                    if (d.tested[q] > 0) {
                        printf("%s\"%d\":%d", first ? "" : ",", q, d.tested[q]);
                        first = false;
                    }
                printf("}, \"pruned_bnb\": %d, \"low_margin_cells\": %d, "
                       "\"cells_refined\": %d, \"guard_status\": %d, "
                       "\"necessary\": [",
                       d.pruned, d.nlow, d.nrefined, d.guard_status);
                for (int q = 0; q < d.wsize; ++q)
                    printf("%s%d", q ? "," : "", d.necessary[q]);
                printf("], \"critical_probe\": [");
                for (int q = 0; q < d.wsize; ++q)
                    printf("%s%d", q ? "," : "", d.crit_probe[q]);
                printf("], \"low_q_max_proxy\": %s, \"low_mesh_cover\": %s, "
                       "\"reason\": \"%s\"}",
                       jnum(d.low_q_max).c_str(), d.low_mesh_cover ? "true" : "false",
                       d.reason);
            }
        }
        printf("\n ]\n}\n");
        return 0;
    }

    // ---- 通用阶次代理扫描（Q1..Q_max_order，不做 guard、不产生标签）----
    if (opt.proxyScan) {
        const int NMp = (int)S.missiles.size();
        std::vector<ProxyRes> pt(NMp);
        std::vector<std::string> names(NMp);
        const int perTime = std::max(100, opt.maxSubsetTests / 8);
        for (int mi = 0; mi < NMp; ++mi) {
            names[mi] = S.missiles[mi].name;
            const double th = S.missiles[mi].t_hit;
            const int nt = (int)std::floor(th / opt.proxyDt) + 1;
            std::vector<ProxyRes> ps(nt);
#pragma omp parallel for schedule(dynamic, 32)
            for (int k = 0; k < nt; ++k)
                proxyAt(S, mi, k * opt.proxyDt, sc[omp_get_thread_num()], ps[k], perTime);
            ProxyRes& o = pt[mi];
            o.reset();
            for (int k = 0; k < nt; ++k) {
                const ProxyRes& r = ps[k];
                if (r.na > o.na) o.na = r.na;
                o.qfull = std::max(o.qfull, r.qfull);
                o.budget_hit = o.budget_hit || r.budget_hit;
                for (int j = 1; j <= MAXORDER; ++j) {
                    o.cand[j] += r.cand[j];
                    o.tested[j] += r.tested[j];
                    if (r.Q[j] > o.Q[j]) {
                        o.Q[j] = r.Q[j];
                        o.wsize[j] = r.wsize[j];
                        for (int q = 0; q < r.wsize[j]; ++q) o.w[j][q] = r.w[j][q];
                    }
                    if (r.J[j] > o.J[j]) o.J[j] = r.J[j];
                }
            }
            std::cout << "[proxy " << names[mi] << "] Q1=" << fin(o.Q[1])
                      << " Q2=" << fin(o.Q[2]) << " Q3=" << fin(o.Q[3]);
            if (opt.maxOrder >= 4) std::cout << " Q4=" << fin(o.Q[4]);
            std::cout << " J2=" << fin(o.J[2]) << " J3=" << fin(o.J[3])
                      << " budget_hit=" << (o.budget_hit ? 1 : 0) << "\n";
        }
        double wall =
            std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        if (!opt.outJson.empty()) writeProxyJson(opt.outJson, S, pt, names, wall, nthreads);
        printf("[proxy TOTAL] wall=%.3f s threads=%d\n", wall, nthreads);
        return 0;
    }

    // ---- 单球解析窗口（T1 回归）----
    const int NB = (int)S.bombs.size(), NM = (int)S.missiles.size();
    std::vector<std::vector<Win>> wins((size_t)NB * NM);
    auto tw0 = std::chrono::steady_clock::now();
#pragma omp parallel for schedule(dynamic, 1)
    for (int bi = 0; bi < NB; ++bi)
        for (int mi = 0; mi < NM; ++mi)
            wins[(size_t)bi * NM + mi] = singleWindows(S, bi, mi, 5e-4, 1e-5);
    double t1Wall =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - tw0).count();

    std::vector<TargetResult> tr(NM);
    for (int mi = 0; mi < NM; ++mi) {
        tr[mi].name = S.missiles[mi].name;
        std::vector<Win> all;
        for (int bi = 0; bi < NB; ++bi)
            for (const Win& w : wins[(size_t)bi * NM + mi]) all.push_back(w);
        std::vector<Win> u = mergeWins(all);
        tr[mi].T1analytic = segLen(u);
        std::cout << "[T1] " << tr[mi].name << " analytic=" << tr[mi].T1analytic << " s ("
                  << u.size() << " segments)\n";
    }
    {
        double s = 0;
        for (auto& t : tr) s += t.T1analytic;
        std::cout << "[T1] TOTAL analytic = " << s << " s\n";
    }
    if (opt.t1Only) {
        for (auto& t : tr) {
            t.T[1] = t.T1analytic;
            t.Tdet = t.T1analytic;
            t.Tfull = t.T1analytic;
        }
        if (!opt.winsCsv.empty()) {
            FILE* f = fopen(opt.winsCsv.c_str(), "w");
            if (f) {
                fprintf(f, "bomb,uav,bomb_idx,missile,seg,s,e,duration\n");
                for (int bi = 0; bi < NB; ++bi)
                    for (int mi = 0; mi < NM; ++mi) {
                        int k = 0;
                        for (const Win& w : wins[(size_t)bi * NM + mi])
                            fprintf(f, "%d,%s,%d,%s,%d,%.9f,%.9f,%.9f\n", bi,
                                    S.uavs[S.bombs[bi].uav].id.c_str(), S.bombs[bi].idx,
                                    S.missiles[mi].name.c_str(), k++, w.s, w.e, w.e - w.s);
                    }
                fclose(f);
            }
        }
        double wall =
            std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        if (!opt.outJson.empty())
            writeJson(S, opt.outJson, tr, wall, t1Wall, S.mesh.npts, nthreads, false,
                      indexGuardPassed);
        if (!opt.outCsv.empty()) writeCsv(opt.outCsv, tr, S);
        printf("[T1-ONLY] wall=%.3f s threads=%d\n", wall, nthreads);
        return 0;
    }

    // ---- 时间扫描（逐 probe 通用分类 + 端点二分 + 每阶区间）----
    for (int mi = 0; mi < NM; ++mi) {
        auto ts = std::chrono::steady_clock::now();
        std::vector<double> T = buildProbeTimes(S, mi, opt);
        std::vector<Cls> R(T.size());
        std::vector<char> done(T.size(), 0);
        std::vector<int> todo(T.size());
        for (int k = 0; k < (int)T.size(); ++k) todo[k] = k;
        for (auto& s : sc) {
            s.n_point_evals = s.n_single = 0;
            s.n_subset_tests = s.n_subset_cand = s.n_subset_pruned = 0;
            s.n_budget_hits = s.n_unresolved = s.n_incons = 0;
            for (int j = 0; j <= MAXORDER; ++j)
                s.n_subset_tests_by_order[j] = s.n_subset_cand_by_order[j] = 0;
            s.n_cells_refined = s.n_low_margin = s.n_classify = 0;
        }
        evalTodo(S, mi, T, R, done, todo, sc);
        refineTimes(S, mi, opt, T, R, done, todo, sc);
        std::vector<Seg> segs;
        for (int k = 0; k + 1 < (int)T.size(); ++k)
            splitSeg(S, mi, T[k], T[k + 1], R[k].label, R[k + 1].label, 0, segs, sc[0],
                     opt.epsT);
        for (int k = 1; k <= MAXORDER; ++k) {
            tr[mi].wins[k] = mergeSegs(segs, k, opt.epsT);
            tr[mi].T[k] = segLen(tr[mi].wins[k]);
        }
        tr[mi].rincons = mergeSegs(segs, L_INCONS, opt.epsT);
        tr[mi].runres = mergeSegs(segs, L_UNRESOLVED, opt.epsT);
        tr[mi].full = mergeAllSegs(segs, opt.epsT);
        tr[mi].Tincons = segLen(tr[mi].rincons);
        tr[mi].Tunres = segLen(tr[mi].runres);
        tr[mi].Tfull = segLen(tr[mi].full);
        {
            double tk = 0.0;
            for (int k = 1; k <= MAXORDER; ++k) tk += tr[mi].T[k];
            tr[mi].Tdet = tk;
        }
        tr[mi].probes = (long long)T.size();
        {
            const int n = (int)T.size();
            const double GAP = 0.1;
            std::vector<char> interior(n, 0);
            double last = -1e9;
            for (int k = 0; k < n; ++k) {
                if (R[k].label != 0) last = T[k];
                else if (T[k] - last > GAP) interior[k] = 1;
            }
            last = 1e9;
            for (int k = n - 1; k >= 0; --k) {
                if (R[k].label != 0) last = T[k];
                else if (last - T[k] <= GAP) interior[k] = 0;
            }
            for (int k = 0; k < n; ++k) {
                if (R[k].n_active >= 0 && R[k].n_active <= MAXB) ++tr[mi].active_hist[R[k].n_active];
                if (R[k].label == 0) {
                    ++tr[mi].n_incomplete_probes;
                    if (R[k].q > tr[mi].max_q_incomplete) tr[mi].max_q_incomplete = R[k].q;
                    if (interior[k] && R[k].q > tr[mi].max_q_incomplete_interior)
                        tr[mi].max_q_incomplete_interior = R[k].q;
                } else if (R[k].label == L_INCONS) {
                    ++tr[mi].n_incons_probes;
                } else if (R[k].label == L_UNRESOLVED) {
                    ++tr[mi].n_unresolved_probes;
                } else if (R[k].label >= 1 && R[k].label <= MAXORDER) {
                    ++tr[mi].n_order_probes[R[k].label];
                }
            }
        }
        sumScratch(sc, tr[mi]);
        tr[mi].wall =
            std::chrono::duration<double>(std::chrono::steady_clock::now() - ts).count();
        // 每阶代表 witness：最长区间中点重分类（完整诊断）
        for (int k = 1; k <= MAXORDER; ++k) {
            if (tr[mi].wins[k].empty()) continue;
            size_t best = 0;
            for (size_t q = 1; q < tr[mi].wins[k].size(); ++q)
                if (tr[mi].wins[k][q].e - tr[mi].wins[k][q].s >
                    tr[mi].wins[k][best].e - tr[mi].wins[k][best].s)
                    best = q;
            WitnessRec W;
            W.win = tr[mi].wins[k][best];
            W.t = 0.5 * (W.win.s + W.win.e);
            Cls cc = classifyAtGeneric(S, mi, W.t, sc[0], &W.det);
            if (cc.label == k) tr[mi].wit[k].push_back(W);
        }
        std::cout << "[" << tr[mi].name << "]";
        for (int k = 1; k <= MAXORDER; ++k)
            std::cout << " T" << k << "=" << tr[mi].T[k];
        std::cout << " T_incons=" << tr[mi].Tincons << " T_unres=" << tr[mi].Tunres
                  << " T_full=" << tr[mi].Tfull << " T_full_det=" << tr[mi].Tdet
                  << " probes=" << tr[mi].probes << " subset_tests=" << tr[mi].subset_tests
                  << " cand=" << tr[mi].subset_cand << " pruned=" << tr[mi].subset_pruned
                  << " budget_hits=" << tr[mi].budget_hits
                  << " cells_ref=" << tr[mi].cells_refined << " wall=" << tr[mi].wall
                  << "s\n";
    }
    double wall = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    bool complete = true;
    double T[MAXORDER + 1] = {};
    double Tic = 0, Tun = 0, Tf = 0, Tdet = 0;
    for (auto& t : tr) {
        for (int k = 1; k <= MAXORDER; ++k) T[k] += t.T[k];
        Tic += t.Tincons;
        Tun += t.Tunres;
        Tf += t.Tfull;
        Tdet += t.Tdet;
        if (t.Tunres > 0.0) complete = false;
    }
    if (!opt.outJson.empty())
        writeJson(S, opt.outJson, tr, wall, t1Wall, S.mesh.npts, nthreads, complete,
                  indexGuardPassed);
    if (!opt.outCsv.empty()) writeCsv(opt.outCsv, tr, S);
    printf("[TOTAL]");
    for (int k = 1; k <= MAXORDER; ++k) printf(" T%d=%.6f", k, T[k]);
    printf(" T_incons=%.6f T_unresolved=%.6f T_full_determinate=%.6f T_full=%.6f\n", Tic,
           Tun, Tdet, Tf);
    double sumk = 0;
    for (int k = 1; k <= MAXORDER; ++k) sumk += T[k];
    double Tge4c = 0.0;
    for (int k = 4; k <= MAXORDER; ++k) Tge4c += T[k];
    printf("[TOTAL] decomposition_diff=%.3g determinate_diff=%.3g legacy_T_ge4=%.6f "
           "wall=%.3f s (t1=%.3f s) threads=%d\n",
           Tf - (sumk + Tic), Tdet - sumk, Tge4c, wall, t1Wall, nthreads);
    return 0;
}
