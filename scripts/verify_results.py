#!/usr/bin/env python3
"""Numeric regression gate for the cover-order decomposition release.

Compares fresh solver output against the frozen values in results_expected/.
Every comparison uses the absolute tolerance requested by the release contract
(1e-6 s) unless a row documents a different, physically justified tolerance.

Exit code 0 means every assertion passed; 1 means at least one failed.
Missing result files or a missing solver binary are failures, never skips.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tsa_lib as L

TOL = 1e-6

# Every tier, including ultra-fine, is asserted at the contract tolerance. The
# ultra-fine tier was measured bit-identical across 1/2/7/16/32 threads and across a
# -march=native build, so it needs no widened tolerance.
TOL_ULTRA = TOL


def check_main(check: L.Checker, work: Path, threads: int, tiers: list[str]) -> None:
    rows = L.read_csv_rows(L.EXPECTED / "main_schemes_fine.csv")
    if not rows:
        check.truth(False, "main_schemes_fine.csv has rows")
        return
    print("\n--- main schemes: minimal-cover-order decomposition ---")
    per_tier = {t: [] for t in tiers}
    for row in rows:
        sol = L.load_solution_file(row["solution_file"])
        plan = L.write_plan(sol, work / f"{row['scheme']}.txt")
        for tier in tiers:
            res = L.run_solver(plan, work / f"{row['scheme']}_{tier}.json", tier=tier,
                               threads=threads)
            tot = res["total"]
            per_tier[tier].append((row, sol, res))
            label = f"{row['scheme']} [{tier}]"
            print(f"  {label}: T1={tot['T1']:.9f} T2={tot['T2']:.9f} "
                  f"T1+T2={tot['T1'] + tot['T2']:.9f} "
                  f"T_incons={tot['T_incons']:.9f} T_full={tot['T_full']:.9f}")
            check.close(tot["T1"], float(row["T1_s"]), TOL, f"{label} T1")
            check.close(tot["T2"], float(row["T2_s"]), TOL, f"{label} T2")
            check.close(tot["T_incons"], float(row["T_incons_s"]), TOL, f"{label} T_incons")
            check.close(tot["T_full"], float(row["T_full_s"]), TOL, f"{label} T_full")
            if tier != "fine":
                continue
            check.close(tot["T1_analytic"], float(row["T1_analytic_s"]), TOL,
                        f"{label} T1 analytic")
            for m in ("M1", "M2", "M3"):
                check.close(res["targets"][m]["T_full"], float(row[f"{m}_T_full_s"]), TOL,
                            f"{label} {m} T_full")
            # Schema identities. T_full_determinate is by construction sum_k T_k.
            # T_full is the measure of the merged full-coverage interval set; when the
            # R_INCONS label occupies its own sliver the two can differ by that sliver,
            # which the solver reports as checks.decomposition_diff. Assert the reported
            # residual is exactly that difference rather than pretending it is zero.
            sumk = sum(tot[f"T{k}"] for k in range(1, 16))
            check.close(tot["T_full_determinate"], sumk, 1e-9,
                        f"{label} T_full_determinate = sum_k T_k")
            residual = tot["T_full"] - sumk - tot["T_incons"]
            check.close(res["checks"]["decomposition_diff"], residual, 1e-9,
                        f"{label} reported decomposition_diff matches the measured residual")
            if tot["T_incons"] == 0.0:
                check.close(tot["T_full"], sumk, 1e-9,
                            f"{label} T_full = sum_k T_k (no R_INCONS sliver)")
            check.truth(tot["T_unresolved"] == 0.0, f"{label} T_unresolved is zero",
                        f"{tot['T_unresolved']:.9f}")
            check.truth(bool(res["checks"]["index_guard_passed"]),
                        f"{label} index guard passed")
            per_missile = sum(res["targets"][m]["T_full"] for m in ("M1", "M2", "M3"))
            check.close(per_missile, tot["T_full"], 1e-9,
                        f"{label} sum of per-missile T_full")
    fine = {row["scheme"]: (row, res) for row, _, res in per_tier.get("fine", [])}
    if {"P0", "P1"} <= set(fine):
        d1 = fine["P1"][1]["total"]["T1"] - fine["P0"][1]["total"]["T1"]
        d2 = fine["P1"][1]["total"]["T2"] - fine["P0"][1]["total"]["T2"]
        df = fine["P1"][1]["total"]["T_full"] - fine["P0"][1]["total"]["T_full"]
        check.close(d1, -0.5789685, TOL, "P1-P0 delta T1")
        check.close(d2, 1.6170625, TOL, "P1-P0 delta T2")
        check.close(df, 1.038094, TOL, "P1-P0 delta T_full")


def check_witness(check: L.Checker, work: Path, threads: int) -> None:
    rows = L.read_csv_rows(L.EXPECTED / "high_order_witnesses.csv")
    print("\n--- high-order witnesses (fine tier) ---")
    for row in rows:
        sol = L.load_solution(row["witness"])
        plan = L.write_plan(sol, work / f"{row['witness']}.txt")
        res = L.run_solver(plan, work / f"{row['witness']}_fine.json", tier="fine", threads=threads)
        tot = res["total"]
        order = int(row["minimal_cover_order"])
        label = f"{row['witness']} [order {order}]"
        print(f"  {label}: T{order}={tot[f'T{order}']:.9f} T_full={tot['T_full']:.9f}")
        check.close(tot[f"T{order}"], float(row["T_k_s"]), TOL, f"{label} T{order}")
        check.close(tot["T_full"], float(row["T_full_s"]), TOL, f"{label} T_full")
        check.equal(sol["minimal_cover_order"], order, f"{label} declared order")
        check.truth(tot[f"T{order}"] > 0.0, f"{label} has a positive order-{order} window",
                    f"{tot[f'T{order}']:.9f} s")
        check.truth(bool(res["checks"]["index_guard_passed"]), f"{label} index guard passed")

        # The instantaneous witness is what makes the construction meaningful: the
        # listed subset covers the surface and every proper subset fails. Total T_k
        # alone would not separate a genuine k-order moment from an incidental one.
        spec = sol.get("witness_check")
        spec = dict(spec) if spec else None
        if spec is not None:
            spec["target"] = sol["witness_check"].get("target", "M1")
        if not spec:
            check.truth(False, f"{label} carries an instantaneous witness record")
            continue
        probe = L.classify_at(plan, float(spec["time_s"]), tier="fine",
                              target=spec.get("target", "M1"), threads=threads)
        check.equal(probe.get("minimal_order"), order,
                    f"{label} minimal cover order at t*={spec['time_s']}")
        check.equal(sorted(probe.get("witness") or []), sorted(spec["subset_bomb_indices"]),
                    f"{label} witness subset at t*")
        check.truth(probe.get("guard_status") == 1,
                    f"{label} witness instant passes the coverage guard",
                    str(probe.get("guard_status")))
        check.truth(all(v == 1 for v in probe.get("necessary") or []),
                    f"{label} every ball in the witness is necessary")
        # Documentation quotes these labels; derive them from the kernel indices so a
        # one-based reading of a zero-based index cannot slip into the docs.
        labels = L.bomb_labels(sol, spec["subset_bomb_indices"])
        check.equal(len(labels), order, f"{label} witness cardinality")
        print(f"       witness balls at t*: {', '.join(labels)}")


def check_convergence(check: L.Checker, work: Path, threads: int) -> None:
    rows = L.read_csv_rows(L.EXPECTED / "convergence_P0.csv")
    sol = L.load_solution("P0")
    plan = L.write_plan(sol, work / "P0_convergence.txt")
    print("\n--- P0 convergence ladder ---")
    values = []
    for row in rows:
        tier = row["tier"]
        res = L.run_solver(plan, work / f"conv_{tier}.json", tier=tier, threads=threads)
        tot = res["total"]
        values.append((tier, tot["T_full"]))
        print(f"  {tier:10s} mesh={row['mesh']} dt={row['dt_s']:>7s} "
              f"eps_t={row['eps_t_s']:>8s} phases={row['phases']} "
              f"T_full={tot['T_full']:.9f}")
        tol = TOL_ULTRA
        check.close(tot["T_full"], float(row["T_full_s"]), tol, f"convergence {tier} T_full")
        check.close(tot["T1"], float(row["T1_s"]), tol, f"convergence {tier} T1")
        check.close(tot["T2"], float(row["T2_s"]), tol, f"convergence {tier} T2")
        check.close(tot["T_incons"], float(row["T_incons_s"]), tol, f"convergence {tier} T_incons")
        calls = sum(res["targets"][m]["diagnostics"]["classify_calls"] for m in ("M1", "M2", "M3"))
        check.truth(calls > 0, f"convergence {tier} classified instants",
                    f"{calls} classify calls")
        check.truth(bool(res["checks"]["index_guard_passed"]), f"convergence {tier} index guard")
    if len(values) >= 2:
        drift_coarse_to_fine = values[0][1] - values[-1][1]
        check.truth(0.0 < drift_coarse_to_fine < 0.01,
                    "coarse-to-ultra-fine drift is positive and below 0.01 s",
                    f"{drift_coarse_to_fine:.6f} s")
        monotone = all(values[i][1] >= values[i + 1][1] - 1e-9 for i in range(len(values) - 1))
        check.truth(monotone, "ladder is monotonically non-increasing")


def check_benchmark(check: L.Checker, work: Path, threads: int) -> None:
    rows = L.read_csv_rows(L.EXPECTED / "benchmark_first_order.csv")
    print("\n--- unified first-order benchmark (analytic single-ball union) ---")
    totals = {}
    for row in rows:
        sol = L.load_solution_file(row["solution_file"])
        plan = L.write_plan(sol, work / f"bench_{row['candidate']}.txt")
        res = L.run_solver(plan, work / f"bench_{row['candidate']}.json", t1_only=True)
        tot = res["total"]
        totals[row["candidate"]] = tot["T1_analytic"]
        label = row["candidate"]
        print(f"  {label:3s}: M1={res['targets']['M1']['T1_analytic']:.9f} "
              f"M2={res['targets']['M2']['T1_analytic']:.9f} "
              f"M3={res['targets']['M3']['T1_analytic']:.9f} "
              f"total={tot['T1_analytic']:.9f}")
        for m in ("M1", "M2", "M3"):
            check.close(res["targets"][m]["T1_analytic"], float(row[f"{m}_s"]), TOL,
                        f"{label} {m} unified first-order")
        check.close(tot["T1_analytic"], float(row["unified_total_s"]), TOL,
                    f"{label} unified total")
    if {"P0", "B1"} <= set(totals):
        delta = totals["P0"] - totals["B1"]
        ratio = L.paper_percent(delta, totals["B1"])
        check.close(delta, 11.447661, 1e-6, "P0-B1 gap")
        check.truth(abs(ratio - 30.723634) < 1e-6,
                    "P0-B1 gap as percentage of B1 (six-decimal convention)",
                    f"{ratio:.6f} %")


# ---------------------------------------------------------------------------
# stored-window assembly (pure Python, mirrors the frozen evaluator)
# ---------------------------------------------------------------------------

# Start orders of the frozen multi-start assembly. Recorded as data so the run is
# identical on every machine and does not depend on a random-number implementation.
HIERARCHICAL_ORDERS = [
    [0, 1, 2, 3, 4], [4, 3, 2, 1, 0], [2, 4, 3, 0, 1], [4, 1, 2, 0, 3],
    [0, 2, 3, 4, 1], [3, 2, 0, 1, 4], [4, 2, 1, 3, 0], [4, 0, 3, 2, 1],
]
LADDER_ORDER = [2, 4, 3, 1, 0]
PLATFORMS = ["FY1", "FY2", "FY3", "FY4", "FY5"]


class Assembly:
    """Joint stored-window evaluator over the shipped platform-level pool.

    A joint union computed inside a greedy or ascent feasibility check counts as
    one evaluation; the incumbent objective already in hand is not re-charged.
    This is the accounting used by the frozen ladder, which is why its first
    stage costs exactly one evaluation.
    """

    def __init__(self, pool: dict, k: int):
        self.own = [[sum(r["imlen"]) for r in pool[u]] for u in PLATFORMS]
        self.frames = [[[tuple(seg) for seg in r["im"]] for r in pool[u]] for u in PLATFORMS]
        self.sizes = [len(pool[u]) for u in PLATFORMS]
        if any(k > m for m in self.sizes):
            raise SystemExit(f"[FAIL] shortlist size {k} exceeds a platform candidate list")
        self.short = [
            sorted(range(self.sizes[u]), key=lambda c, u=u: (-self.own[u][c], c))[:k]
            for u in range(5)
        ]
        self.evals = 0

    def union(self, idx) -> float:
        """Joint stored-window length of the platforms assigned so far.

        An entry of -1 means "not yet assigned"; it contributes nothing. Python
        would otherwise interpret it as the last record in the list.
        """
        total = 0.0
        for m in range(3):
            segs = []
            for u in range(5):
                if idx[u] < 0:
                    continue
                segs.extend(self.frames[u][idx[u]][m])
            if not segs:
                continue
            segs.sort()
            end = -1e18
            length = 0.0
            for s, e in segs:
                if e <= end:
                    continue
                length += e - s if s > end else e - end
                end = max(end, e)
            total += length
        return total

    def scored(self, idx) -> float:
        self.evals += 1
        return self.union(idx)

    def greedy_joint(self, seed_order):
        cur = [-1] * 5
        best = -1.0
        for u in seed_order:
            bc, bj = None, -1.0
            for c in self.short[u]:
                cur[u] = c
                j = self.scored(cur)
                if j > bj:
                    bj, bc = j, c
            cur[u] = bc
            best = bj
        return cur, best

    def greedy_own(self, seed_order):
        cur = [-1] * 5
        for u in seed_order:
            cur[u] = max(self.short[u], key=lambda c, u=u: self.own[u][c])
        return cur

    def one_opt(self, current, seed_order, rounds=3, tol=1e-9):
        cur = list(current)
        j = self.union(cur)
        for _ in range(rounds):
            improved = False
            for u in seed_order:
                base, bc, bj = cur[u], cur[u], j
                for c in self.short[u]:
                    if c == base:
                        continue
                    cur[u] = c
                    jc = self.scored(cur)
                    if jc > bj + tol:
                        bj, bc = jc, c
                cur[u] = bc
                if bc != base and bj > j + tol:
                    j, improved = bj, True
            if not improved:
                break
        return cur, j

    def two_opt(self, current, top=64, rounds=1, tol=1e-9):
        cur = list(current)
        j = self.union(cur)
        for _ in range(rounds):
            improved = False
            for a in range(5):
                cand_a = sorted(set([cur[a]] + self.short[a][:top]))
                for b in range(a + 1, 5):
                    cand_b = sorted(set([cur[b]] + self.short[b][:top]))
                    best = (cur[a], cur[b], j)
                    ca0, cb0 = cur[a], cur[b]
                    for ca in cand_a:
                        cur[a] = ca
                        for cb in cand_b:
                            cur[b] = cb
                            jc = self.scored(cur)
                            if jc > best[2] + tol:
                                best = (ca, cb, jc)
                    cur[a], cur[b] = ca0, cb0
                    if best[2] > j + tol:
                        cur[a], cur[b], j = best[0], best[1], best[2]
                        improved = True
            if not improved:
                break
        return cur, j

    def ladder(self, seed_order=None):
        seed_order = list(seed_order or LADDER_ORDER)
        stages = []
        idx = self.greedy_own(seed_order)
        stages.append({"stage": "S0_own_total", "J_s": self.scored(idx), "evals": self.evals})
        idx, j1 = self.greedy_joint(seed_order)
        stages.append({"stage": "S1_union_greedy", "J_s": j1, "evals": self.evals})
        idx, j2 = self.one_opt(idx, seed_order)
        stages.append({"stage": "S2_one_opt", "J_s": j2, "evals": self.evals})
        idx, j3 = self.two_opt(idx)
        stages.append({"stage": "S3_two_opt", "J_s": j3, "evals": self.evals})
        return idx, j3, stages

    def hierarchical(self, orders=None):
        """Multi-start greedy + 1-opt, then one 2-opt pass.

        ``orders`` may be a list of seed orders or a single order (a list of five
        platform indices), which is what the ladder callers pass.
        """
        if orders is None:
            orders = HIERARCHICAL_ORDERS
        elif orders and isinstance(orders[0], int):
            orders = [orders]
        orders = [list(o) for o in orders]
        best = None
        for seed_order in orders:
            idx, _ = self.greedy_joint(seed_order)
            idx, j = self.one_opt(idx, seed_order)
            if best is None or j > best[1]:
                best = (idx, j)
        idx, j = self.two_opt(best[0], rounds=1)
        return idx, j, self.evals


def check_pool(check: L.Checker, work: Path, threads: int) -> None:
    print("\n--- platform-level pool, proxy ladder and hierarchical assembly ---")
    manifest = L.load_json(L.repo_path("data", "pool", "pool_manifest.json"))
    check.equal(L.sha256_of(L.POOL), manifest["artifact_sha256"], "pool artefact sha256")
    pool = L.load_pool()
    check.equal(sorted(pool), PLATFORMS, "pool platforms")
    for u, recs in pool.items():
        check.equal(len(recs), 5000, f"{u} candidate count")
    stats = manifest["source_library_statistics"]
    check.equal(stats["records"], 251484, "single-bomb library record count")
    check.close(stats["mean_duration_s"], 2.646378145870115, 1e-12, "library mean duration")
    check.close(stats["median_duration_s"], 2.555938, 1e-12, "library median duration")
    check.close(stats["max_duration_s"], 4.587437, 1e-12, "library max duration")
    check.equal(stats["count_at_least_5_s"], 0, "library entries of at least 5 s")

    expected = L.load_json(L.EXPECTED / "proxy_ladder.json")

    import time

    # The paper reports the three-seed mean of each ladder stage, so the mean is what
    # this gate asserts; the per-seed values are printed for traceability.
    t0 = time.perf_counter()
    per_seed = []
    for seed_order in expected["ladder_seed_orders"]:
        asm = Assembly(pool, k=expected["K"])
        _idx, _j, stages = asm.ladder(seed_order)
        per_seed.append(stages)
    ladder_s = time.perf_counter() - t0
    names = [s["stage"] for s in per_seed[0]]
    means = {name: sum(stage_set[i]["J_s"] for stage_set in per_seed) / len(per_seed)
             for i, name in enumerate(names)}
    for i, name in enumerate(names):
        values = [stage_set[i]["J_s"] for stage_set in per_seed]
        print(f"  ladder {name:16s} seeds=" + " ".join(f"{v:.6f}" for v in values)
              + f"  mean={means[name]:.6f}")
    for name in names:
        want = expected["stages"][name]
        check.close(means[name], want["J_s"], TOL,
                    f"ladder {name} three-seed mean J")
        check.equal(per_seed[0][names.index(name)]["evals"], want["evals"],
                    f"ladder {name} evaluations (seed 0)")
        check.equal(want["seeds"], len(per_seed), f"ladder {name} seed count")
    print(f"  ladder wall clock for {len(per_seed)} seeds: {ladder_s:.2f} s")

    asm = Assembly(pool, k=expected["K"])
    t0 = time.perf_counter()
    idx, j_h, evals = asm.hierarchical()
    hier_s = time.perf_counter() - t0
    print(f"  hierarchical assembly: evals={evals} J={j_h:.6f} wall={hier_s:.2f} s")
    check.close(j_h, expected["hierarchical"]["J_s"], TOL, "hierarchical stored-window J")
    check.equal(evals, expected["hierarchical"]["evaluations"], "hierarchical evaluation count")
    # The ladder is a mechanism ablation that follows ONE seed order through S0->S3; the
    # assembly restarts greedy + 1-opt from eight orders and takes one 2-opt pass. On this
    # pool the per-order optima span 44.482502..46.242690, and the assembly lands at
    # 46.132625, i.e. better than the ladder's own order but not better than the best of
    # all three ladder seeds. Assert the facts that hold rather than an ordering that
    # does not exist, and state the gap explicitly so the table cannot be over-read.
    ladder_endpoints = [stage_set[names.index("S3_two_opt")]["J_s"] for stage_set in per_seed]
    check.truth(j_h > min(ladder_endpoints) - TOL,
                "assembly improves on the weakest ladder order",
                f"{j_h:.6f} vs worst {min(ladder_endpoints):.6f}")
    check.truth(j_h <= max(ladder_endpoints) + TOL,
                "assembly does not exceed the best ladder order on this pool",
                f"{j_h:.6f} vs best {max(ladder_endpoints):.6f}")
    check.note("the ladder and the assembly are two different searches, not a nested "
               "sequence: the ladder changes one mechanism at a time along a fixed order, "
               "the assembly explores eight orders. Their endpoints are comparable in "
               "magnitude but neither bounds the other in general.")

    plan = work / "assembled.txt"
    plan.write_text(assembly_plan(pool, idx), encoding="utf-8")
    res = L.run_solver(plan, work / "assembled_medium.json", tier="medium", threads=threads)
    tot = res["total"]
    print(f"  assembled plan, physical re-evaluation (medium tier): "
          f"T1={tot['T1']:.6f} T2={tot['T2']:.6f} T_full={tot['T_full']:.6f} s")
    check.close(tot["T_full"], expected["assembled_T_full_medium_s"], TOL,
                "assembled plan physical T_full")
    check.truth(bool(res["checks"]["index_guard_passed"]), "assembled plan index guard")
    check.note("the stored-window proxy J is a time-interval quantity, not the physical "
               "T_full; only the monotone ladder improvement is claimed")


def assembly_plan(pool: dict, idx: list[int]) -> str:
    cfg = L.load_config()
    lines = ["# plan assembled from the shipped platform-level pool"]
    lines.extend(L.plan_header(cfg))
    starts = {p["id"]: p["start_m"] for p in cfg["platforms"]}
    for u, c in zip(PLATFORMS, idx):
        rec = pool[u][c]
        coords = " ".join(repr(v) for v in starts[u])
        lines.append(f"uav {u} {coords} {rec['theta']!r} {rec['v']!r}")
    for u, c in zip(PLATFORMS, idx):
        rec = pool[u][c]
        for j, (td, tf, _missile) in enumerate(rec["bombs"], start=1):
            lines.append(f"bomb {u} {j} {td!r} {tf!r}")
    return "\n".join(lines) + "\n"


def check_docs(check: L.Checker, work: Path, threads: int) -> None:
    """Assert that every document quotes the numbers the data actually holds.

    A number can be right in results_expected/ and wrong in a README; that is exactly
    the failure this gate exists to catch, so the documents are parsed as data.
    """
    import re

    print("\n--- documentation consistency ---")
    ladder = L.load_json(L.EXPECTED / "proxy_ladder.json")
    witnesses = {r["witness"]: r for r in L.read_csv_rows(L.EXPECTED / "high_order_witnesses.csv")}
    solutions = {cid: L.load_solution(cid) for cid in witnesses}
    labels = {cid: L.bomb_labels(solutions[cid], solutions[cid]["witness_check"]["subset_bomb_indices"])
              for cid in witnesses}

    docs = {name: L.repo_path(name).read_text(encoding="utf-8")
            for name in ("README.md", "README_CN.md", "docs/REPRODUCIBILITY.md")}

    def trim(value: str) -> str:
        return value.rstrip("0").rstrip(".") if "." in value else value

    # Every witness's T_k must appear with its published digits wherever the doc
    # tabulates that witness.
    for name, text in docs.items():
        for cid, row in witnesses.items():
            if cid not in text:
                continue
            check.truth(trim(row["T_k_s"]) in text,
                        f"{name} quotes {cid} T_k with its published digits",
                        trim(row["T_k_s"]))

    # The ladder table must quote the three-seed means, not one seed's endpoint.
    for name, text in docs.items():
        if "S1" not in text:
            continue
        for stage in ("S1_union_greedy", "S2_one_opt", "S3_two_opt"):
            want = f"{ladder['stages'][stage]['J_s']:.6f}"
            check.truth(want in text,
                        f"{name} quotes the three-seed mean for {stage}", want)

    # Every witness label pair must appear in the README tables that list witnesses.
    for cid in witnesses:
        joined = " ".join(labels[cid])
        for name in ("README.md", "docs/REPRODUCIBILITY.md"):
            text = docs[name]
            if cid not in text:
                continue
            alt = joined.replace(" ", ", ") if name.endswith(".md") else joined
            check.truth(alt in text or joined in text,
                        f"{name} lists the covering balls for {cid}", joined)


def check_full(check: L.Checker, work: Path, threads: int) -> None:
    print("\n--- full pipeline timing ---")
    import time

    t0 = time.perf_counter()
    for pid in ("P0", "P1", "P2"):
        sol = L.load_solution(pid)
        L.run_solver(L.write_plan(sol, work / f"full_{pid}.txt"),
                     work / f"full_{pid}.json", tier="fine", threads=threads)
    fine = time.perf_counter() - t0
    check.truth(fine > 0.0, "fine-tier triplicate ran", f"{fine:.2f} s")
    per_eval = fine / 3.0
    print(f"  fine tier: {per_eval:.3f} s per evaluation on this machine")
    check.note("reported engineering timings depend on the host and are not asserted")


# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suite", default="all",
                    choices=["all", "main", "witness", "convergence", "benchmark", "pool",
                             "docs", "timing"])
    ap.add_argument("--tier", default="fine", choices=["fine"],
                    help="tier for the main-scheme table; results_expected/ holds fine "
                         "values, and the convergence suite asserts the other tiers")
    ap.add_argument("--threads", type=int, default=L.default_threads())
    ap.add_argument("--keep-work", action="store_true",
                    help="leave the temporary directory in place for inspection")
    args = ap.parse_args(argv)

    L.require_solver()
    work = Path(tempfile.mkdtemp(prefix="tsa-verify-"))
    print(L.banner(f"numeric regression · suite={args.suite} · threads={args.threads}"))
    print(L.hardware_report())
    # The regression gate prints every assertion: its purpose is evidence, not brevity.
    check = L.Checker("numeric regression", verbose=True)
    try:
        suites = (["main", "witness", "convergence", "benchmark", "pool", "docs"]
                  if args.suite == "all" else [args.suite])
        tiers = [args.tier]
        for name in suites:
            if name == "main":
                check_main(check, work, args.threads, tiers)
            elif name == "witness":
                check_witness(check, work, args.threads)
            elif name == "convergence":
                check_convergence(check, work, args.threads)
            elif name == "benchmark":
                check_benchmark(check, work, args.threads)
            elif name == "pool":
                check_pool(check, work, args.threads)
            elif name == "docs":
                check_docs(check, work, args.threads)
            elif name == "timing":
                check_full(check, work, args.threads)
    finally:
        if args.keep_work:
            print(f"\nwork directory kept at {work}")
        else:
            import shutil

            shutil.rmtree(work, ignore_errors=True)
    return check.finish()


if __name__ == "__main__":
    sys.exit(main())
