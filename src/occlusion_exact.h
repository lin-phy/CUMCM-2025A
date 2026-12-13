#pragma once
// ===========================================================================
// 精确遮蔽判定内核：圆盘 D ⊆ 阴影锥 K（充要条件）
//
// 路线：圆锥截线 / 二次型-信赖域（plan_充要条件推导_圆锥截线路线.md 第 2–6 节）。
// 数学内容（与旧 diskInCone 的差别）：
//   K = S ∪ (K_ang ∩ K_dep)                     （命题 2.1，球内点豁免不可删）
//   K_ang ∩ {z=Pc.z} = { F(s,t) ≥ 0 且 ℓ(s) ≥ 0 }（第 3 节；F = (x·w)^2 - κ²|x|²）
//   K_dep ∩ {z=Pc.z} = { G(s,t) ≥ 0 }            （第 4 节；G = x·(x-w)，a=(M+C)/2 的圆外）
//   于是（本内核使用的等价形式，全部为"圆盘上二次式最小值"问题）：
//     D ∩ S = ∅  :  D ⊆ K ⟺ min_D F ≥ 0 ∧ min_D ℓ ≥ 0 ∧ min_D G ≥ 0
//     D ⊆ S      :  true
//     D 与 S 相交且 D ⊄ S（透镜/相切）：
//        D ⊆ K ⟺ [∂D∩{B≥0} 上 F,ℓ,G 均 ≥ 0] ∧ [∂Σ∩D 上 F,ℓ,G 均 ≥ 0]
//        其中 B(X)=|X-C|²-R²，Σ = 球在盘平面内的截面圆盘。
//        依据：E = D∖Σ 满足 E ⊆ conv(∂E)，∂E ⊆ (∂D∩{B≥0}) ∪ (∂Σ∩D)，而
//        K_ang∩K_dep 是凸集 ⟹ 两端弧上的逐点检验既充分又必要（相切等零测度并列点除外）。
//     c ≤ R      :  true（M 在闭球内，任何线段起点即已相交）
//   绝不使用"圆盘与球有交点即 true"的旧早退。
//
// 数值要点：
//   * κ = √((c-R)(c+R))，不用 c²-R² 的相减形式；
//   * 全程无 asin/acos 用于角度比较，避免小角消去；
//   * 圆上二次式最小值 = 半角代换 tan(θ/2) 的四次方程实根 + θ=π 候选 + 区间端点；
//     四次方程用闭式（预解三次 + 牛顿抛光），并提供 48 点网格 + 牛顿的安全网模式；
//   * 所有判定量都是"圆盘上的最小值"，带相对容差 1e-13（仅吸收舍入，不改变布尔语义）。
//
// 接口与旧 occlusion.h 同构：diskInCone(...) 直接替换；另有诊断量变体与
// verify 变体（安全网模式，用于回归自检）。同时保留 segmentHitsSphere /
// diskSampled / occlusionInterval 三个原语（实现与原文件逐行一致）。
// ===========================================================================

#include <functional>
#include "vec3.h"

namespace occlx {

// 判定分支（诊断用）
enum OcclBranch {
    OC_M_IN_BALL = 0,     // c ≤ R：视点在闭球内/球面
    OC_DISK_IN_BALL = 1,  // 圆盘整体在闭球内（d_max ≤ R）
    OC_DISJOINT = 2,      // 圆盘与闭球不相交（d_min > R）：圆锥截线 + 深度圆
    OC_PARTIAL = 3,       // 相切或部分相交：球内弧遮罩 / 透镜分支
    OC_POINT_DEGEN = 4    // R ≤ 0 或 r = 0 的点/射线退化
};

struct Diag {
    bool        occluded   = false;
    int         branch     = OC_DISJOINT;
    int         safety_grid = 0;      // >0 表示启用了网格安全网（自检模式）
    // 几何量
    double c = 0.0, kappa = 0.0, H = 0.0, wn = 0.0, sigma = 0.0;
    double dmin = 0.0, dmax = 0.0;    // 球心到圆盘的最近/最远距离
    double dz = 0.0, lS = 0.0, rhoS = 0.0;  // 盘平面内：球心相对盘平面的高差 / 水平偏距 / 截面半径
    // 主判定量（圆盘上的最小值）
    double Fmin = 0.0;                // min_D (x·w)² - κ²|x|²      （角度区域）
    double Farg = 0.0;                // 取到 Fmin 的圆周角
    double ellmin = 0.0;              // min_D (x·w)               （前向性）
    double Gmin = 0.0;                // min_D |X-a|² - c²/4        （深度圆外）
    // 透镜分支两端弧上的最小值（未使用该分支时为 0）
    double arc1_lo = 0.0, arc1_len = 0.0, arc2_lo = 0.0, arc2_len = 0.0;
    double Fmin_arc1 = 0.0, ellmin_arc1 = 0.0, Gmin_arc1 = 0.0;
    double Fmin_arc2 = 0.0, ellmin_arc2 = 0.0, Gmin_arc2 = 0.0;
    bool   Fmin_center_only = false;   // true: Fmin 记录的是盘心值（快速拒绝路径的上界）
    int    n_roots = 0;               // 四次方程实根个数（诊断/自检）
    int    n_arcs  = 0;               // 有效弧段数（透镜分支）
    // 与旧判据对照用的角度量（仅诊断）
    double alpha = 0.0;               // asin(R/c)
};

// 判定容差（相对量级，默认 1e-13；置 0 则为纯符号判定）
void setTolerance(double rel);
double getTolerance();

} // namespace occlx

// ---------------------------------------------------------------------------
// 生产入口（与旧 diskInCone 同构，直接替换）
// ---------------------------------------------------------------------------
bool diskInCone(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r);

// 诊断量变体：返回布尔，同时填充 diag（含分支与各最小值余量）
bool diskInConeDiag(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r,
                    occlx::Diag& diag);

// 自检变体：在四次求根之外叠加 48 点网格 + 牛顿安全网（成本高，仅用于回归自检）
bool diskInConeVerify(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r,
                      occlx::Diag* diag = nullptr);

// ---------------------------------------------------------------------------
// 以下三个原语与旧 occlusion.{h,cpp} 逐行一致（求解器验证通道依赖）
// ---------------------------------------------------------------------------
// 线段 M->X 与球 S(C,R) 相交（含端点；视点在球内时恒真）
bool segmentHitsSphere(const Vec3& M, const Vec3& X, const Vec3& C, double R);

// 采样判定：圆盘圆周 n_rays 个均匀点处射线全部与球相交
bool diskSampled(const Vec3& M, const Vec3& C, double R, const Vec3& Pc, double r, int n_rays);

// 遮蔽区间：dt 网格扫描 + 起/终点二分定界（口径与原实现一致）
struct OcclusionInterval {
    double start = 0.0, end = 0.0, duration = 0.0;
    int n_segments = 0;
    int n_true = 0;
};
OcclusionInterval occlusionInterval(const std::function<bool(double)>& fn,
                                    double t0, double t1, double dt, double eps);
