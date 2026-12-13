#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate all 7 publication-grade manuscript figures from repository data and solver outputs.

Outputs PNG (300 dpi) and PDF by default; pass ``--formats png,pdf,tif,eps`` to also export
600 dpi LZW TIFF and EPS files suitable for journal submission.

Palette: white background, soft low-saturation fills, medium-saturation academic lines
(Blue / Warm Orange / Muted Teal / Muted Purple), black 4-sided frames, and
hatch/linestyle/marker redundancy for grayscale print legibility.
Typography: Noto Serif CJK SC + Liberation Serif + STIX math (falls back cleanly to
available system serif fonts if CJK fonts are absent).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Ellipse, FancyArrowPatch, Patch, Rectangle
from matplotlib.ticker import MaxNLocator

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

OUT_BASE = REPO_ROOT / "build" / "figures"
FONT_CACHE_DIR = REPO_ROOT / "build" / "fonts"
SELECTED_FORMATS: tuple[str, ...] = ("png", "pdf")

# Soft Academic Palette (white ground, black frames, muted color accents)
INK = "#111111"
DARK = "#333940"
MID = "#5C646D"
GRAY = "#8E96A0"
LIGHT = "#DDE2E8"
VLIGHT = "#F2F4F7"
WHITE = "#FFFFFF"

BLUE = "#2B5B84"         # Academic steel blue
BLUE_FILL = "#DCE7F2"    # Soft pale blue fill
BLUE_VLIGHT = "#EFF5FA"  # Very pale ice blue

ORANGE = "#C46A38"       # Muted warm terracotta / orange
ORANGE_FILL = "#F5E2D6"  # Very pale warm apricot fill

TEAL = "#347A71"         # Muted teal
TEAL_FILL = "#DDF0ED"    # Very pale mint teal fill

PURPLE = "#6A5B85"       # Muted slate purple
PURPLE_FILL = "#EAE6F2"  # Very pale lavender gray fill


def _init_fonts() -> str:
    FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    reg_otf = FONT_CACHE_DIR / "NotoSerifCJKsc-Regular.otf"
    bold_otf = FONT_CACHE_DIR / "NotoSerifCJKsc-Bold.otf"
    ttc_reg = Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc")
    ttc_bold = Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc")
    try:
        from fontTools.ttLib import TTCollection
        if not reg_otf.exists() and ttc_reg.exists():
            TTCollection(str(ttc_reg)).fonts[2].save(str(reg_otf))
        if not bold_otf.exists() and ttc_bold.exists():
            TTCollection(str(ttc_bold)).fonts[2].save(str(bold_otf))
    except Exception:
        pass

    for fp in (
        str(reg_otf),
        str(bold_otf),
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
    ):
        if os.path.exists(fp):
            font_manager.fontManager.addfont(fp)
    return "Noto Serif CJK SC"


ZH_SONGTI = _init_fonts()


def setup_style(base_size: float = 8.4) -> None:
    mpl.rcParams.update({
        "font.family": "serif",
        "font.serif": [ZH_SONGTI, "Liberation Serif", "DejaVu Serif"],
        "mathtext.fontset": "stix",
        "axes.unicode_minus": False,
        "font.size": base_size,
        "axes.titlesize": base_size + 0.4,
        "axes.labelsize": base_size,
        "xtick.labelsize": base_size - 0.6,
        "ytick.labelsize": base_size - 0.6,
        "legend.fontsize": base_size - 0.6,
        "axes.edgecolor": INK,
        "axes.linewidth": 0.75,
        "axes.labelcolor": INK,
        "xtick.color": INK,
        "ytick.color": INK,
        "xtick.direction": "in",
        "ytick.direction": "in",
        "xtick.top": True,
        "ytick.right": True,
        "xtick.major.width": 0.65,
        "ytick.major.width": 0.65,
        "xtick.major.size": 2.8,
        "ytick.major.size": 2.8,
        "text.color": INK,
        "figure.facecolor": WHITE,
        "axes.facecolor": WHITE,
        "savefig.facecolor": WHITE,
        "savefig.edgecolor": WHITE,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "hatch.linewidth": 0.55,
    })


def apply_times_ticks(ax, x: bool = True, y: bool = True) -> None:
    if x:
        for lbl in ax.get_xticklabels():
            lbl.set_fontfamily("Liberation Serif")
    if y:
        for lbl in ax.get_yticklabels():
            lbl.set_fontfamily("Liberation Serif")


def save_all(fig, stem: str) -> None:
    OUT_BASE.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    pdf_path = OUT_BASE / f"{stem}.pdf"
    if "png" in SELECTED_FORMATS:
        fig.savefig(OUT_BASE / f"{stem}.png", dpi=300, bbox_inches="tight", pad_inches=0.03)
        saved.append("PNG")
    if "pdf" in SELECTED_FORMATS or "eps" in SELECTED_FORMATS:
        fig.savefig(pdf_path, bbox_inches="tight", pad_inches=0.03)
        if "pdf" in SELECTED_FORMATS:
            saved.append("PDF")
    if "tif" in SELECTED_FORMATS:
        from PIL import Image
        tmp_hi = OUT_BASE / f"_{stem}_600.png"
        fig.savefig(tmp_hi, dpi=600, bbox_inches="tight", pad_inches=0.03)
        with Image.open(tmp_hi) as im:
            im.convert("RGB").save(
                OUT_BASE / f"{stem}.tif", format="TIFF", compression="tiff_lzw", dpi=(600, 600)
            )
        tmp_hi.unlink(missing_ok=True)
        saved.append("600dpi TIF")
    if "eps" in SELECTED_FORMATS:
        eps_path = OUT_BASE / f"{stem}.eps"
        if shutil.which("pdftops"):
            subprocess.run(["pdftops", "-eps", str(pdf_path), str(eps_path)], check=True)
        else:
            fig.savefig(eps_path, format="eps", bbox_inches="tight", pad_inches=0.03)
        saved.append("EPS")
        if "pdf" not in SELECTED_FORMATS:
            pdf_path.unlink(missing_ok=True)
    plt.close(fig)
    print(f"[OK] {stem}: {' + '.join(saved)}")


