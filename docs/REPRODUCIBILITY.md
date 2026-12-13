# Reproducibility Guide

[English](../README.md) · [简体中文](../README_CN.md) · [Live Demo Guide](LIVE_DEMO_GUIDE.md)

This guide maps each reported result in the manuscript to the exact command, solver configuration, and data file in this repository.

## 1. Environment & Compilation

- **Core solver & regression**: Linux or WSL2, `g++` (C++17 with OpenMP), `make`, and `python3` (3.10+, standard library only).
- **Build**:
  ```bash
  make build               # or ./scripts/build.sh
  ```
  Produces `build/joint_solver` and `build/numerics-check`. Nothing is written outside `build/`. Default flags are `-O3 -fopenmp -std=c++17` (portable across x86-64 hosts). Use `ARCH_NATIVE=1 make build` for local timing measurements.
- **Solver digest check**:
  ```bash
  sha256sum src/joint_solver.cpp
  # 105dca9ccbbef33b38aa691642134a18be9b7bf1a57ece4604a352e618e56aa9
  ```

## 2. Verification & Table Reproduction

| Target / Command | What It Verifies or Reproduces |
|---|---|
| `make check` | Runs `build/numerics-check`, Python `unittest` (`tests/test_intervals.py`), and `scripts/verify_results.py` (live solver regression against `results_expected/` within $10^{-6}\ \mathrm{s}$ tolerance). |
| `make demo` | Live Fine-tier evaluation of `P0`, `P1`, and `P2` via `./scripts/demo_live.sh --quick`. |
| `./scripts/demo_live.sh --witness` | Re-evaluates high-order witnesses `C3a`, `C3b`, `C4`, `C5` with instantaneous minimality certificates. |
| `./scripts/demo_live.sh --convergence` | Re-evaluates the 4-tier resolution ladder (`coarse`, `medium`, `fine-wide`, `ultra-fine`). |
| `./scripts/demo_live.sh --benchmark` | Re-evaluates `P0` and fixed public baselines `B1`–`B4` under the unified first-order analytic kernel. |
| `./scripts/demo_live.sh --full` | Runs offline pool assembly, witness checks, resolution ladder, and benchmark comparison end to end. |
| `make tables` | Runs `scripts/reproduce_tables.py --output-dir build/tables` to regenerate all manuscript tables as CSVs. |
| `python3 scripts/build_pool.py --quick` | Smoke-tests offline platform-level pool generation on a reduced grid (~3 s; does not overwrite `data/pool/l1_plans.json.gz`). |
| `python3 scripts/refine_plan.py --solution P0 --steps 160` | Runs full-physics coordinate refinement starting from `P0`. |
| `./scripts/demo_interactive.sh` | Launches the interactive parameter inspection and solution comparison CLI. |

Every verification gate exits with a non-zero status on any mismatch or missing artifact; skipped tests are not permitted.

## 3. Data & Numerical Precision Conventions

All durations are in seconds (`s`) and lengths in meters (`m`).

- **Cover-order decomposition**: $T_k$ is the total duration whose minimum physical cover order is exactly $k$. $T_{\mathrm{full}}$ is the measure of the merged full-coverage interval set. `R_INCONS` records rare numerical disagreements between the analytic and mesh paths and is reported separately (never treated as a cover order); `R_UNRESOLVED` marks an exhausted subset budget and is never counted as coverage. For `P_T1`, the $6.25 \times 10^{-5}\ \mathrm{s}$ disagreement sliver sits outside $T_{\mathrm{full}}$ ($49.295671512 = 48.741926601 + 0.553744911$).
- **`not_detected` vs. impossibility**: `NOT_DETECTED` for $T_{\ge 3}$ in main schemes means no contiguous interval with that label was detected under the declared mesh, step size, tolerance, and budget—not a proof of physical impossibility (as confirmed by independent witnesses `C3a`–`C5`).
- **Distinct evaluation metrics**:
  - `T_full` (Fine tier) is the full-physics multi-sphere surface-coverage duration.
  - Unified benchmark scores (`B1`–`B4` vs. `P0`) use the exact analytic single-sphere union (first-order only) and are not directly comparable to `T_full`.
  - Hierarchical assembly proxy $J$ is a stored-window interval union used for fast search ($3.29 \times 10^{-5}\ \mathrm{s/eval}$), not the full-physics objective.
