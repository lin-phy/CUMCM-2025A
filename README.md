# CUMCM-2025A

**Cover-Order Decomposition and Hierarchical Optimization for Multi-Platform Spatiotemporal Joint Obscuration**

v1.0.0 · **Manuscript Under Review** · [简体中文](README_CN.md) · [Reproducibility Guide](docs/REPRODUCIBILITY.md) · [Live Demo Guide](docs/LIVE_DEMO_GUIDE.md) · [GPL-3.0-only](LICENSE)

---

How much of a gain in total obscuration time comes from genuine multi-cloud cooperation rather than single-cloud coverage? This reference implementation and reproducibility package accompanies our post-contest study of **2025 CUMCM Problem A**.

At every instant $t$, the solver determines the **minimum number of smoke clouds** $r_m(t; x)$ required to completely obscure a finite cylindrical target surface, partitioning total covered duration into mutually exclusive order-wise durations $T_1, T_2, \dots$ rather than collapsing everything into a single scalar. Built on an exact single-sphere analytic kernel and platform-level offline precomputation, the hierarchical optimization pipeline decouples high-dimensional search and refines candidate solutions under full multi-sphere physics.

## Core Results

Fine-tier full-physics cover-order decomposition (mesh S2, $\Delta t = 0.001\ \mathrm{s}$, endpoint tolerance $10^{-4}\ \mathrm{s}$, two phases; $T_{\mathrm{flight}} = 191.116025\ \mathrm{s}$):

| Scheme | $T_1$ (s) | $T_2$ (s) | $T_{\ge 3}$ | $T_{\mathrm{full}}$ (s) | Share of $T_{\mathrm{flight}}$ |
|---|---:|---:|---|---:|---:|
| `P0` first-order baseline | 48.708073 | 0.484500 | not detected | 49.192573 | 25.74% |
| `P1` second-order refined | 48.129105 | 2.101563 | not detected | 50.230667 | 26.28% |
| `P2` multi-start best | 48.129708 | 2.101563 | not detected | 50.231270 | 26.28% |
| `P_T1` first-order extremum | 48.741927 | 0.553745 | not detected | 49.295672 | 25.79% |
| `P_T2` pure second-order extremum | 48.115542 | 2.114438 | not detected | 50.229980 | 26.28% |

- Comparing `P1` against `P0`: first-order duration decreases by $0.578969\ \mathrm{s}$, second-order duration increases by $1.617063\ \mathrm{s}$, yielding a net gain of **$+1.038094\ \mathrm{s}$** ($33.23\%$ coverage on the primary target M1).
- **High-order constructibility witnesses** (`data/solutions/high_order_witnesses.json`): four independent 40-dimensional plans verifying that 3rd- through 5th-order minimal covers are geometrically constructible (independent configurations; cannot be added to main schemes):
  - `C3a` ($k=3$, `FY2#1, FY4#1, FY5#1`): $T_3 = 0.6736875\ \mathrm{s}$, $T_{\mathrm{full}} = 6.235250\ \mathrm{s}$
  - `C3b` ($k=3$, `FY2#1, FY4#1, FY5#1`): $T_3 = 0.7121875\ \mathrm{s}$, $T_{\mathrm{full}} = 6.223875\ \mathrm{s}$
  - `C4` ($k=4$, `FY2#1, FY3#1, FY4#1, FY5#1`): $T_4 = 0.5361875\ \mathrm{s}$, $T_{\mathrm{full}} = 3.494681772\ \mathrm{s}$
  - `C5` ($k=5$, `FY2#1, FY3#1, FY3#2, FY4#1, FY5#1`): $T_5 = 0.032875\ \mathrm{s}$, $T_{\mathrm{full}} = 3.129843750\ \mathrm{s}$
- **Unified first-order benchmark** (analytic two-disk kernel on fixed decision vectors; no third-party source code vendored): `P0` achieves **$48.707775\ \mathrm{s}$** versus four public baselines `B1` ($37.260114\ \mathrm{s}$), `B2` ($24.039017\ \mathrm{s}$), `B3` ($22.541219\ \mathrm{s}$), and `B4` ($21.978578\ \mathrm{s}$), leading `B1` by $11.447661\ \mathrm{s}$ ($+30.72\%$).

## Quick Start

Requires Linux or WSL2 with `g++` (C++17, OpenMP), `make`, and `python3` (3.10+, standard library only for all solver and table verification). On Debian/Ubuntu:

```bash
sudo apt update && sudo apt install -y build-essential python3
```

Build, verify the full solver regression, and run the live demonstration:

```bash
make build                          # compile build/joint_solver and build/numerics-check
make check                          # C++ math checks + Python unit tests + full solver regression
make demo                           # live Fine-tier evaluation of P0/P1/P2
```

Additional workflows:

```bash
make tables                         # reproduce all manuscript tables into build/tables/
make figures                        # regenerate all 7 manuscript figures (PNG/PDF) into build/figures/
./scripts/demo_live.sh --full       # pool assembly, witnesses, convergence ladder, benchmarks
./scripts/demo_interactive.sh       # interactive parameter inspection & comparison console
python3 scripts/build_pool.py --quick                 # reduced-grid offline pool smoke test (~3 s)
python3 scripts/refine_plan.py --solution P0 --steps 160  # full-physics coordinate refinement
make clean                          # remove build/ and results_reproduced/
```

> **Note on manuscript figures:** To keep manuscript image rights cleanly separated from the GPL-3.0 software release while the paper is under review, rendered figure images are not committed to this repository. Run `make figures` to generate all 7 manuscript figures (Figures 1–7, PNG and PDF by default; pass `--formats png,pdf,tif,eps` for 600 dpi TIFF and EPS) locally from `scripts/generate_figures.py`, the solver, and repository data (requires Matplotlib 3.10+, NumPy, fontTools, Noto Serif CJK SC, and Liberation Serif; see [Reproducibility Guide](docs/REPRODUCIBILITY.md#4-regenerating-figures)).

## Repository Layout

| Path | Description |
|---|---|
| `src/joint_solver.cpp` | Core C++17/OpenMP physical solver: exact single-sphere analytic kernel + generic $r = k$ minimum-cover-order classifier |
| `src/occlusion_exact.cpp`, `src/occlusion_exact.h`, `src/vec3.h` | Exact two-disk occlusion kernel and 3D vector primitives |
| `src/numerics.hpp`, `src/intervals.hpp`, `src/intervals.py` | Reusable polynomial/trigonometric/interval routines and unit-tested helpers |
| `configs/` | Shared physical scenario parameters (`problem_params.json`) and resolution tiers (`resolution_tiers.json`) |
| `data/solutions/` | Complete 40-D decision vectors for `P0`–`P2`, `P_T1`, `P_T2`, high-order witnesses `C3a`–`C5`, and fixed baselines `B1`–`B4` |
| `data/pool/` | Offline platform-level candidate pool (`l1_plans.json.gz`, 25,000 plans, 0.63 MB) and manifest |
| `data/benchmark/`, `data/records/`, `data/tables/` | Full archived experimental records (9,036 inter-order samples, 8,951 paired ablation rows, proxy cost logs, convergence ladders) |
| `results_expected/` | Frozen reference values enforced by `scripts/verify_results.py` |
| `scripts/` | Build, verification, pool construction, physical refinement, table reproduction, interactive CLI, and figure plotting scripts |
| `tests/` | C++17 numerical checks (`numerics_check.cpp`) and Python interval tests (`test_intervals.py`) |
| `docs/` | [Reproducibility Guide](docs/REPRODUCIBILITY.md) and [Live Demo Guide](docs/LIVE_DEMO_GUIDE.md) |

## Solver Identity

`src/joint_solver.cpp` is byte-for-byte identical to the solver digest reported in Appendix A of the manuscript:

```text
sha256  105dca9ccbbef33b38aa691642134a18be9b7bf1a57ece4604a352e618e56aa9
```

The default build uses portable flags (`-O3 -fopenmp -std=c++17` without `-march=native`). Pass `ARCH_NATIVE=1 make build` when benchmarking local timing.

## Citation and Acknowledgments

> The associated research manuscript is currently under review. Full bibliographic information will be provided upon publication.

Please cite this software using [CITATION.cff](CITATION.cff). The [GPL-3.0-only](LICENSE) license applies to original software authored by the 25A Research Team and does not extend to the under-review manuscript text/figures or upstream repositories referenced for numerical benchmarking. We thank GPT, Gemini, and DeepSeek for assistance with research discussions, programming, numerical analysis, figures, and writing.

© 2026 25A Research Team · [GPL-3.0-only](LICENSE) · Maintainer: [LinPhy](mailto:lin_phy@foxmail.com)