# ============================================================================
# Fig 1: Problem Geometry & 40D Decision Variable Block Structure (5.85 x 2.72 in)
# ============================================================================
def make_fig1() -> None:
    setup_style(8.4)
    cfg = json.loads((REPO_ROOT / "configs" / "problem_params.json").read_text(encoding="utf-8"))
    m1_start = cfg["missiles"][0]["start_m"]
    tgt_bot = cfg["target"]["center_m"]
    # Representative viewing distance from cloud to target (~17.3 km along M1 trajectory)
    D_CT = math.dist(m1_start, tgt_bot) - 2800.0

    fig = plt.figure(figsize=(5.85, 2.72))
    axa = fig.add_axes([0.01, 0.04, 0.49, 0.86])
    axb = fig.add_axes([0.53, 0.04, 0.46, 0.86])

    # --- Panel (a): Soft academic geometry schematic ---
    axa.set_xlim(-3, 103)
    axa.set_ylim(-35, 44)
    axa.set_aspect("equal", adjustable="box")
    axa.axis("off")
    axa.set_title("(a) 有限圆柱目标遮蔽几何关系", fontsize=8.6, fontweight="bold", pad=2)

    Mx, My = 9.0, 19.0
    Cx, Cy = 44.0, 9.0
    Rc = 10.0
    Tx, Ty = 83.0, -3.5

    dx, dy = Cx - Mx, Cy - My
    dist = math.hypot(dx, dy)
    ang = math.atan2(dy, dx)
    alpha = math.asin(Rc / dist)
    cone_len = 86.0
    p_top = (Mx + cone_len * math.cos(ang + alpha), My + cone_len * math.sin(ang + alpha))
    p_bot = (Mx + cone_len * math.cos(ang - alpha), My + cone_len * math.sin(ang - alpha))

    axa.add_patch(plt.Polygon([(Mx, My), p_top, p_bot], closed=True,
                              facecolor=BLUE_VLIGHT, edgecolor="none", zorder=1))
    axa.plot([Mx, p_top[0]], [My, p_top[1]], color=BLUE, lw=0.75, ls="--", zorder=2)
    axa.plot([Mx, p_bot[0]], [My, p_bot[1]], color=BLUE, lw=0.75, ls="--", zorder=2)
    axa.plot([Mx, Tx], [My, Ty], color=DARK, lw=0.85, ls="-.", zorder=3)

    mid_x, mid_y = (Mx + Cx) / 2, (My + Cy) / 2
    axa.add_patch(Circle((mid_x, mid_y), dist / 2, facecolor="none",
                         edgecolor=PURPLE, lw=0.85, ls=":", zorder=2))
    axa.text(mid_x - 2.0, mid_y + dist / 2 + 3.0, r"直径球 $G_D=0$",
             fontsize=7.5, color=PURPLE, ha="center", va="bottom")

    axa.add_patch(Circle((Cx, Cy), Rc, facecolor=ORANGE_FILL, edgecolor=ORANGE,
                         lw=1.05, hatch="///", zorder=4))
    axa.plot(Cx, Cy, "o", color=INK, ms=2.6, zorder=5)
    axa.text(Cx + 4.5, Cy + Rc + 3.6, r"烟幕球 $S=\bar{B}(\mathbf{C},R)$" + "\n" + r"$R=10\ \mathrm{m}$",
             fontsize=7.6, ha="center", va="bottom", color=INK, linespacing=1.18)

    axa.add_patch(FancyArrowPatch((Cx, Cy - Rc - 0.8), (Cx, Cy - Rc - 12.0),
                                  arrowstyle="-|>", mutation_scale=8.2, lw=0.9, color=ORANGE, zorder=5))
    axa.text(Cx + 2.2, Cy - Rc - 6.8, r"下沉 $3\ \mathrm{m/s}$" + "\n" + r"有效 $20\ \mathrm{s}$",
             fontsize=7.3, ha="left", va="center", color=DARK, linespacing=1.18)

    axa.plot(Mx, My, "s", color=BLUE, mec=INK, mew=0.6, ms=4.8, zorder=6)
    axa.text(Mx - 4.0, My + 4.2, r"导弹视点 $\mathbf{M}_m(t)$" + "\n" + r"$300\ \mathrm{m/s}$",
             fontsize=7.6, ha="left", va="bottom", color=INK, linespacing=1.18)

    cyl_w, cyl_h = 10.5, 15.0
    axa.add_patch(Rectangle((Tx - cyl_w / 2, Ty - cyl_h / 2), cyl_w, cyl_h,
                            facecolor=BLUE_FILL, edgecolor=BLUE, lw=0.95, hatch="...", zorder=5))
    axa.add_patch(Ellipse((Tx, Ty + cyl_h / 2), cyl_w, 3.2, facecolor=BLUE_FILL, edgecolor=BLUE, lw=0.9, zorder=6))
    axa.add_patch(Ellipse((Tx, Ty - cyl_h / 2), cyl_w, 3.2, facecolor=WHITE, edgecolor=BLUE, lw=0.8, ls="--", zorder=4))
    axa.text(Tx, Ty + cyl_h / 2 + 4.0, r"有限圆柱目标 $T$" + "\n" + r"$r_T=7\ \mathrm{m},\ h_T=10\ \mathrm{m}$",
             fontsize=7.5, ha="center", va="bottom", color=INK, linespacing=1.18)
    axa.text(Tx, Ty - cyl_h / 2 - 3.4, r"$D_0,D_1\subseteq K$",
             fontsize=7.5, ha="center", va="top", color=BLUE)

    axa.annotate("", xy=(Tx - 5.5, -27.2), xytext=(Mx, -27.2),
                 arrowprops=dict(arrowstyle="<->", lw=0.72, color=MID))
    axa.text((Mx + Tx - 5.5) / 2, -29.6,
             f"视距示意压缩（代表时刻 $\\Delta s\\approx{D_CT/1000:.1f}\\ \\mathrm{{km}}$）",
             fontsize=7.2, ha="center", va="top", color=MID)

    # --- Panel (b): 40D decision variable block matrix ---
    axb.set_xlim(0, 100)
    axb.set_ylim(0, 100)
    axb.axis("off")
    axb.set_title("(b) 40 维决策变量分块结构", fontsize=8.6, fontweight="bold", pad=2)

    axb.add_patch(Rectangle((12.0, 84.0), 27.6, 9.2, facecolor=BLUE_FILL, edgecolor=BLUE, lw=0.8))
    axb.text(25.8, 88.6, r"平台共享 ($10$ 维)", ha="center", va="center", fontsize=7.2, fontweight="bold", color=INK)
    axb.add_patch(Rectangle((41.4, 84.0), 57.2, 9.2, facecolor=TEAL_FILL, edgecolor=TEAL, lw=0.8))
    axb.text(70.0, 88.6, r"逐弹投放与延时 ($30$ 维)", ha="center", va="center", fontsize=7.3, fontweight="bold", color=INK)

    cols = [
        (12.0, 13.4, r"$\theta_i$", True),
        (26.2, 13.4, r"$v_i$", True),
        (41.4, 9.0, r"$t_{d,1}$", False), (50.8, 9.0, r"$t_{f,1}$", False),
        (60.8, 9.0, r"$t_{d,2}$", False), (70.2, 9.0, r"$t_{f,2}$", False),
        (80.2, 9.0, r"$t_{d,3}$", False), (89.6, 9.0, r"$t_{f,3}$", False),
    ]
    for cx, cw, lbl, is_plat in cols:
        axb.text(cx + cw / 2, 78.8, lbl, ha="center", va="center", fontsize=7.8,
                 color=(BLUE if is_plat else TEAL))

    row_ys = [65.5, 53.5, 41.5, 29.5, 17.5]
    for r_idx, ry in enumerate(row_ys, start=1):
        axb.text(5.8, ry + 4.6, rf"$\mathrm{{FY}}_{r_idx}$", ha="center", va="center", fontsize=8.1, fontweight="bold")
        for cx, cw, lbl, is_plat in cols:
            fc = BLUE_VLIGHT if is_plat else WHITE
            ec = BLUE if is_plat else DARK
            axb.add_patch(Rectangle((cx, ry), cw, 9.2, facecolor=fc, edgecolor=ec, lw=0.6))
            sym = lbl.replace("i", str(r_idx)) if is_plat else (r"$t_d$" if "d" in lbl else r"$t_f$")
            axb.text(cx + cw / 2, ry + 4.6, sym, ha="center", va="center", fontsize=7.6, color=INK)

    axb.plot([12.0, 98.6], [13.2, 13.2], color=DARK, lw=0.65)
    axb.text(55.3, 8.8, r"总维度：$5\times(2 + 3\times 2) = 40$ 维", ha="center", va="center", fontsize=7.6, fontweight="bold")
    axb.text(55.3, 3.0, r"硬约束：$70 \leq v_i \leq 140\ \mathrm{m/s},\ \Delta t_d \geq 1\ \mathrm{s},\ t_f \geq 0$",
             ha="center", va="center", fontsize=7.3, color=DARK)

    save_all(fig, "Fig1_geometry_structure")


