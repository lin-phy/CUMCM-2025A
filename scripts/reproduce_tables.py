#!/usr/bin/env python3
"""Reproduce every numeric table of the paper from the shipped artefacts.

Each table is emitted twice: rendered for a terminal, and written to a CSV under
--output-dir for diffing. Tables that the paper reports as frozen records rather
than as solver output (the F2 envelope, the staged/direct study, the engineering
timings) are regenerated from the shipped sample tables, so their numbers are
recomputed here rather than transcribed.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import gzip
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tsa_lib as L

TABLES = []


def table(name: str, title: str, headers, rows):
    TABLES.append({"name": name, "title": title, "headers": list(headers),
                   "rows": [list(map(str, r)) for r in rows]})


def f(value, digits=12):
    """Fixed-point rendering that never truncates a published digit.

    The paper publishes up to nine decimals (49.295671512) and a three-seed mean of
    values quantised at 1e-6 has at most seven exact decimals, so twelve are printed
    and trailing zeros trimmed. Rounding once at that width removes the binary tail
    without hiding a real digit.
    """
    text = f"{round(float(value), digits):.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text + (".0" if text.endswith(".") else "")


def pct(value, digits=2):
    return f"{float(value):.{digits}f} %"


# ---------------------------------------------------------------------------
# table 1: minimal-cover-order decomposition of the five schemes
# ---------------------------------------------------------------------------

def build_main(work: Path, threads: int):
    """Re-run every scheme and render the table from these fresh results.

    The expectation files are used only to assert equality afterwards; the printed
    cells and the derived deltas come from the solver runs performed here, so a
    transcription error in expectations cannot silently become the published table.
    """
    expected = L.read_csv_rows(L.EXPECTED / "main_schemes_fine.csv")
    rows, fresh = [], {}
    for row in expected:
        sol = L.load_solution_file(row["solution_file"])
        plan = L.write_plan(sol, work / f"{row['scheme']}.txt")
        res = L.run_solver(plan, work / f"{row['scheme']}.json", tier="fine",
                           threads=threads)
        tot = res["total"]
        fresh[row["scheme"]] = tot
        # T3+ is the sum of orders 3..15 only. R_INCONS is a numerical disagreement
        # sliver, not a cover order (see the paper's schema section), so it is reported
        # in its own column and never folded into a higher-order total.
        higher = sum(tot[f"T{k}"] for k in range(3, 16))
        rows.append([row["scheme"], f(tot["T1"]), f(tot["T2"]),
                     "NOT_DETECTED" if higher == 0.0 else f(higher),
                     f(tot["T_incons"]), f(tot["T_full"]),
                     pct(tot["T_full"] / 191.116025 * 100)])
    table("table02_order_decomposition", "Minimal-cover-order decomposition, fine tier",
          ["scheme", "T1 (s)", "T2 (s)", "T3+", "T_incons (s)", "T_full (s)",
           "of T_flight"], rows)

    d1 = fresh["P1"]["T1"] - fresh["P0"]["T1"]
    d2 = fresh["P1"]["T2"] - fresh["P0"]["T2"]
    df = fresh["P1"]["T_full"] - fresh["P0"]["T_full"]
    table("table03_net_gain", "Net gain P1 - P0 at the same tier",
          ["quantity", "delta (s)"],
          [["dT1", f"{d1:+.9f}"], ["dT2", f"{d2:+.9f}"], ["dT_full", f"{df:+.9f}"]])
    mismatches = []
    for row in expected:
        tot = fresh[row["scheme"]]
        for field, column in (("T1", "T1_s"), ("T2", "T2_s"), ("T_full", "T_full_s")):
            if abs(tot[field] - float(row[column])) > 1e-6:
                mismatches.append(f"{row['scheme']} {field}: {tot[field]:.9f} "
                                  f"vs {row[column]}")
    if mismatches:
        raise SystemExit("[FAIL] reproduced table disagrees with results_expected: "
                         + "; ".join(mismatches))
    return {"dT1": d1, "dT2": d2, "dT_full": df}


# ---------------------------------------------------------------------------
# table 4: per-missile decomposition of P0 and P1
# ---------------------------------------------------------------------------

def build_per_missile(work: Path, threads: int):
    rows = []
    for pid in ("P0", "P1"):
        sol = L.load_solution(pid)
        plan = L.write_plan(sol, work / f"{pid}.txt")
        res = L.run_solver(plan, work / f"{pid}.json", tier="fine", threads=threads)
        for m in ("M1", "M2", "M3"):
            tgt = res["targets"][m]
            orders = tgt["orders"]
            rows.append([pid, m, f(orders["1"]["duration"]),
                         f(orders["2"]["duration"]), f(tgt["T_full"])])
    table("table04_per_missile", "Per-missile order decomposition, fine tier",
          ["scheme", "missile", "T1 (s)", "T2 (s)", "T_full (s)"], rows)


# ---------------------------------------------------------------------------
# table 5: high-order witnesses, with their instantaneous certificates
# ---------------------------------------------------------------------------

def build_witness(work: Path, threads: int):
    rows = []
    for row in L.read_csv_rows(L.EXPECTED / "high_order_witnesses.csv"):
        cid = row["witness"]
        sol = L.load_solution(cid)
        plan = L.write_plan(sol, work / f"{cid}.txt")
        res = L.run_solver(plan, work / f"{cid}.json", tier="fine", threads=threads)
        spec = sol["witness_check"]
        probe = L.classify_at(plan, float(spec["time_s"]), tier="fine",
                              target=spec.get("target", "M1"), threads=threads)
        order = int(row["minimal_cover_order"])
        rows.append([cid, order, f"{spec['time_s']:.5f}",
                     " ".join(L.bomb_labels(sol, probe["witness"])),
                     f(res["total"][f"T{order}"]), f(res["total"]["T_full"])])
    table("table05_witnesses", "Independent high-order witnesses, fine tier",
          ["witness", "order", "t* (s)", "covering balls", "T_k (s)", "T_full (s)"], rows)


# ---------------------------------------------------------------------------
# table 6: unified first-order benchmark
# ---------------------------------------------------------------------------

def build_benchmark(work: Path, threads: int):
    rows = []
    totals = {}
    for row in L.read_csv_rows(L.EXPECTED / "benchmark_first_order.csv"):
        cid = row["candidate"]
        sol = L.load_solution_file(row["solution_file"])
        plan = L.write_plan(sol, work / f"{cid}.txt")
        res = L.run_solver(plan, work / f"{cid}.json", t1_only=True)
        totals[cid] = res["total"]["T1_analytic"]
        rows.append([cid, f(res["targets"]["M1"]["T1_analytic"]),
                     f(res["targets"]["M2"]["T1_analytic"]),
                     f(res["targets"]["M3"]["T1_analytic"]),
                     f(res["total"]["T1_analytic"])])
    table("table06_benchmark", "Unified first-order comparison, analytic kernel",
          ["candidate", "M1 (s)", "M2 (s)", "M3 (s)", "total (s)"], rows)
    return totals


# ---------------------------------------------------------------------------
# table 7: F2 envelope, recomputed from the shipped sample table
# ---------------------------------------------------------------------------

def build_f2(work: Path):
    path = L.repo_path("data", "benchmark", "interorder_samples.csv.gz")
    if not path.is_file():
        raise SystemExit(f"[FAIL] missing sample table: {L.rel(path)}")
    ref = 48.735830
    precision_rank = {"FAST": 0, "S1": 1, "S2": 2}
    best = {}
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            key = tuple(round(float(row[f"x{i}"]), 9) for i in range(40))
            prev = best.get(key)
            if prev is None or precision_rank.get(row["prec"], -1) > precision_rank.get(prev["prec"], -1):
                best[key] = row
    rows = []
    for delta in (0, 0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 1.00, 1.50, 2.00, 3.00, 5.00):
        sel = [r for r in best.values() if float(r["T1"]) >= ref - delta - 1e-12]
        if not sel:
            continue
        top = max(sel, key=lambda r: float(r["T2"]))
        rows.append([f"{delta:.2f}", f(top["T2"]), len(sel), top["prec"], top["label"]])
    table("table07_f2_envelope", "F2(delta) finite-sample upper envelope (T1_ref = 48.735830 s)",
          ["delta (s)", "F2 (s)", "samples", "tier", "argmax"], rows)
    return len(best)


# ---------------------------------------------------------------------------
# table 8: P0 convergence ladder
# ---------------------------------------------------------------------------

def build_convergence(work: Path, threads: int):
    rows = []
    plan = L.write_plan(L.load_solution("P0"), work / "conv.txt")
    for row in L.read_csv_rows(L.EXPECTED / "convergence_P0.csv"):
        res = L.run_solver(plan, work / f"conv_{row['tier']}.json", tier=row["tier"],
                           threads=threads)
        rows.append([row["tier"], row["mesh"], row["dt_s"], row["eps_t_s"], row["phases"],
                     f(res["total"]["T_full"])])
    table("table08_convergence", "P0 resolution ladder, joint space and time refinement",
          ["tier", "mesh", "dt (s)", "eps_t (s)", "phases", "T_full (s)"], rows)


# ---------------------------------------------------------------------------
# table 9: stored-window ladder and hierarchical assembly
# ---------------------------------------------------------------------------

def build_ladder(work: Path, threads: int):
    import verify_results as V

    pool = L.load_pool()
    expected = L.load_json(L.EXPECTED / "proxy_ladder.json")
    per_seed = []
    for seed_order in expected["ladder_seed_orders"]:
        asm = V.Assembly(pool, k=expected["K"])
        _idx, _j, stages = asm.ladder(seed_order)
        per_seed.append(stages)
    names = [item["stage"] for item in per_seed[0]]
    rows = []
    for i, name in enumerate(names):
        values = [item[i]["J_s"] for item in per_seed]
        mean = sum(values) / len(values)
        rows.append([name, repr(round(mean, 9)), per_seed[0][i]["evals"],
                     " ".join(f(v) for v in values)])
    asm2 = V.Assembly(pool, k=expected["K"])
    _i, j_h, evals = asm2.hierarchical()
    rows.append(["hierarchical", f(j_h), evals])
    table("table09_proxy_ladder",
          "Stored-window proxy ladder (three-seed mean) and hierarchical assembly (K=200)",
          ["stage", "J mean (s)", "joint evaluations (seed 0)", "per-seed J"], rows)


# ---------------------------------------------------------------------------
# table 10: staged/direct study, recomputed from the shipped run table
# ---------------------------------------------------------------------------

def build_staged(work: Path):
    path = L.repo_path("data", "benchmark", "staged_direct_runs.csv.gz")
    if not path.is_file():
        raise SystemExit(f"[FAIL] missing run table: {L.rel(path)}")
    runs = []
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            runs.append(row)
    final = {}
    for row in runs:
        key = (row["policy"], row["seed"])
        final[key] = max(final.get(key, 0.0), float(row["best_full"]))
    rows = []
    for policy in ("STAGED", "DIRECT"):
        vals = sorted(v for (p, _s), v in final.items() if p == policy)
        warm = sorted(v for (p, s), v in final.items() if p == policy and s.startswith(("S0", "S1", "S2", "S3")))
        cold = sorted(v for (p, s), v in final.items() if p == policy and s.startswith(("S4", "S5", "S6", "S7")))
        median = lambda xs: (xs[len(xs) // 2] if len(xs) % 2 else 0.5 * (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]))
        rows.append([policy, f(median(vals)), f(median(warm)), f(median(cold))])
    table("table10_staged_direct", "STAGED vs DIRECT final values over eight seeds (FAST tier)",
          ["policy", "all-8 median (s)", "warm-4 median (s)", "cold-4 median (s)"], rows)


# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output-dir", default=str(L.repo_path("results_reproduced")))
    ap.add_argument("--threads", type=int, default=L.default_threads())
    ap.add_argument("--only", default=None,
                    help="run one table by name (see --list)")
    ap.add_argument("--list", action="store_true", help="list available tables and exit")
    args = ap.parse_args(argv)

    builders = {
        "table02": build_main,
        "table04": build_per_missile,
        "table05": build_witness,
        "table06": build_benchmark,
        "table07": build_f2,
        "table08": build_convergence,
        "table09": build_ladder,
        "table10": build_staged,
    }
    if args.list:
        for key in builders:
            print(key)
        return 0

    import tempfile

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    print(L.banner("table reproduction"))
    print(L.hardware_report())
    print(f"\nOutput directory: {L.rel(out)}")

    selected = [key for key in builders
                if not args.only or key.startswith(args.only)]
    if not selected:
        print(f"[FAIL] no table matches --only '{args.only}'; available: "
              + ", ".join(builders), file=sys.stderr)
        return 2

    work = Path(tempfile.mkdtemp(prefix="tsa-tables-"))
    try:
        for key in selected:
            fn = builders[key]
            before = len(TABLES)
            if key in ("table07", "table10"):
                extra = fn(work)
            else:
                extra = fn(work, args.threads)
            if extra is not None:
                print(f"\n[note] {key}: {extra}")
            for item in TABLES[before:]:
                print(f"\n--- {item['name']}: {item['title']}")
                print(L.table(item["headers"], item["rows"]))
                target = out / f"{item['name']}.csv"
                with open(target, "w", newline="", encoding="utf-8") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(item["headers"])
                    writer.writerows(item["rows"])
                print(f"    written: {L.rel(target)}")
    finally:
        import shutil

        shutil.rmtree(work, ignore_errors=True)

    if not TABLES:
        print("[FAIL] no table was produced; this is a failure, not an empty success",
              file=sys.stderr)
        return 1
    print(f"\n[PASS] {len(TABLES)} tables reproduced from solver runs and shipped sample tables")
    return 0


if __name__ == "__main__":
    sys.exit(main())
