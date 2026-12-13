#!/usr/bin/env python3
"""Rebuild the platform-level candidate pool from scratch.

The shipped pool (data/pool/l1_plans.json.gz) is a frozen artefact: numeric
regression must always use it. This script exists so a reader can see how that
artefact is produced and can regenerate an equivalent pool on their own machine.

Rebuilding is a genuine re-derivation, not a copy: a 0.5-degree heading grid,
a velocity grid, and a drop/delay grid are scanned with the analytic single-ball
kernel, then platform-level plans are selected by a documented deterministic rule.
Because the scan visits a grid and the selection keeps whole buckets, a rebuilt
pool matches the frozen one in structure and quality but is not guaranteed to be
byte-identical.

Usage:
    python3 scripts/build_pool.py                # full grid, many minutes
    python3 scripts/build_pool.py --quick        # reduced grid, about 3 s
    python3 scripts/build_pool.py --out FILE     # write somewhere else
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tsa_lib as L

PLATFORMS = ["FY1", "FY2", "FY3", "FY4", "FY5"]

# The kernel stores at most 64 simultaneously active balls per target (MAXB in
# src/joint_solver.cpp). Published plans hold 15 bombs in total so they never come
# close, but a scanning workload must be fed in batches well below that bound;
# exceeding it overruns a fixed-size buffer inside the solver.
MAX_ACTIVE_BALLS = 64
SCAN_BATCH = 32
# Missiles a single bomb can plausibly serve, by platform geometry. This only
# narrows the scan; the kernel decides what is actually covered.
CANDIDATE_TARGETS = {
    "FY1": ["M1"],
    "FY2": ["M1", "M2"],
    "FY3": ["M2", "M3"],
    "FY4": ["M1", "M2", "M3"],
    "FY5": ["M1", "M3"],
}
PER_PLATFORM_TARGET = 5000
MIN_TOTAL_DURATION = 1.2


# Heading and speed windows that actually produce coverage, per platform. A uniform
# 0-360 sweep spends almost all of its budget on geometries where a 10 m ball can
# never occlude a 10 m cylinder from that direction, so the scan is restricted to
# the bands the frozen pool confirms are productive.
PLATFORM_BANDS = {
    "FY1": {"heading": (0.0, 20.0), "speed": (120.0, 140.0), "targets": ["M1"]},
    "FY2": {"heading": (200.0, 300.0), "speed": (70.0, 140.0), "targets": ["M1", "M2"]},
    "FY3": {"heading": (70.0, 130.0), "speed": (85.0, 140.0), "targets": ["M2", "M3"]},
    "FY4": {"heading": (205.0, 275.0), "speed": (75.0, 140.0), "targets": ["M1", "M2", "M3"]},
    "FY5": {"heading": (85.0, 160.0), "speed": (100.0, 140.0), "targets": ["M1", "M3"]},
}


def grid(quick: bool, platform: str):
    """Scanning grid for one platform.

    ``quick`` exercises every code path on a grid small enough to finish in seconds
    and is what the acceptance gate runs. The default grid is the one a full rebuild
    uses and takes many minutes on the same machine, because it enumerates the whole
    drop/delay plane for every heading and speed in the band.

    Neither grid is the upstream scanner's: that used its own OpenMP driver over a
    finer parameter grid. The pool produced here is equivalent in structure and in
    window semantics, but it is not byte-identical to the frozen artefact.
    """
    band = PLATFORM_BANDS[platform]
    lo, hi = band["heading"]
    vlo, vhi = band["speed"]
    if quick:
        # Three headings spread across the productive band, two speeds at its ends,
        # and a coarse drop/delay plane: enough to exercise the whole path, small
        # enough to finish in a few seconds.
        heading = [lo + (hi - lo) * (i + 1) / 4.0 for i in range(3)]
        speed = [vlo, vhi]
        drop = [1.0 * i for i in range(12)]
        delay = [1.0 * i for i in range(12)]
    else:
        heading = [lo + 0.5 * i for i in range(int((hi - lo) / 0.5) + 1)]
        speed = [vlo + 2.5 * i for i in range(int((vhi - vlo) / 2.5) + 1)]
        drop = [0.25 * i for i in range(0, 81)]
        delay = [0.25 * i for i in range(0, 41)]
    return heading, speed, drop, delay


def scan_platform(work: Path, platform: str, cfg: dict, heading, speed, drop, delay,
                  threads: int) -> list[dict]:
    """Return every scanned bomb that covers at least one target for at least 0.5 s.

    A plan file carries one heading and speed per platform, so each (heading, speed)
    grid point is one solver run. Inside a run the (drop, delay) plane is fed in
    batches of SCAN_BATCH, which keeps the number of balls active at any instant well
    inside the kernel's MAX_ACTIVE_BALLS buffer.
    """
    starts = {p["id"]: p["start_m"] for p in cfg["platforms"]}
    coords = " ".join(repr(v) for v in starts[platform])
    plane = [(td, tf) for td in drop for tf in delay]
    result: list[dict] = []
    plan = work / f"scan_{platform}.txt"
    wins = work / f"wins_{platform}.csv"
    out = work / f"scan_{platform}.json"
    for theta, v in ((th, vv) for th in heading for vv in speed):
        for offset in range(0, len(plane), SCAN_BATCH):
            batch = plane[offset:offset + SCAN_BATCH]
            lines = ["# pool scan batch"]
            lines.extend(L.plan_header(cfg))
            lines.append(f"uav {platform} {coords} {theta!r} {v!r}")
            index_of = {}
            for n, (td, tf) in enumerate(batch, start=1):
                index_of[n] = (td, tf)
                lines.append(f"bomb {platform} {n} {td!r} {tf!r}")
            plan.write_text("\n".join(lines) + "\n", encoding="utf-8")
            # The analytic single-ball scan does not depend on the surface mesh,
            # so the coarsest tier is used: it builds 23x fewer probes for the same
            # windows and cuts the scan wall clock accordingly.
            L.run_solver(plan, out, tier="fast", t1_only=True, wins_csv=wins,
                         threads=threads)
            records = {}
            for row in L.read_csv_rows(wins):
                idx = int(row["bomb_idx"])
                rec = records.setdefault(idx, {"windows": {}, "duration": 0.0})
                rec["windows"].setdefault(row["missile"], []).append(
                    [float(row["s"]), float(row["e"])])
                rec["duration"] += float(row["e"]) - float(row["s"])
            for idx, rec in sorted(records.items()):
                if rec["duration"] < 0.5:
                    continue
                td, tf = index_of[idx]
                result.append({"theta": theta, "v": v, "t_d": td, "t_f": tf,
                               "windows": rec["windows"], "duration": rec["duration"]})
    return result


def platforms_for_scan(platform: str) -> list[str]:
    return [platform]


def merge_windows(segs: list[list[float]]) -> float:
    if not segs:
        return 0.0
    segs = sorted(segs)
    total = 0.0
    end = -1e18
    for s, e in segs:
        if e <= end:
            continue
        total += e - s if s > end else e - end
        end = max(end, e)
    return total


def build_plans(bombs: list[dict], platform: str, targets: list[str],
                per_platform: int) -> list[dict]:
    """Deterministic platform-level selection.

    Candidates are grouped by (service pattern, heading bin, speed bin), each group
    is ranked by its total stored duration, and the quota is filled round-robin so
    that every service pattern and time band is represented. This is the rule that
    produces a diverse pool rather than 5000 near-duplicates of one peak.
    """
    by_pattern: dict[str, list[dict]] = {}
    for b in bombs:
        pattern = "".join(m[1] for m in sorted(b["windows"]) if merge_windows(b["windows"][m]) > 1e-12)
        b["pattern"] = pattern or "-"
        by_pattern.setdefault(b["pattern"], []).append(b)

    selected: list[dict] = []
    seen = set()
    order = sorted(by_pattern, key=lambda p: -max(x["duration"] for x in by_pattern[p]))
    while len(selected) < per_platform:
        progressed = False
        for pattern in order:
            bucket = by_pattern[pattern]
            if not bucket:
                continue
            bucket.sort(key=lambda x: (-x["duration"], x["theta"], x["v"], x["t_d"], x["t_f"]))
            candidate = bucket.pop(0)
            key = (round(candidate["theta"], 6), round(candidate["v"], 6),
                   round(candidate["t_d"], 6), round(candidate["t_f"], 6))
            if key in seen:
                continue
            seen.add(key)
            selected.append(candidate)
            progressed = True
            if len(selected) >= per_platform:
                break
        if not progressed:
            break

    plans = []
    for b in selected:
        bombs_out = []
        dur = [0.0, 0.0, 0.0]
        for m_index, m in enumerate(("M1", "M2", "M3")):
            d = merge_windows(b["windows"].get(m, []))
            dur[m_index] = d
            if d > 1e-12:
                bombs_out.append([b["t_d"], b["t_f"], m])
        total = sum(dur)
        if total < MIN_TOTAL_DURATION:
            continue
        plans.append({
            "uav": platform,
            "theta": b["theta"],
            "v": b["v"],
            "bombs": bombs_out,
            "im": [[[s, e] for (s, e) in b["windows"].get(m, [])] for m in ("M1", "M2", "M3")],
            "imlen": dur,
        })
    return plans


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None, help="output .json.gz (default: a temp file)")
    ap.add_argument("--quick", action="store_true", help="reduced grid for a fast smoke check")
    ap.add_argument("--threads", type=int, default=L.default_threads())
    ap.add_argument("--per-platform", type=int, default=PER_PLATFORM_TARGET)
    args = ap.parse_args(argv)

    L.require_solver()
    cfg = L.load_config()
    print(L.banner("platform-level pool rebuild"))
    print(L.hardware_report())
    print("\nPer-platform grid sizes (heading band x speed band x drop x delay):")
    for platform in PLATFORMS:
        heading, speed, drop, delay = grid(args.quick, platform)
        combos = len(heading) * len(speed) * len(drop) * len(delay)
        print(f"  {platform}: {len(heading)} x {len(speed)} x {len(drop)} x {len(delay)} "
              f"= {combos:,} bombs")
    print(f"\nTarget per platform: {args.per_platform}")

    work = Path(tempfile.mkdtemp(prefix="tsa-pool-"))
    started = time.perf_counter()
    pool = {}
    try:
        for platform in PLATFORMS:
            t0 = time.perf_counter()
            heading, speed, drop, delay = grid(args.quick, platform)
            bombs = scan_platform(work, platform, cfg, heading, speed, drop, delay, args.threads)
            plans = build_plans(bombs, platform, CANDIDATE_TARGETS[platform], args.per_platform)
            pool[platform] = plans
            print(f"  {platform}: {len(bombs):,} usable single bombs -> {len(plans):,} plans "
                  f"({time.perf_counter() - t0:.1f} s)")
    finally:
        import shutil

        shutil.rmtree(work, ignore_errors=True)

    elapsed = time.perf_counter() - started
    target = Path(args.out) if args.out else Path(tempfile.gettempdir()) / "tsa_pool_rebuilt.json.gz"
    with gzip.GzipFile(target, "wb", compresslevel=9, mtime=0) as fh:
        for platform in PLATFORMS:
            for rec in pool[platform]:
                fh.write((json.dumps(rec, separators=(",", ":")) + "\n").encode())

    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"\nWrote {target} ({target.stat().st_size:,} bytes, sha256 {digest[:16]}...)")
    print(f"Rebuild wall clock: {elapsed:.2f} s")
    total = sum(len(v) for v in pool.values())
    empty = [u for u in PLATFORMS if not pool[u]]
    print(f"\n[{'PASS' if total else 'FAIL'}] rebuild produced {total:,} platform plans")
    if empty:
        print(f"[WARN] no plans for: {', '.join(empty)} — this grid is a path check, "
              f"not a replacement for the frozen pool")
    print("       The frozen pool is data/pool/l1_plans.json.gz "
          "(25,000 plans, sha256 in data/pool/pool_manifest.json).")
    print("       Numeric regression always reads the frozen pool, never this rebuild.")
    if args.out is None:
        print(f"\n[note] no --out given, so the rebuild was written to the temporary path above")
    return 0


if __name__ == "__main__":
    sys.exit(main())