# ============================================================================
# Fig 2: Single-Sphere Analytic Kernel Verification (5.50 x 2.38 in)
# ============================================================================
def make_fig2() -> None:
    setup_style(8.4)
    cfg = json.loads((REPO_ROOT / "configs" / "problem_params.json").read_text(encoding="utf-8"))
    M0 = np.array(cfg["missiles"][0]["start_m"], dtype=float)
    aim = np.array(cfg["aim_point_m"], dtype=float)
    Mdir = (aim - M0) / np.linalg.norm(aim - M0)
    FY1 = np.array(cfg["platforms"][0]["start_m"], dtype=float)
    g = float(cfg["gravity_mps2"])
    R_cloud = float(cfg["cloud_radius_m"])
    v_sink = float(cfg["cloud_sink_speed_mps"])
    t_eff = float(cfg["cloud_effective_s"])
    r_T = float(cfg["target"]["radius_m"])
    h_T = float(cfg["target"]["height_m"])
    T_bot = np.array(cfg["target"]["center_m"], dtype=float)
    T_mid = T_bot + np.array([0.0, 0.0, h_T / 2.0])

    th = math.radians(8.51)
    v_uav = 80.0
    vel = np.array([v_uav * math.cos(th), v_uav * math.sin(th), 0.0])
    angles = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)
    rim_pts = np.array(
        [[T_bot[0] + r_T * math.cos(a), T_bot[1] + r_T * math.sin(a), T_bot[2] + z]
         for z in (0.0, h_T) for a in angles],
        dtype=float,
    )

    def _is_occluded(t_val: float, C_det: np.ndarray, t_det: float) -> bool:
        M = M0 + 300.0 * t_val * Mdir
        C = C_det + np.array([0.0, 0.0, -v_sink * (t_val - t_det)])
        w = C - M
        c2 = float(np.dot(w, w))
        if c2 <= R_cloud * R_cloud:
            return True
        kap2 = c2 - R_cloud * R_cloud
        X = rim_pts - M[None, :]
        xw = X @ w
        if np.any(xw < 0.0):
            return False
        x2 = np.sum(X * X, axis=1)
        return bool(np.all((xw * xw >= kap2 * x2) & (x2 >= xw)))

    def _eval_dur(td_val: float, tf_val: float, dt: float = 0.02, bisect: bool = False) -> float:
        t_det = td_val + tf_val
        C_det = FY1 + vel * t_det + np.array([0.0, 0.0, -0.5 * g * tf_val * tf_val])
        ts = np.arange(t_det, t_det + t_eff + 1e-9, dt)
        M = M0 + 300.0 * ts[:, None] * Mdir[None, :]
        C = C_det + np.array([0.0, 0.0, -v_sink])[None, :] * (ts - t_det)[:, None]
        w = C - M
        c2 = np.sum(w * w, axis=1)
        X_c = T_mid - M
        xw_c = np.sum(X_c * w, axis=1)
        x2_c = np.sum(X_c * X_c, axis=1)
        cand = (xw_c > 0.0) & (xw_c * xw_c >= (c2 - (R_cloud + 15.0) ** 2) * x2_c)
        idx = np.nonzero(cand)[0]
        if idx.size == 0:
            return 0.0
        M_c, w_c, c2_c = M[idx], w[idx], c2[idx]
        kap2 = np.maximum(0.0, c2_c - R_cloud * R_cloud)
        X = rim_pts[None, :, :] - M_c[:, None, :]
        xw = np.sum(X * w_c[:, None, :], axis=2)
        x2 = np.sum(X * X, axis=2)
        ok = np.all((xw >= 0.0) & (xw * xw >= kap2[:, None] * x2) & (x2 >= xw), axis=1)
        hit = idx[ok]
        if hit.size == 0:
            return 0.0
        if not bisect:
            return float(hit.size) * dt
        # Refine interval endpoints with bisection
        lo_i, hi_i = int(hit[0]), int(hit[-1])
        t_lo = float(ts[lo_i])
        if lo_i > 0:
            a, b = float(ts[lo_i - 1]), t_lo
            for _ in range(30):
                mid = 0.5 * (a + b)
                if _is_occluded(mid, C_det, t_det):
                    b = mid
                else:
                    a = mid
            t_lo = 0.5 * (a + b)
        t_hi = float(ts[hi_i])
        if hi_i + 1 < ts.size:
            a, b = t_hi, float(ts[hi_i + 1])
            for _ in range(30):
                mid = 0.5 * (a + b)
                if _is_occluded(mid, C_det, t_det):
                    a = mid
                else:
                    b = mid
            t_hi = 0.5 * (a + b)
        return max(0.0, t_hi - t_lo)

    td = np.unique(np.concatenate([np.linspace(0.0, 0.30, 31), np.linspace(0.30, 3.00, 55)]))
    tf = np.unique(np.concatenate([np.linspace(0.0, 0.80, 21), np.linspace(0.80, 1.20, 41)]))
    Z = np.zeros((tf.size, td.size), dtype=float)
    for j, td_val in enumerate(td):
        for i, tf_val in enumerate(tf):
            Z[i, j] = _eval_dur(float(td_val), float(tf_val), dt=0.02, bisect=False)
    td_s, tf_s = 0.0, 1.01
    dur = _eval_dur(td_s, tf_s, dt=0.005, bisect=True)

    # Soft, bright, monotonic academic blue-teal colormap (no harsh dark patches)
    cmap_soft = mpl.colors.LinearSegmentedColormap.from_list(
        "soft_academic_blue",
        [(0.0, "#FFFFFF"), (0.28, "#ECF3F9"), (0.60, "#C7DCF0"), (0.85, "#8AB3D8"), (1.0, "#4F83B3")]
    )

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(5.50, 2.38),
        gridspec_kw={"width_ratios": [1.0, 1.0], "wspace": 0.34}
    )

    levels_a = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 4.65]
    cf1 = ax1.contourf(td, tf, Z, levels=levels_a, cmap=cmap_soft)
    cs1 = ax1.contour(td, tf, Z, levels=[1.0, 2.0, 3.0, 4.0], colors=DARK, linewidths=0.65)
    ax1.clabel(cs1, fmt="%.1f", fontsize=7.1, inline=True, inline_spacing=3, colors=INK)
    ax1.add_patch(Rectangle((0.0, 0.8), 0.3, 0.4, fill=False, edgecolor=ORANGE, lw=1.05, ls="--"))
    ax1.plot(td_s, tf_s, "*", color=ORANGE, mfc=WHITE, ms=7.8, mew=1.05, zorder=6)
    ax1.set_xlabel(r"投放时刻 $t_d\ /\ \mathrm{s}$")
    ax1.set_ylabel(r"引信延时 $t_f\ /\ \mathrm{s}$")
    ax1.set_title(r"(a) 二维切片 ($\theta=8.51^\circ,\ v=80\ \mathrm{m/s}$)", fontsize=8.3, pad=4)
    ax1.set_xticks([0, 1, 2, 3])
    ax1.set_yticks([0.0, 0.3, 0.6, 0.9, 1.2])
    apply_times_ticks(ax1)
    cb1 = fig.colorbar(cf1, ax=ax1, fraction=0.044, pad=0.025)
    cb1.ax.tick_params(labelsize=7.3, width=0.6, length=2.4)
    cb1.outline.set_linewidth(0.65)
    cb1.set_ticks([0, 1, 2, 3, 4])
    apply_times_ticks(cb1.ax, x=False, y=True)

    mask_td = (td >= 0.0) & (td <= 0.301)
    mask_tf = (tf >= 0.80) & (tf <= 1.201)
    td_z, tf_z = td[mask_td], tf[mask_tf]
    Zz = Z[np.ix_(mask_tf, mask_td)]
    levels_b = np.linspace(2.2, 4.6, 13)
    cf2 = ax2.contourf(td_z, tf_z, Zz, levels=levels_b, cmap=cmap_soft)
    cs2 = ax2.contour(td_z, tf_z, Zz, levels=[2.5, 3.0, 3.5, 4.0, 4.2, 4.4, 4.5], colors=DARK, linewidths=0.68)
    ax2.clabel(cs2, fmt="%.1f", fontsize=7.1, inline=True, inline_spacing=3, colors=INK)
    ax2.plot(td_s, tf_s, "*", color=ORANGE, mfc=WHITE, ms=8.6, mew=1.1, zorder=7)
    ax2.annotate(
        f"解析峰值 ${dur:.6f}\\ \\mathrm{{s}}$\n($t_d={td_s:.2f}\\ \\mathrm{{s}},\\ t_f={tf_s:.2f}\\ \\mathrm{{s}}$)",
        xy=(td_s + 0.008, tf_s), xytext=(0.068, 1.125),
        fontsize=7.2, ha="left", va="center", color=INK,
        bbox=dict(boxstyle="square,pad=0.20", fc=WHITE, ec="none", alpha=0.92),
        arrowprops=dict(arrowstyle="->", lw=0.8, color=ORANGE, shrinkA=1, shrinkB=2),
        zorder=8,
    )
    ax2.set_xlabel(r"投放时刻 $t_d\ /\ \mathrm{s}$")
    ax2.set_ylabel(r"引信延时 $t_f\ /\ \mathrm{s}$")
    ax2.set_title("(b) 峰值局部放大与等值线分布", fontsize=8.3, pad=4)
    ax2.set_xticks([0.0, 0.1, 0.2, 0.3])
    ax2.set_yticks([0.8, 0.9, 1.0, 1.1, 1.2])
    apply_times_ticks(ax2)
    cb2 = fig.colorbar(cf2, ax=ax2, fraction=0.044, pad=0.025)
    cb2.ax.tick_params(labelsize=7.3, width=0.6, length=2.4)
    cb2.outline.set_linewidth(0.65)
    cb2.set_label(r"遮蔽时长 $T\ /\ \mathrm{s}$", fontsize=7.9)
    cb2.set_ticks([2.5, 3.0, 3.5, 4.0, 4.5])
    apply_times_ticks(cb2.ax, x=False, y=True)

    save_all(fig, "Fig2_single_sphere_kernel")


