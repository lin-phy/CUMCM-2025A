#!/usr/bin/env python3
"""Coordinate-ascent refinement of the physical objective on a 40-dimensional plan.

This is the piece the live demonstration needs and the reproducible package must
actually execute: change decision variables, re-evaluate with the physical solver,
keep the change only when the physical objective improves.

Objective: ``T_full`` at a caller-chosen tier. Search space: the 40 decision
variables, subject to the problem's hard constraints (speed range, at least one
second between drops on a platform, non-negative fuse delay, cloud staying above
the altitude floor). Each step perturbs one variable, evaluates, and accepts only
a strict improvement, so the reported trajectory is monotone by construction.

Usage:
    python3 scripts/refine_plan.py --solution P0 --steps 40 --tier fast
    python3 scripts/refine_plan.py --solution-file data/solutions/P0_first_order_baseline.json
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import random
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tsa_lib as L

DIM_LABELS = (["theta_FY%d" % i for i in range(1, 6)]
              + ["v_FY%d" % i for i in range(1, 6)]
              + ["t_d_FY%d#%d" % (i, j) for i in range(1, 6) for j in range(1, 4)]
              + ["t_f_FY%d#%d" % (i, j) for i in range(1, 6) for j in range(1, 4)])

# Step sizes: heading in degrees, speed in m/s, times in seconds. Coverage duration is
# a piecewise-smooth function of the decision vector, so a small step usually lands
# inside the same contact interval and changes nothing; the default schedule is
# deliberately coarse and then halves when a full sweep finds no improvement.
STEP = {"theta": 1.0, "v": 2.0, "t_d": 0.25, "t_f": 0.25}
STEP_SHRINK = 0.5
MIN_STEP = 0.02


def vector_of(solution: dict) -> list[float]:
    return ([u["theta_deg"] for u in solution["uavs"]]
            + [u["v_mps"] for u in solution["uavs"]]
            + [b["t_d"] for b in solution["bombs"]]
            + [b["t_f"] for b in solution["bombs"]])


def apply_vector(solution: dict, x: list[float]) -> dict:
    """Rebuild a solution record from a 40-dimensional vector."""
    out = json.loads(json.dumps(solution))
    for i, u in enumerate(out["uavs"]):
        u["theta_deg"] = x[i]
        u["v_mps"] = x[5 + i]
    for j, b in enumerate(out["bombs"]):
        b["t_d"] = x[10 + j]
        b["t_f"] = x[25 + j]
    return out


def feasible(solution: dict, cfg: dict) -> tuple[bool, str]:
    limits = cfg["hard_constraints"]
    vmin, vmax = limits["speed_mps"]
    floor = limits["cloud_centre_min_altitude_m"]
    g = cfg["gravity_mps2"]
    starts = {p["id"]: p["start_m"] for p in cfg["platforms"]}
    for u in solution["uavs"]:
        if not (vmin - 1e-9 <= u["v_mps"] <= vmax + 1e-9):
            return False, f"{u['id']} speed out of range"
    by_platform: dict[str, list[dict]] = {}
    for b in solution["bombs"]:
        by_platform.setdefault(b["uav"], []).append(b)
    for platform, bombs in by_platform.items():
        if len(bombs) > limits["max_bombs_per_platform"]:
            return False, f"{platform} carries more than 3 bombs"
        bombs = sorted(bombs, key=lambda b: b["t_d"])
        for a, b in zip(bombs, bombs[1:]):
            if b["t_d"] - a["t_d"] < limits["min_same_platform_drop_interval_s"] - 1e-9:
                return False, f"{platform} drops closer than 1 s"
        z0 = starts[platform][2]
        for b in bombs:
            if b["t_f"] < limits["fuse_delay_s"]["min"] - 1e-12:
                return False, f"{platform} negative fuse delay"
            if z0 - 0.5 * g * b["t_f"] ** 2 < floor - 1e-9:
                return False, f"{platform} cloud centre below the altitude floor"
    for b in solution["bombs"]:
        if b["t_d"] < 0.0:
            return False, "negative drop time"
    return True, ""


def evaluate(solution: dict, work: Path, tier: str, threads: int) -> tuple[float, dict]:
    plan = L.write_plan(solution, work / "candidate.txt")
    res = L.run_solver(plan, work / "candidate.json", tier=tier, threads=threads)
    return res["total"]["T_full"], res["total"]


def refine(solution: dict, cfg: dict, *, steps: int, tier: str, threads: int,
           work: Path, seed: int = 0) -> dict:
    """Coordinate ascent on ``T_full`` with a shrinking step schedule.

    Every accepted step strictly improves the physical objective, so the trajectory is
    monotone by construction. When a full 40-variable sweep accepts nothing, every step
    size halves; the search stops at ``MIN_STEP`` or when the step budget is spent.
    """
    rng = random.Random(seed)
    current = json.loads(json.dumps(solution))
    best_value, best_total = evaluate(current, work, tier, threads)
    start_value = best_value
    history = [{"step": 0, "dim": "-", "T_full": best_value, "accepted": True, "start": True}]
    evaluations = 1
    scale = dict(STEP)
    accepted_in_sweep = 0

    order = list(range(40))
    for step in range(1, steps + 1):
        dim = order[(step - 1) % 40]
        if dim < 5:
            kind = "theta"
            value = math.fmod(current["uavs"][dim]["theta_deg"]
                              + rng.choice((-1, 1)) * scale["theta"], 360.0)
        elif dim < 10:
            kind = "v"
            value = current["uavs"][dim - 5]["v_mps"] + rng.choice((-1, 1)) * scale["v"]
        elif dim < 25:
            kind = "t_d"
            value = current["bombs"][dim - 10]["t_d"] + rng.choice((-1, 1)) * scale["t_d"]
        else:
            kind = "t_f"
            value = current["bombs"][dim - 25]["t_f"] + rng.choice((-1, 1)) * scale["t_f"]

        candidate = json.loads(json.dumps(current))
        if kind == "theta":
            candidate["uavs"][dim]["theta_deg"] = value
        elif kind == "v":
            candidate["uavs"][dim - 5]["v_mps"] = value
        elif kind == "t_d":
            candidate["bombs"][dim - 10]["t_d"] = max(0.0, value)
        else:
            candidate["bombs"][dim - 25]["t_f"] = max(0.0, value)

        ok, _reason = feasible(candidate, cfg)
        if not ok:
            history.append({"step": step, "dim": DIM_LABELS[dim], "T_full": best_value,
                            "accepted": False, "reason": "infeasible"})
            continue
        value_new, total_new = evaluate(candidate, work, tier, threads)
        evaluations += 1
        accepted = value_new > best_value + 1e-9
        if accepted:
            current, best_value, best_total = candidate, value_new, total_new
            accepted_in_sweep += 1
        history.append({"step": step, "dim": DIM_LABELS[dim], "T_full": best_value,
                        "accepted": accepted, "proposed": value_new,
                        "step_size": scale[kind]})
        if step % 40 == 0:
            if accepted_in_sweep == 0:
                for key in scale:
                    scale[key] = max(MIN_STEP, scale[key] * STEP_SHRINK)
                if all(v <= MIN_STEP for v in scale.values()):
                    break
            accepted_in_sweep = 0

    return {"solution": current, "start_T_full": start_value, "end_T_full": best_value,
            "evaluations": evaluations, "history": history, "tier": tier,
            "final_total": best_total, "final_step_size": scale}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solution", default="P0", help="solution id from data/solutions")
    ap.add_argument("--solution-file", default=None,
                    help="explicit path to a solution JSON record (read as given)")
    ap.add_argument("--steps", type=int, default=40, help="coordinate steps to attempt")
    ap.add_argument("--tier", default="fast", choices=["fast", "medium", "fine"])
    ap.add_argument("--threads", type=int, default=L.default_threads())
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default=None, help="write the refined plan here")
    args = ap.parse_args(argv)

    cfg = L.load_config()
    if args.solution_file:
        # A user-supplied path is honoured as given: only its directory anchor may be
        # relative to the caller's working directory, never silently redirected into
        # data/solutions.
        source = Path(args.solution_file).expanduser()
        if not source.is_file():
            raise SystemExit(f"[FAIL] solution file not found: {args.solution_file}")
        solution = json.loads(source.read_text(encoding="utf-8"))
    else:
        solution = L.load_solution(args.solution)
    L.require_solver()
    work = Path(tempfile.mkdtemp(prefix="tsa-refine-"))
    print(L.banner(f"coordinate-ascent refinement · {solution['id']} · {args.tier}"))
    print(L.hardware_report())
    t0 = time.perf_counter()
    result = refine(solution, cfg, steps=args.steps, tier=args.tier,
                   threads=args.threads, work=work, seed=args.seed)
    wall = time.perf_counter() - t0

    rows = []
    for rec in result["history"]:
        if rec.get("start"):
            continue
        rows.append([str(rec["step"]), rec["dim"], f"{rec['T_full']:.6f}",
                     "yes" if rec["accepted"] else ("infeasible" if rec.get("reason") else "no")])
    print()
    print(L.table(["step", "variable", "T_full (s)", "accepted"], rows[-min(12, len(rows)):]))
    print(f"\nstart T_full : {result['start_T_full']:.6f} s")
    print(f"final T_full : {result['end_T_full']:.6f} s")
    print(f"gain         : {result['end_T_full'] - result['start_T_full']:+.6f} s")
    print(f"evaluations  : {result['evaluations']} ({wall:.2f} s wall)")
    print(f"final step   : " + ", ".join(f"{k}={v:g}" for k, v in result["final_step_size"].items()))
    if args.out:
        out = Path(args.out)
        out.write_text(L.solution_to_plan(result["solution"], cfg), encoding="utf-8")
        print(f"refined plan : {L.rel(out)}")
    print("\n[PASS] refinement completed; every accepted step improved the physical objective")
    import shutil

    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
