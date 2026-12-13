# Live Demo Guide

A quick walkthrough for running live solver demonstrations on Linux or WSL2.
Every mode prints the hardware environment and wall-clock time, and exits
non-zero if any computed figure disagrees with `results_expected/`.

## The three commands to paste

```bash
cd /path/to/this/package        # the directory containing README.md
./scripts/build.sh
./scripts/demo_live.sh --quick
```

Only the first line is machine-specific: put the directory you cloned or copied
the package into there. The other two never need editing, because every script
resolves its own location and works from any working directory:

```bash
./scripts/demo_live.sh --quick           # from the package root
bash scripts/demo_live.sh --quick        # same, in a shell that ignores the bit
/any/absolute/path/scripts/demo_live.sh --quick   # from anywhere at all
```

### Missing dependencies

```bash
sudo apt update && sudo apt install -y build-essential python3
```

`build-essential` supplies `g++` and OpenMP; `python3` supplies the standard
library the scripts use (no `pip` install is needed).

### Verify the toolchain before the meeting

```bash
./scripts/build.sh && python3 scripts/verify_results.py
```

Both must end with a `[PASS]` line. If `verify_results.py` reports a failure, do
not present: the numbers on screen would not be the paper's numbers.

---

## Modes

### `--quick` (default, a few seconds)

```bash
./scripts/demo_live.sh --quick
```

Prints a table of P0, P1 and P2 at the fine tier: $T_1$, $T_2$, $T_{\mathrm{full}}$,
each scheme's share of the 191.116025 s total flight time, and each scheme's
coverage on the primary target as a fraction of that target's own flight time.
Then the net gain from P0 to P1, split into ΔT1 and ΔT2, with the check that
ΔT_full equals their sum.

What to point at:

- $T_{\mathrm{full}}$ rises from 49.192573 s to 50.230667 s, i.e. 25.74 % → 26.28 %
  of total flight time.
- The gain is bought by trading first-order coverage for second-order coverage:
  ΔT1 is −0.5789685 s and ΔT2 is +1.6170625 s.
- P2 − P1 is +0.000603 s: a one-dimensional perturbation of the same solution, not
  a second breakthrough. Say that before someone asks.
- Higher orders are not detected on any main scheme, which is the honest way to
  present the low-order dominance.

### `--witness` (15–30 s)

```bash
./scripts/demo_live.sh --witness
```

Two tables. The first gives each witness's aggregate $T_k$ and
$T_{\mathrm{full}}$. The second is the part that matters: at the listed instant,
which balls form a minimum cover, whether the coverage guard passed, and whether
every ball in that subset is necessary.

What to point at:

- C4 needs four balls at 25.774 s; C5 needs five at 33.984 s, and in C5 platform
  FY3 contributes two *different* balls (FY3#1 and FY3#2), so it is not a duplicate.
- A witness plan can also contain lower-order windows at other times. That is why
  the instantaneous certificate is the claim, not the aggregate.
- These are independent configurations. Never add their $T_{\mathrm{full}}$ values.

### `--convergence` (15–30 s)

```bash
./scripts/demo_live.sh --convergence
```

P0 across coarse, medium, fine-wide and ultra-fine, with a drift table.

What to point at:

- Coarse-to-finest drift is 0.002865 s, against a 1.038 s optimisation gain: two
  orders of magnitude, so the gain is not a discretisation artefact.
- The last row tightens the time step, the endpoint tolerance and the phase count
  together. Say so; it is not a pure mesh study.
- Drift shrinks monotonically: 0.002578 → 0.000212 → 0.000075 s.

### `--benchmark` (a few seconds)

```bash
./scripts/demo_live.sh --benchmark
```

The unified first-order comparison against four public baselines.

What to point at:

- P0 leads B1 by 11.447661 s, i.e. 30.723634 % of B1.
- This is a first-order metric under one evaluator, evaluated from each team's
  published decision vectors. It is not a ranking of algorithms and not a bound.
- B1–B4 are cited by repository and commit in `data/benchmarks_index.json`; no
  third-party source is redistributed.

### `./scripts/demo_interactive.sh` (interactive console)

```bash
./scripts/demo_interactive.sh
```

A menu of all thirteen schemes — five main schemes, four public baselines, four
high-order witnesses — with four actions: evaluate one scheme, compare several under
one metric, print a full deployment table, or jump to a preset. Every evaluation calls
the solver on a freshly rendered plan, so nothing on screen is a cached number.

Common one-shot uses, which skip the menu:

```bash
./scripts/demo_interactive.sh --show-params B1
./scripts/demo_interactive.sh --eval P1 --tier fine --with-params
./scripts/demo_interactive.sh --compare P0,B1,B2,B3,B4 --mode analytic
```

What to point at:

- `--show-params B1` prints the exchange's actual 12-bomb deployment: heading, speed,
  release time and fuse delay per bomb, with the repository and verified commit above it.
- The comparison's reference row reads `参照`, not `+0.000`; every other row carries a
  signed delta and a percentage against it.
- The last line of a comparison states the metric's guardrail, so a first-order number
  cannot be mistaken for full-surface coverage.

### `--full` (about a second here, longer on a slow laptop)

```bash
./scripts/demo_live.sh --full
```

Loads the 25,000-plan pool, runs the hierarchical assembly, then walks the physical
refinement chain (analytic → full-surface cover orders → tighter tiers) and reports
the measured cost ratio between a proxy evaluation and a physical one.

What to point at:

- 65,329 joint evaluations complete in well under a second, because each one is a
  union of stored intervals rather than a physical evaluation.
- The script prints the measured ratio: a proxy evaluation costs microseconds, one
  fine-tier full-surface evaluation costs most of a second. That ratio is the whole
  argument for the two-tier design.
- The first block refines real parameters: one variable at a time, evaluated by the
  solver, kept only on a strict improvement of `T_full`. The script prints the
  accepted steps and asserts monotonicity, so the gain is measured rather than
  assumed.
- The evaluation table that follows shows where the physical objective comes from:
  the analytic model alone accounts for less than the full-surface cover-order stage.
- The assembled plan scores far below the main schemes, because the pool maximises
  stored windows, not surface coverage. The script says so on screen; saying it out
  loud is more convincing than hiding it.
- The stored-window proxy $J$ and the physical $T_{\mathrm{full}}$ are different
  quantities on different scales, and the script never subtracts one from the other.

---

## Presenting safely

- **Never call a value a global optimum.** These are achieved feasible values under
  a stated numerical evaluator. A global claim needs an error certificate for that
  evaluator, which the work does not establish.
- **Never call `NOT_DETECTED` a physical zero.** It says the event was not found on
  this mesh at this precision within this budget.
- **Never add a witness `T_full` to a main-scheme `T_full`.** Different scenarios.
- **Never equate the stored-window proxy $J$ with `T_full`.** Different quantities,
  both in seconds.
- If asked about the third-order share of a main scheme: it is not detected. The
  high-order evidence is the four independent witness configurations.

## If something fails on stage

| Symptom | Cause | Fix |
|---|---|---|
| `build/joint_solver not found` | build not run in this checkout | `./scripts/build.sh` |
| `no C++ compiler found` | toolchain missing | `sudo apt install -y build-essential` |
| `OpenMP is not available` | incomplete g++ install | `sudo apt install -y build-essential libgomp1` |
| `python3 not found` | interpreter missing | `sudo apt install -y python3` |
| A `[FAIL]` line with a delta | not the paper's build, or files were edited | re-copy the package; do not edit `src/` |
| Very slow first run | compiling | run `./scripts/build.sh` before the meeting |

`[FAIL]` never means "keep going with a caveat": the exit code is non-zero by
design so a failed run cannot be mistaken for a passing one.