# ============================================================================
# Fig 3: Three-Stage Decoupled Optimization Framework (5.90 x 2.18 in)
# ============================================================================
def make_fig3() -> None:
    setup_style(8.4)
    fig = plt.figure(figsize=(5.90, 2.18))
    ax = fig.add_axes([0.005, 0.02, 0.99, 0.96])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    stages = [
        ("阶段一：离线预计算", 0.6, 36.2, BLUE),
        ("阶段二：在线解耦装配", 39.8, 22.0, ORANGE),
        ("阶段三：物理精化与多尺度复评", 64.8, 34.6, TEAL),
    ]
    for title, x0, w, col in stages:
        ax.plot([x0, x0 + w], [96.5, 96.5], color=col, lw=1.25)
        ax.text(x0 + w / 2, 88.8, title, ha="center", va="center",
                fontsize=8.4, fontweight="bold", color=INK)

    for vx in (38.3, 63.3):
        ax.plot([vx, vx], [17.5, 96.5], color=GRAY, lw=0.65, ls=":")

    boxes = [
        (0.8, 20.0, 16.5, 60.5, "单弹解析扫描",
         ["双圆盘四类分支", "直径球深度判据", "四次驻点方程", "输出有效时窗"], False, BLUE, BLUE_VLIGHT),
        (20.1, 20.0, 16.6, 60.5, "平台级候选池化",
         ["固化共享航向/速率", r"满足 $\Delta t_d \geq 1\ \mathrm{s}$", "构建轻量在线池", "筛除零梯度无效区"], False, BLUE, BLUE_VLIGHT),
        (40.6, 20.0, 20.4, 60.5, "时窗互补组合装配",
         [r"一维时窗容斥并集 $J$", "跨平台时间互补贪心", r"$\mathrm{1\text{-}opt/2\text{-}opt}$ 交换", "输出低重叠热启动解"], True, ORANGE, ORANGE_FILL),
        (65.0, 20.0, 16.1, 60.5, "全阶物理精化",
         ["完整多球表面网格", "先稳固一阶骨架", "再引导二阶桥接", r"$40$ 维局部连续寻优"], False, TEAL, TEAL_FILL),
        (83.5, 20.0, 15.8, 60.5, "多尺度复评",
         ["空间网格逐级加密", "时间步长逐级收紧", "消除代理评价偏差", "定版方案严格复现"], False, TEAL, TEAL_FILL),
    ]
    for x, y, w, h, title, lines, highlight, ec, hdr_fc in boxes:
        ax.add_patch(Rectangle((x, y), w, h, facecolor=WHITE, edgecolor=ec,
                               lw=(1.15 if highlight else 0.8), zorder=2))
        hdr_h = 13.8
        ax.add_patch(Rectangle((x, y + h - hdr_h), w, hdr_h,
                               facecolor=hdr_fc, edgecolor=ec, lw=0.75, zorder=2.5))
        ax.text(x + w / 2, y + h - hdr_h / 2, title, ha="center", va="center",
                fontsize=7.6, fontweight="bold", color=INK, zorder=3)
        for li, line in enumerate(lines):
            ax.text(x + w / 2, y + h - hdr_h - 8.2 - li * 10.6, line,
                    ha="center", va="center", fontsize=6.9, color=DARK, zorder=3)

    for p0, p1 in (
        ((17.4, 46.5), (20.0, 46.5)),
        ((36.8, 46.5), (40.5, 46.5)),
        ((61.1, 46.5), (64.9, 46.5)),
        ((81.2, 46.5), (83.4, 46.5)),
    ):
        ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle="-|>", mutation_scale=8.2, lw=0.9, color=DARK, zorder=4))

    ax.plot([0.6, 99.4], [13.2, 13.2], color=MID, lw=0.65)
    ax.text(50.0, 6.0,
            r"计算结构梯度：一次性离线解析建池（零几何近似） $\rightarrow$ 在线微秒级代理装配（加速约 $10^4$ 倍） $\rightarrow$ 极少次完整物理精化与加密复评",
            ha="center", va="center", fontsize=7.3, color=DARK)

    save_all(fig, "Fig3_three_stage_framework")