- **Finite-sample envelope $F_2(\delta)$**: Computed from 9,036 evaluation records representing 8,987 distinct plans (`data/records/interorder_samples.csv` and `data/benchmark/interorder_samples.csv.gz`), deduplicated by keeping the highest available resolution (`S2` > `S1` > `FAST`) with reference $T_{1,\mathrm{ref}} = 48.735830\ \mathrm{s}$. This is an empirical finite-sample envelope, not a global upper bound.
- **Paired ablation (`data/records/staged_direct_runs.csv`)**: 8,951 evaluation rows across 8 matched starts (S0–S3 warm, S4–S7 cold), 5,000-evaluation cap per policy, hit threshold $49.2\ \mathrm{s}$. Reported gains are differences of unrounded group medians (`49.557 s` vs. `49.204 s`, net `+0.353 s`; warm-group unrounded difference rounds to `0.123 s`).
- **High-order witnesses (`data/solutions/high_order_witnesses.json`)**:
  - `C3a` ($k=3$, `FY2#1, FY4#1, FY5#1`): $T_3 = 0.6736875\ \mathrm{s}$, $T_{\mathrm{full}} = 6.235250\ \mathrm{s}$
  - `C3b` ($k=3$, `FY2#1, FY4#1, FY5#1`): $T_3 = 0.7121875\ \mathrm{s}$, $T_{\mathrm{full}} = 6.223875\ \mathrm{s}$
  - `C4` ($k=4$, `FY2#1, FY3#1, FY4#1, FY5#1`): $T_4 = 0.5361875\ \mathrm{s}$, $T_{\mathrm{full}} = 3.494681772\ \mathrm{s}$
  - `C5` ($k=5$, `FY2#1, FY3#1, FY3#2, FY4#1, FY5#1`): $T_5 = 0.032875\ \mathrm{s}$, $T_{\mathrm{full}} = 3.129843750\ \mathrm{s}$
- **Stored-window hierarchical search ladder ($K = 200$, three-seed mean $J$)**: `S0_own_total` = $40.045002\ \mathrm{s}$ (1 eval), `S1_union_greedy` = $44.618085\ \mathrm{s}$ (1,001 evals), `S2_one_opt` = $46.030791\ \mathrm{s}$ (2,991 evals), `S3_two_opt` = $46.169313\ \mathrm{s}$ (44,400 evals); multi-start hierarchical assembly = $46.132625\ \mathrm{s}$ (65,329 evals).
- **Fixed baselines (`B1`–`B4`)**: Re-evaluated locally from their published decision vectors only (`data/benchmarks_index.json` lists repository URLs and verified commit hashes). No third-party source code is bundled.

## 4. Regenerating Figures

Rendered manuscript figures are excluded from the repository to keep paper image copyrights separate from the GPL-3.0 code license. To regenerate **all 7 manuscript figures** (Figures 1–7) locally as 300-dpi PNG and vector PDF in `build/figures/` (pass `--formats png,pdf,tif,eps` to `scripts/generate_figures.py` for 600-dpi LZW TIFF and EPS):

- **Dependencies**: Python 3.10+, Matplotlib 3.10+, NumPy, fontTools, **Noto Serif CJK SC** (regular/bold), and **Liberation Serif**. On Debian/Ubuntu:
  ```bash
  sudo apt install -y fonts-noto-cjk fonts-liberation
  pip install matplotlib numpy fonttools
  ```
  If Noto TTC files live outside system font paths, set `NOTO_CJK_DIR` to the directory containing `NotoSerifCJK-Regular.ttc` and `NotoSerifCJK-Bold.ttc`.
- **Run**:
  ```bash
  make figures
  ```

## 5. Independent Math & Interval Modules

- `src/numerics.hpp`: Real-root polynomial routines, cosine-inequality arcs, and degree-two trigonometric minimizer under `namespace cumcm25a`. Note that the original near-biquadratic branch of `solveQuartic` seeds Newton polishing from unshifted candidates and should not be used as a general root finder for shifted biquadratics.
- `src/intervals.hpp` & `src/intervals.py`: Closed-interval union, intersection, gap-tolerant merging, and measure utilities verified by `tests/numerics_check.cpp` and `tests/test_intervals.py`.