# ============================================================================
# Fig 4: P0 vs P1 Per-Missile Decomposition & Time Windows (5.85 x 2.68 in)
# ============================================================================
def make_fig4() -> None:
    setup_style(8.3)
    import tsa_lib
    tsa_lib.require_solver()
    plans = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for key in ("P0", "P1"):
            plan_txt = tmp / f"{key}.txt"
            out_json = tmp / f"{key}.json"
            tsa_lib.write_plan(tsa_lib.load_solution(key), plan_txt)
            raw = tsa_lib.run_solver(plan_txt, out_json, tier="fine")
            targets_norm = {}
            for m, tdata in raw["targets"].items():
                ords = tdata.get("orders", {})
                o1 = ords.get("1", {})
                o2 = ords.get("2", {})
                targets_norm[m] = {
                    "T1": float(o1.get("duration", 0.0)),
                    "T2": float(o2.get("duration", 0.0)),
                    "T_full": float(tdata.get("T_full", 0.0)),
                    "intervals": {
                        "r1": o1.get("intervals", []),
                        "r2": o2.get("intervals", []),
                    },
                }
            plans[key] = {
                "targets": targets_norm,
                "total": {"T_full": float(raw["total"]["T_full"])},
            }

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(5.85, 2.68),
        gridspec_kw={"width_ratios": [1.02, 1.14], "wspace": 0.23}
    )

    missiles = ("M1", "M2", "M3")
    ys = {"M1": (5.15, 4.50), "M2": (3.25, 2.60), "M3": (1.35, 0.70)}
    h = 0.48
    tot_gain = float(plans["P1"]["total"]["T_full"]) - float(plans["P0"]["total"]["T_full"])
    for m in missiles:
        for key, y in (("P0", ys[m][0]), ("P1", ys[m][1])):
            t = plans[key]["targets"][m]
            t1, t2, tf = float(t["T1"]), float(t["T2"]), float(t["T_full"])
            if key == "P0":
                ax1.barh(y, t1, height=h, color=VLIGHT, edgecolor=MID, lw=0.7, hatch="///")
            else:
                ax1.barh(y, t1, height=h, color=BLUE_FILL, edgecolor=BLUE, lw=0.75)
            if t2 > 1e-6:
                ax1.barh(y, t2, left=t1, height=h, color=ORANGE_FILL, edgecolor=ORANGE, lw=0.8, hatch="xxx")
            ax1.text(tf + 0.4, y, f"${tf:.3f}$", va="center", ha="left", fontsize=7.2,
                     fontweight=("bold" if key == "P1" else "normal"), color=INK)

        d_full = float(plans["P1"]["targets"][m]["T_full"]) - float(plans["P0"]["targets"][m]["T_full"])
        share = d_full / tot_gain * 100.0
        x_ann = max(float(plans["P1"]["targets"][m]["T_full"]), float(plans["P0"]["targets"][m]["T_full"])) + (6.4 if m == "M3" else 7.6)
        lbl = f"$+{d_full:.3f}\\ \\mathrm{{s}}$\n$({share:.1f}\\%)$" if m == "M1" else f"$+{d_full:.3f}\\ \\mathrm{{s}}$"
        ax1.text(x_ann, (ys[m][0] + ys[m][1]) / 2, lbl, va="center", ha="left", fontsize=7.0,
                 fontweight=("bold" if m == "M1" else "normal"),
                 color=(BLUE if m == "M1" else DARK), linespacing=1.15)

    yticks = [ys[m][0] for m in missiles] + [ys[m][1] for m in missiles]
    ylabels = [rf"$\mathrm{{M}}_{i}\ (\mathrm{{P}}_0)$" for i in (1, 2, 3)] + [rf"$\mathrm{{M}}_{i}\ (\mathrm{{P}}_1)$" for i in (1, 2, 3)]
    ax1.set_yticks(yticks)
    ax1.set_yticklabels(ylabels, fontsize=7.5)
    ax1.set_xlim(0, 43.5)
    ax1.set_ylim(0.15, 5.75)
    ax1.set_xticks([0, 10, 20, 30, 40])
    apply_times_ticks(ax1, x=True, y=False)
    ax1.set_xlabel(r"完整物理遮蔽时长 / $\mathrm{s}$")
    ax1.set_title("(a) 逐导弹阶次分解与净增益", fontsize=8.4, fontweight="bold", pad=17)
    ax1.grid(axis="x", ls=":", lw=0.45, color=GRAY, alpha=0.55)

    ax1.text(26.2, 1.15,
             "总净兑换 ($\\mathrm{P}_1-\\mathrm{P}_0$)\n"
             "$\\Delta T_1=-0.579\\ \\mathrm{s}$\n"
             "$\\Delta T_2=+1.617\\ \\mathrm{s}$\n"
             "$\\Delta T_{\\mathrm{full}}=+1.038\\ \\mathrm{s}$",
             fontsize=6.9, va="center", ha="left", color=DARK, linespacing=1.22)

    leg_a = [
        Patch(facecolor=VLIGHT, edgecolor=MID, lw=0.65, hatch="///", label=r"$\mathrm{P}_0$ 一阶 $T_1$"),
        Patch(facecolor=BLUE_FILL, edgecolor=BLUE, lw=0.65, label=r"$\mathrm{P}_1$ 一阶 $T_1$"),
        Patch(facecolor=ORANGE_FILL, edgecolor=ORANGE, lw=0.65, hatch="xxx", label=r"二阶 $T_2$"),
    ]
    ax1.legend(handles=leg_a, loc="lower center", bbox_to_anchor=(0.48, 1.00),
               ncol=3, frameon=False, fontsize=7.1, handlelength=1.4, columnspacing=0.75)

    # --- (b) 6-track timeline ---
    row_map = [
        ("P0", "M1", 5.18), ("P0", "M2", 4.38), ("P0", "M3", 3.58),
        ("P1", "M1", 2.12), ("P1", "M2", 1.32), ("P1", "M3", 0.52),
    ]
    ax2.axhline(2.86, color=MID, lw=0.65, ls="--")
    ax2.text(0.8, 5.64, r"$\mathrm{P}_0$（一阶基线，$T_{\mathrm{full}}=49.193\ \mathrm{s}$）",
             fontsize=7.2, fontweight="bold", color=DARK)
    ax2.text(0.8, 2.54, r"$\mathrm{P}_1$（二阶引导，$T_{\mathrm{full}}=50.231\ \mathrm{s}$，$7$ 段桥接）",
             fontsize=7.2, fontweight="bold", color=BLUE)

    for key, m, y in row_map:
        t = plans[key]["targets"][m]
        for a, b in t["intervals"]["r1"]:
            ax2.add_patch(Rectangle((a, y - 0.22), b - a, 0.44,
                                    facecolor=BLUE_FILL, edgecolor=BLUE, lw=0.55, zorder=2))
        for a, b in t["intervals"]["r2"]:
            w_draw = max(b - a, 0.24)
            ax2.add_patch(Rectangle((a, y - 0.26), w_draw, 0.52,
                                    facecolor=ORANGE, edgecolor=INK, lw=0.55, zorder=4))

    ax2.set_yticks([5.18, 4.38, 3.58, 2.12, 1.32, 0.52])
    ax2.set_yticklabels([r"$\mathrm{M}_1$", r"$\mathrm{M}_2$", r"$\mathrm{M}_3$",
                         r"$\mathrm{M}_1$", r"$\mathrm{M}_2$", r"$\mathrm{M}_3$"], fontsize=7.5)
    ax2.set_xlim(0, 35.5)
    ax2.set_ylim(0.05, 6.08)
    ax2.set_xticks([0, 10, 20, 30])
    apply_times_ticks(ax2, x=True, y=False)
    ax2.set_xlabel(r"时间 / $\mathrm{s}$")
    ax2.set_title("(b) 时窗分布与二阶桥接结构", fontsize=8.4, fontweight="bold", pad=17)
    ax2.grid(axis="x", ls=":", lw=0.45, color=GRAY, alpha=0.55)

    leg_b = [
        Patch(facecolor=BLUE_FILL, edgecolor=BLUE, lw=0.6, label="一阶覆盖时窗"),
        Patch(facecolor=ORANGE, edgecolor=INK, lw=0.6, label="二阶桥接时窗"),
    ]
    ax2.legend(handles=leg_b, loc="lower center", bbox_to_anchor=(0.50, 1.00),
               ncol=2, frameon=False, fontsize=7.1, handlelength=1.4)

    save_all(fig, "Fig4_P0_vs_P1_windows")


# ============================================================================
# Fig 5: Finite-Sample Inter-Order Relaxation Envelope F2(delta) (5.10 x 2.46 in)
# ============================================================================
def make_fig5() -> None:
    setup_style(8.4)
    rows = []
    with (REPO_ROOT / "data" / "tables" / "interorder_F2.csv").open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            rows.append(dict(delta=float(r["delta"]), n=int(r["n_plans"]),
                             F2=float(r["T2_max"]), prec=r["prec"]))
    rows.sort(key=lambda d: d["delta"])

    xs = [r["delta"] for r in rows]
    ys = [r["F2"] for r in rows]
    ns = [r["n"] for r in rows]

    fig, ax = plt.subplots(figsize=(5.10, 2.46))
    ax2 = ax.twinx()

    idx = np.arange(len(rows))
    ax2.bar(idx, ns, width=0.46, color=TEAL_FILL, edgecolor=TEAL, lw=0.6, hatch="///", alpha=0.92, zorder=1)
    ax2.set_ylabel("合格样本数 / 个", color=TEAL)
    ax2.set_ylim(0, 12800)
    ax2.set_yticks([0, 3000, 6000, 9000, 12000])
    ax2.tick_params(axis="y", direction="in", right=True, left=False, colors=INK)
    apply_times_ticks(ax2, x=False, y=True)

    ax.set_zorder(ax2.get_zorder() + 1)
    ax.patch.set_visible(False)
    ax.tick_params(axis="y", direction="in", left=True, right=False)
    ax.tick_params(axis="x", direction="in", bottom=True, top=True)

    i_050 = [i for i, r in enumerate(rows) if abs(r["delta"] - 0.50) < 1e-9][0]
    i_075 = [i for i, r in enumerate(rows) if abs(r["delta"] - 0.75) < 1e-9][0]
    ax.axvline(i_050 + 0.5, color=MID, lw=0.75, ls="--", zorder=2)

    ax.text((0 + i_050) / 2, 2.28, r"高边际增益区 ($\delta\in[0,0.50]\ \mathrm{s}$)",
            ha="center", va="center", fontsize=7.5, fontweight="bold", color=BLUE)
    ax.text((i_075 + len(rows) - 1) / 2, 2.28, r"饱和区 ($\delta\geq 0.75\ \mathrm{s}$)",
            ha="center", va="center", fontsize=7.5, fontweight="bold", color=DARK)

    ax.plot(idx, ys, color=BLUE, lw=1.45, ls="-", zorder=4)
    ax.plot(idx[0], ys[0], "s", color=ORANGE, mfc=WHITE, ms=5.8, mew=1.35, zorder=6)
    ax.plot(idx[1:], ys[1:], "o", color=BLUE, mfc=BLUE, ms=4.1, zorder=5)

    ax.annotate(r"$\delta=0$: $0.648\ \mathrm{s}$ ($\mathrm{S2}$)",
                xy=(0, ys[0]), xytext=(1.05, 0.42),
                fontsize=7.2, color=INK,
                arrowprops=dict(arrowstyle="->", lw=0.75, color=ORANGE, shrinkB=3), zorder=7)
    ax.annotate(r"$\delta=0.50\ \mathrm{s}$: $1.988\ \mathrm{s}$",
                xy=(i_050, ys[i_050]), xytext=(i_050 - 2.55, 1.50),
                fontsize=7.2, color=INK,
                arrowprops=dict(arrowstyle="->", lw=0.75, color=BLUE, shrinkB=3), zorder=7)
    ax.annotate(r"饱和值 $2.115\ \mathrm{s}$ ($\mathrm{FAST}$)",
                xy=(i_075 + 1, ys[i_075 + 1]), xytext=(i_075 + 0.25, 1.66),
                fontsize=7.2, color=INK,
                arrowprops=dict(arrowstyle="->", lw=0.75, color=BLUE, shrinkB=3), zorder=7)

    ax.set_xticks(idx)
    ax.set_xticklabels([f"{d:g}" for d in xs])
    apply_times_ticks(ax)
    ax.set_xlabel(r"一阶松弛量 $\delta\ /\ \mathrm{s}$")
    ax.set_ylabel(r"二阶上包络 $F_2(\delta)\ /\ \mathrm{s}$")
    ax.set_ylim(0.0, 2.46)
    ax.grid(axis="y", ls=":", lw=0.45, color=GRAY, alpha=0.55)

    handles = [
        Line2D([0], [0], marker="s", color=BLUE, mec=ORANGE, mfc=WHITE, ms=5.4, mew=1.3, lw=1.3, label=r"$\mathrm{S2}$ 复评 ($\delta=0$)"),
        Line2D([0], [0], marker="o", color=BLUE, mfc=BLUE, ms=4.0, lw=1.3, label=r"$\mathrm{FAST}$ 搜索 ($\delta>0$)"),
        Patch(facecolor=TEAL_FILL, edgecolor=TEAL, lw=0.6, hatch="///", label="合格样本数（右轴）"),
    ]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.50, 1.01),
              ncol=3, frameon=False, fontsize=7.2, handlelength=1.6, columnspacing=0.95)

    save_all(fig, "Fig5_F2_relaxation_envelope")


# ============================================================================
# Fig 6: High-Order Independent Configurations — 2-Row x 3-Col (5.85 x 3.22 in)
# ============================================================================
def make_fig6() -> None:
    setup_style(8.1)
    cfg = json.loads((REPO_ROOT / "configs" / "problem_params.json").read_text(encoding="utf-8"))
    wits = json.loads((REPO_ROOT / "data" / "solutions" / "high_order_witnesses.json").read_text(encoding="utf-8"))
    M1_0 = np.array(cfg["missiles"][0]["start_m"], dtype=float)
    aim = np.array(cfg["aim_point_m"], dtype=float)
    M1_dir = (aim - M1_0) / np.linalg.norm(aim - M1_0)
    T_center = np.array(cfg["target"]["center_m"], dtype=float) + np.array([0.0, 0.0, cfg["target"]["height_m"] / 2.0])
    g = float(cfg["gravity_mps2"])
    R_cloud = float(cfg["cloud_radius_m"])
    v_sink = float(cfg["cloud_sink_speed_mps"])
    plat_starts = {p["id"]: np.array(p["start_m"], dtype=float) for p in cfg["platforms"]}

    geo_cases = []
    for rk, cid in (("R3", "C3a"), ("R4", "C4"), ("R5", "C5")):
        w = wits[cid]
        t_star = float(w["witness_check"]["time_s"])
        idxs = w["witness_check"]["subset_bomb_indices"]
        M = M1_0 + 300.0 * t_star * M1_dir
        d_MT = T_center - M
        L = float(np.linalg.norm(d_MT))
        u_los = d_MT / L
        e1 = np.cross(u_los, np.array([0.0, 0.0, 1.0]))
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(u_los, e1)
        e2 /= np.linalg.norm(e2)
        uav_map = {u["id"]: u for u in w["uavs"]}
        balls = []
        for bi in idxs:
            b = w["bombs"][bi]
            u = uav_map[b["uav"]]
            th = math.radians(float(u["theta_deg"]))
            v_uav = float(u["v_mps"])
            td_b, tf_b = float(b["t_d"]), float(b["t_f"])
            t_det = td_b + tf_b
            vel = np.array([v_uav * math.cos(th), v_uav * math.sin(th), 0.0])
            C_det = plat_starts[b["uav"]] + vel * t_det + np.array([0.0, 0.0, -0.5 * g * tf_b * tf_b])
            C = C_det + np.array([0.0, 0.0, -v_sink * (t_star - t_det)])
            rel = C - M
            s = float(np.dot(rel, u_los))
            a1 = float(np.dot(rel, e1))
            a2 = float(np.dot(rel, e2))
            d_MC = float(np.linalg.norm(rel))
            balls.append({
                "lateral_e1_m": a1,
                "s_over_L": s / L,
                "ang1_arcmin": math.degrees(math.atan2(a1, s)) * 60.0,
                "ang2_arcmin": math.degrees(math.atan2(a2, s)) * 60.0,
                "cap_radius_arcmin": math.degrees(math.asin(min(1.0, R_cloud / d_MC))) * 60.0,
            })
        geo_cases.append({
            "case": rk,
            "target_half_width_arcmin": math.degrees(math.atan(cfg["target"]["radius_m"] / L)) * 60.0,
            "target_half_height_arcmin": math.degrees(math.atan((cfg["target"]["height_m"] / 2.0) / L)) * 60.0,
            "balls": balls,
        })
    geo = {"cases": geo_cases}
    cases = [
        ("R3", r"$\mathrm{C}_{3\mathrm{a}}\ (T_3=0.674\ \mathrm{s},\ t^*=20.00\ \mathrm{s})$", 29.0),
        ("R4", r"$\mathrm{C}_4\ (T_4=0.536\ \mathrm{s},\ t^*=25.77\ \mathrm{s})$", 37.0),
        ("R5", r"$\mathrm{C}_5\ (T_5=0.033\ \mathrm{s},\ t^*=33.98\ \mathrm{s})$", 137.0),
    ]
    markers = ["o", "s", "^", "D", "v"]
    cols = [BLUE, ORANGE, TEAL, PURPLE, DARK]
    fills = [BLUE, ORANGE_FILL, TEAL, PURPLE_FILL, DARK]

    fig, axes = plt.subplots(
        2, 3, figsize=(5.85, 3.22),
        gridspec_kw={"height_ratios": [0.95, 1.08], "hspace": 0.42, "wspace": 0.24}
    )

    by_case = {item["case"]: item for item in geo["cases"]}
    for col_i, (rk, title, lim) in enumerate(cases):
        c = by_case[rk]
        axT = axes[0, col_i]
        axB = axes[1, col_i]

        # Top row: coaxial depth stratification
        axT.plot([-7.0, 7.0], [1.0, 1.0], color=INK, lw=2.3, solid_capstyle="butt", zorder=3)
        if col_i == 0:
            axT.text(7.5, 1.0, "目标", va="center", ha="left", fontsize=6.9, color=DARK)
        axT.axvline(0.0, color=GRAY, lw=0.55, ls=":", zorder=1)
        axT.plot(0.0, 0.0, "^", color=DARK, ms=4.4, zorder=4)
        for bi, b in enumerate(c["balls"]):
            ci = bi % len(markers)
            axT.plot(b["lateral_e1_m"], b["s_over_L"], marker=markers[ci],
                     color=cols[ci], mec=INK, mfc=fills[ci], ms=4.7, mew=0.75, zorder=5)

        axT.set_xlim(-14.0, 14.5)
        axT.set_ylim(-0.06, 1.22)
        axT.set_yticks([0.0, 0.5, 1.0])
        axT.set_xticks([-10, 0, 10])
        if col_i == 0:
            axT.set_ylabel(r"相对深度 $s/L$")
        else:
            axT.set_yticklabels([])
        apply_times_ticks(axT)
        axT.set_xlabel(r"横向偏移 $a_1\ /\ \mathrm{m}$", labelpad=2)
        axT.set_title(title, fontsize=7.5, fontweight="bold", pad=4)
        axT.grid(ls=":", lw=0.45, color=GRAY, alpha=0.5)

        # Bottom row: angular projection (complete 4-sided box)
        hw = float(c["target_half_width_arcmin"])
        hh = float(c["target_half_height_arcmin"])
        axB.add_patch(Rectangle((-hw, -hh), 2 * hw, 2 * hh,
                                facecolor=BLUE_VLIGHT, edgecolor=BLUE, lw=0.85, ls="--", zorder=2))
        for bi, b in enumerate(c["balls"]):
            ci = bi % len(markers)
            e1, e2 = float(b["ang1_arcmin"]), float(b["ang2_arcmin"])
            rad = float(b["cap_radius_arcmin"])
            axB.add_patch(Circle((e1, e2), rad, facecolor="none", edgecolor=cols[ci], lw=0.72, ls=":", zorder=3))
            axB.plot(e1, e2, marker=markers[ci],
                     color=cols[ci], mec=INK, mfc=fills[ci], ms=4.5, mew=0.75, zorder=5)

        axB.set_xlim(-lim, lim)
        axB.set_ylim(-lim, lim)
        axB.set_aspect("equal", adjustable="box")
        axB.xaxis.set_major_locator(MaxNLocator(3))
        axB.yaxis.set_major_locator(MaxNLocator(3))
        apply_times_ticks(axB)
        axB.text(0.95, 0.93, f"视场 $\\pm{int(round(lim))}'$", transform=axB.transAxes,
                 ha="right", va="top", fontsize=6.9, color=DARK)
        if col_i == 0:
            axB.set_ylabel(r"$e_2\ /\ \mathrm{arcmin}$")
        axB.set_xlabel(r"$e_1\ /\ \mathrm{arcmin}$", labelpad=2)
        axB.grid(ls=":", lw=0.45, color=GRAY, alpha=0.5)

    save_all(fig, "Fig6_high_order_depth_layers")


# ============================================================================
# Fig 7: Multi-Start Ablation & Proxy Budget Convergence (5.75 x 2.38 in)
# ============================================================================
def make_fig7() -> None:
    setup_style(8.3)
    raw_runs: dict[tuple[str, str], list[tuple[int, float]]] = defaultdict(list)
    with (REPO_ROOT / "data" / "records" / "staged_direct_runs.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            raw_runs[(row["policy"], row["seed"])].append((int(row["eval_local"]), float(row["best_full"])))
    curves = {}
    for key, pts in raw_runs.items():
        pts.sort()
        xs = np.array([p[0] for p in pts], dtype=float)
        ys = np.maximum.accumulate(np.array([p[1] for p in pts], dtype=float))
        curves[key] = (xs, ys)

    agg = {}
    for pol in ("STAGED", "DIRECT"):
        finals = [float(ys[-1]) for (p, _), (_, ys) in curves.items() if p == pol]
        agg[pol] = {
            "final_median": float(np.median(finals)),
            "first_49.20": {"n_hit": sum(1 for v in finals if v >= 49.20)},
        }

    def step_at(xs, ys, grid):
        idx = np.searchsorted(xs, grid, side="right") - 1
        out = np.full(grid.shape, np.nan)
        valid = idx >= 0
        out[valid] = ys[idx[valid]]
        return out

    b_evals, b_J, b_K = [], [], []
    with (REPO_ROOT / "data" / "records" / "perf_budget.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("method") == "H" and row.get("shortlist") == "own" and str(row.get("seed")) == "0":
                b_evals.append(float(row["evals"]))
                b_J.append(float(row["J_stored"]))
                b_K.append(int(row["K"]))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(5.75, 2.38), gridspec_kw={"wspace": 0.27})

    grid = np.unique(np.concatenate([np.arange(1, 25), np.geomspace(25, 625, 120).astype(int)]))
    for pol, ls, lw, col, sub_col, lbl_cn in (
        ("STAGED", "-", 1.5, BLUE, "#B9CFE4", "分层精化"),
        ("DIRECT", "--", 1.3, ORANGE, "#EBCFC0", "直接寻优"),
    ):
        pol_seeds = [v for (p, _), v in curves.items() if p == pol]
        mat = []
        for xs, ys in pol_seeds:
            ax1.step(xs, ys, where="post", color=sub_col, lw=0.65, alpha=0.85, zorder=1)
            mat.append(step_at(xs, ys, grid))
        med = np.nanmedian(np.vstack(mat), axis=0)
        f_med = float(agg[pol]["final_median"])
        n_pass = int(agg[pol]["first_49.20"]["n_hit"])
        ax1.plot(grid, med, color=col, ls=ls, lw=lw, zorder=4,
                 label=f"{lbl_cn}中位 ${f_med:.3f}\\ \\mathrm{{s}}$ (${n_pass}/8$)")

    ax1.axhline(49.2, color=DARK, lw=0.75, ls=":", zorder=2)
    ax1.text(1.25, 49.58, r"$49.2\ \mathrm{s}$ 达标门槛（热启动 $1\text{–}4$ 次突破）", fontsize=6.9, color=DARK)
    ax1.set_xscale("log")
    ax1.set_xlim(1, 900)
    ax1.set_ylim(47.2, 50.6)
    apply_times_ticks(ax1)
    ax1.set_xlabel(r"单起点完整物理评价次数 ($\log$)")
    ax1.set_ylabel(r"完整物理遮蔽时长 $T_{\mathrm{full}}\ /\ \mathrm{s}$")
    ax1.set_title("(a) 完整物理目标多起点消融轨迹", fontsize=8.3, fontweight="bold", pad=5)
    ax1.grid(ls=":", lw=0.45, color=GRAY, alpha=0.55)
    ax1.legend(loc="lower right", frameon=False, fontsize=7.0, handlelength=1.8)

    order = np.argsort(b_evals)
    b_evals = np.array(b_evals)[order]
    b_J = np.array(b_J)[order]
    b_K = np.array(b_K)[order]

    ax2.plot(b_evals, b_J, "-o", color=BLUE, mfc=WHITE, mec=BLUE, mew=1.05, ms=4.5, lw=1.35, zorder=4)
    ax2.axhline(47.66, color=TEAL, lw=0.85, ls="--", zorder=2)
    ax2.text(b_evals[-1], 47.92, r"全池局部搜索极值：$47.66\ \mathrm{s}$", ha="right", va="bottom", fontsize=7.0, color=TEAL)

    for ev, jv, kv in zip(b_evals, b_J, b_K):
        if kv == 1:
            ax2.annotate(f"$K=1$: ${jv:.2f}\\ \\mathrm{{s}}$", xy=(ev, jv), xytext=(ev * 2.0, jv - 0.15),
                         fontsize=7.0, arrowprops=dict(arrowstyle="->", lw=0.65, color=DARK, shrinkB=3))
        elif kv == 50:
            ax2.annotate(f"$K=50$: ${jv:.2f}\\ \\mathrm{{s}}$", xy=(ev, jv), xytext=(ev * 0.042, jv + 0.42),
                         fontsize=7.0, arrowprops=dict(arrowstyle="->", lw=0.65, color=DARK, shrinkB=3))
        elif kv == 200:
            ax2.plot(ev, jv, "o", color=ORANGE, mfc=ORANGE, mec=INK, mew=0.6, ms=5.0, zorder=5)
            ax2.annotate(f"$K=200$: ${jv:.2f}\\ \\mathrm{{s}}$", xy=(ev, jv), xytext=(ev * 0.14, jv - 2.15),
                         fontsize=7.0, fontweight="bold", color=ORANGE,
                         arrowprops=dict(arrowstyle="->", lw=0.8, color=ORANGE, shrinkB=3))
        elif kv == 5000:
            ax2.annotate(f"$K=5000$: ${jv:.2f}\\ \\mathrm{{s}}$", xy=(ev, jv), xytext=(ev * 0.0042, jv - 0.62),
                         fontsize=7.0, arrowprops=dict(arrowstyle="->", lw=0.65, color=DARK, shrinkB=3))

    ax2.set_xscale("log")
    ax2.set_ylim(39.3, 48.95)
    apply_times_ticks(ax2)
    ax2.set_xlabel(r"代理层评价次数 ($\log$)")
    ax2.set_ylabel(r"预存时窗并集 $J\ /\ \mathrm{s}$")
    ax2.set_title(r"(b) 代理层并集 $J$ 随短名单容量 $K$ 变化", fontsize=8.3, fontweight="bold", pad=5)
    ax2.grid(ls=":", lw=0.45, color=GRAY, alpha=0.55)

    save_all(fig, "Fig7_compute_ablation")


def main() -> int:
    global OUT_BASE, SELECTED_FORMATS
    parser = argparse.ArgumentParser(description="Regenerate all 7 manuscript figures locally.")
    parser.add_argument("--output-dir", type=Path, default=OUT_BASE, help="Output directory (default: build/figures)")
    parser.add_argument(
        "--formats",
        default="png,pdf",
        help="Comma-separated formats from {png,pdf,tif,eps} (default: png,pdf)",
    )
    parser.add_argument(
        "--only",
        default="1,2,3,4,5,6,7",
        help="Comma-separated figure numbers to build (default: 1,2,3,4,5,6,7)",
    )
    args = parser.parse_args()
    OUT_BASE = args.output_dir.resolve()
    SELECTED_FORMATS = tuple(f.strip().lower() for f in args.formats.split(",") if f.strip())
    builders = {
        "1": make_fig1,
        "2": make_fig2,
        "3": make_fig3,
        "4": make_fig4,
        "5": make_fig5,
        "6": make_fig6,
        "7": make_fig7,
    }
    wanted = [x.strip() for x in args.only.split(",") if x.strip()]
    for key in wanted:
        if key not in builders:
            raise SystemExit(f"Unknown figure id: {key}")
        builders[key]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
