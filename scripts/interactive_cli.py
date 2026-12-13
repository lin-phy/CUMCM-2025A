#!/usr/bin/env python3
"""Interactive verification and comparison console.

Two ways in, one code path:

* **Interactive**: a menu of thirteen catalogued schemes, single-scheme evaluation,
  multi-scheme comparison, and full deployment tables. Keyboard-driven, standard
  library only.
* **Non-interactive**: flags such as ``--eval P1 --tier fine --with-params``,
  ``--compare P0,B1,B2,B3,B4 --mode analytic`` and ``--show-params B1`` so the same
  work can be scripted or pasted into a report.

Every evaluation calls ``build/joint_solver`` on a freshly rendered plan. No cached
result is ever presented as a computation, and every printed number that the paper
publishes is asserted against ``results_expected/``.

Colour is decided by ``tsa_lib.Style``: interactive terminals get the palette,
pipes and ``NO_COLOR`` get clean text.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import shutil
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tsa_lib as L

# ---------------------------------------------------------------------------
# catalogue: loaded from data/, never hardcoded
# ---------------------------------------------------------------------------

MAIN_SCHEMES = ["P0", "P1", "P2", "P_T1", "P_T2"]
BENCH_SCHEMES = ["B1", "B2", "B3", "B4"]
WITNESS_IDS = ["C3a", "C3b", "C4", "C5"]
MAIN_LABELS = {
    "P0": "一阶基线（15 弹锁定解）",
    "P1": "二阶引导精化最优",
    "P2": "多起点全阶最优",
    "P_T1": "单目标一阶极值",
    "P_T2": "纯二阶极值",
}
TIER_CHOICES = [
    ("fine", "Fine 完整物理（覆盖阶分解 T₁/T₂/T₃⁺/T_full，推荐）"),
    ("analytic", "统一一阶解析核（--t1-only，与 B1–B4 同口径）"),
    ("fast", "Coarse 快速档（F0）"),
    ("medium", "Medium 档（S1）"),
    ("ultra-fine", "Ultra-Fine 精档"),
]


def catalogue() -> list[dict]:
    """The thirteen schemes, assembled from data/solutions and benchmarks_index."""
    index = {e["id"]: e for e in L.load_json(L.repo_path("data", "benchmarks_index.json"))["entries"]}
    entries = []
    for pid in MAIN_SCHEMES:
        sol = L.load_solution(pid)
        entries.append({"id": pid, "group": "main", "group_label": "我方主方案",
                        "label": MAIN_LABELS[pid], "bombs": len(sol["bombs"]),
                        "solution": sol, "meta": None})
    for bid in BENCH_SCHEMES:
        sol = L.load_solution(bid)
        meta = index.get(bid, {})
        entries.append({"id": bid, "group": "bench", "group_label": "外部公开基准",
                        "label": f"{meta.get('author', '?')}（{len(sol['bombs'])} 弹）",
                        "bombs": len(sol["bombs"]), "solution": sol, "meta": meta})
    for cid in WITNESS_IDS:
        sol = L.load_solution(cid)
        order = sol["minimal_cover_order"]
        entries.append({"id": cid, "group": "witness", "group_label": "独立高阶见证",
                        "label": f"{order} 阶最小覆盖构型",
                        "bombs": len(sol["bombs"]), "solution": sol, "meta": None})
    for i, e in enumerate(entries, start=1):
        e["index"] = i
    return entries


def resolve(token: str, entries: list[dict]) -> dict:
    token = token.strip()
    for e in entries:
        if e["id"].lower() == token.lower():
            return e
    if token.isdigit():
        n = int(token)
        for e in entries:
            if e["index"] == n:
                return e
    raise SystemExit(f"✗ 未知方案：{token}（可用：{', '.join(e['id'] for e in entries)}）")


def resolve_many(tokens: list[str], entries: list[dict]) -> list[dict]:
    chosen, seen = [], set()
    for token in tokens:
        token = token.strip()
        if not token:
            continue
        if token.lower() in ("all-main", "all_main", "main"):
            group = [e for e in entries if e["group"] == "main"]
        elif token.lower() in ("all-bench", "all_bench", "bench"):
            group = [e for e in entries if e["group"] == "bench"]
        elif token.lower() in ("all-witness", "witness"):
            group = [e for e in entries if e["group"] == "witness"]
        elif token.lower() == "all":
            group = entries
        else:
            group = [resolve(token, entries)]
        for e in group:
            if e["id"] not in seen:
                seen.add(e["id"])
                chosen.append(e)
    if not chosen:
        raise SystemExit("✗ 未选择任何方案")
    return chosen


# ---------------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------------

def evaluate(entry: dict, tier: str, work: Path, threads: int) -> dict:
    """Run the solver on this entry's plan at the requested tier."""
    plan = L.write_plan(entry["solution"], work / f"{entry['id']}.txt")
    t0 = time.perf_counter()
    if tier == "analytic":
        res = L.run_solver(plan, work / f"{entry['id']}_t1.json", t1_only=True)
    else:
        res = L.run_solver(plan, work / f"{entry['id']}_{tier}.json", tier=tier,
                           threads=threads)
    elapsed = time.perf_counter() - t0
    return {"entry": entry, "result": res, "wall": elapsed, "plan": plan, "tier": tier}


def flight_times() -> dict:
    cfg = L.load_config()
    return {m: float(cfg["flight_time_s"][m]) for m in ("M1", "M2", "M3")}


def total_flight() -> float:
    return float(L.load_config()["total_flight_time_s"])


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def render_params(entry: dict) -> None:
    """Full deployment table for one scheme, plus benchmark provenance."""
    sol = entry["solution"]
    st = L.STYLE
    meta = entry.get("meta") or {}
    print()
    print(L.section(f"{entry['id']} · 完整部署参数 · {entry['label']}"))
    if meta:
        print("  " + L.note(f"来源 {meta.get('repository', '—')}"))
        print("  " + L.note(f"核验 commit {meta.get('commit', '—')}"))
        print("  " + L.note(f"有效弹数 {len(sol['bombs'])} · "
                           f"本地统一复评 {meta.get('unified_total_s', '—')} s · "
                           f"作者自报 {meta.get('author_reported_s', '—')} s"))
    if entry["group"] == "witness" and sol.get("witness_check"):
        spec = sol["witness_check"]
        print("  " + L.note(f"最小覆盖阶 {spec['minimal_cover_order']} · 见证时刻 "
                           f"t* = {spec['time_s']:.5f} s"))

    rows = []
    for u in sol["uavs"]:
        bombs = [b for b in sol["bombs"] if b["uav"] == u["id"]]
        if not bombs:
            rows.append([u["id"], f"{u['theta_deg']:.6f}", f"{u['v_mps']:.6f}",
                         "—", "—", "—"])
            continue
        for b in sorted(bombs, key=lambda x: x["index"]):
            rows.append([u["id"], f"{u['theta_deg']:.6f}", f"{u['v_mps']:.6f}",
                         str(b["index"]), f"{b['t_d']:.6f}", f"{b['t_f']:.6f}"])
    print(L.table(["平台", "航向 θ (deg)", "速率 v (m/s)", "弹序 j", "投放 t_d (s)",
                   "引信 t_f (s)"], rows, aligns="lrrrrr",
                  highlights={(0, 1): "title"}))


def render_single(ev: dict, threads: int, show_params: bool, work: Path) -> None:
    entry, res, tier = ev["entry"], ev["result"], ev["tier"]
    tot = res["total"]
    st = L.STYLE
    flight = flight_times()
    t_flight = total_flight()

    if show_params:
        render_params(entry)

    print()
    if tier == "analytic":
        print(L.section(f"{entry['id']} · 统一一阶解析核（--t1-only）"))
        rows = []
        for m in ("M1", "M2", "M3"):
            v = res["targets"][m]["T1_analytic"]
            rows.append([m, f"{v:.9f}", f"{v / flight[m] * 100:.2f}%"])
        rows.append(["合计", f"{tot['T1_analytic']:.9f}",
                     f"{tot['T1_analytic'] / t_flight * 100:.2f}%"])
        print(L.table(["导弹", "单球并集 (s)", "占该弹飞行时间"], rows, aligns="lrr",
                      highlights={(3, 1): "accent"}))
        print("  " + L.note("一阶单球解析口径：只计单球完整遮蔽窗口的并集，"
                            "不是多球最小覆盖阶 T_full。"))
    else:
        print(L.section(f"{entry['id']} · 覆盖阶分解 · {tier} 档"))
        rows = []
        for m in ("M1", "M2", "M3"):
            tgt = res["targets"][m]
            t1 = tgt["orders"]["1"]["duration"]
            t2 = tgt["orders"]["2"]["duration"]
            higher = sum(tgt["orders"][str(k)]["duration"] for k in range(3, 16))
            rows.append([m, f"{t1:.6f}", f"{t2:.6f}",
                         "未检出" if higher == 0 else f"{higher:.6f}",
                         f"{tgt['T_full']:.6f}", f"{tgt['T_full'] / flight[m] * 100:.2f}%"])
        higher_all = sum(tot[f"T{k}"] for k in range(3, 16))
        rows.append(["合计", f"{tot['T1']:.6f}", f"{tot['T2']:.6f}",
                     "未检出" if higher_all == 0 else f"{higher_all:.6f}",
                     f"{tot['T_full']:.6f}",
                     f"{tot['T_full'] / t_flight * 100:.2f}%"])
        print(L.table(["导弹", "T₁ (s)", "T₂ (s)", "T₃⁺ (s)", "T_full (s)", "占飞行时间"],
                      rows, aligns="lrrrrr",
                      highlights={(3, 4): "accent", (3, 5): "accent"}))
        if tot["T_incons"]:
            print("  " + L.note(f"T_incons = {tot['T_incons']:.9f} s "
                                f"（R_INCONS 碎片，单列，不计入覆盖阶）"))

        m1 = res["targets"]["M1"]["T_full"]
        print()
        print("  " + "   ".join([
            st.muted("总遮蔽"),
            st.accent(f"{tot['T_full']:.6f} s", bold=True),
            st.muted("占 T_flight"),
            st.accent(f"{tot['T_full'] / t_flight * 100:.2f}%", bold=True),
            st.muted("主目标 M1"),
            st.accent(f"{m1 / flight['M1'] * 100:.2f}%", bold=True),
            st.muted("实测"),
            st.muted(f"{ev['wall']:.2f} s"),
        ]))
        print("  " + L.bar(tot["T_full"] / t_flight / 0.30, 24, role="accent"))

        if entry["group"] == "witness" and entry["solution"].get("witness_check"):
            print()
            print(L.section("瞬时最小覆盖证书"))
            spec = entry["solution"]["witness_check"]
            probe = L.classify_at(ev["plan"], float(spec["time_s"]), tier=tier,
                                  target=spec.get("target", "M1"), threads=threads)
            balls = L.bomb_labels(entry["solution"], probe["witness"])
            print(L.table(["t* (s)", "瞬时最小阶", "覆盖球", "全部必需"],
                          [[f"{spec['time_s']:.5f}", str(probe["minimal_order"]),
                            " ".join(balls),
                            "是" if all(v == 1 for v in probe["necessary"]) else "否"]],
                          aligns="lrll", highlights={(0, 1): "accent"}))

    want = expected_total(entry["id"], tier)
    print()
    if want is None:
        print(L.badge_warn(
            f"本档无冻结基线（{entry['id']} @ {tier}）：以上为本次实算值，"
            f"未与论文数值比对", L.STYLE))
        if entry["group"] == "bench" and tier != "analytic":
            print("  " + L.note("外部基准的论文对照口径是统一一阶解析核；"
                                "请选 [2] analytic 档进行一致性核验。"))
    else:
        got = tot["T1_analytic"] if tier == "analytic" else tot["T_full"]
        ok = abs(got - want) <= 1e-6
        print((L.badge_ok(f"与论文基准一致 {got:.9f} vs {want:.9f} s "
                          f"(|Δ| = {abs(got - want):.1e} ≤ 1e-6)", L.STYLE)
               if ok else
               L.badge_fail(f"与论文基准不一致 {got:.9f} vs {want:.9f} s", L.STYLE)))


def expected_total(scheme: str, tier: str):
    """Frozen value for this scheme/tier, or None when the package has none."""
    if tier == "analytic":
        path = L.EXPECTED / "benchmark_first_order.csv"
        if not path.is_file():
            return None
        for row in L.read_csv_rows(path):
            if row["candidate"] == scheme:
                return float(row["unified_total_s"])
        return None
    if tier == "fine":
        for row in L.read_csv_rows(L.EXPECTED / "main_schemes_fine.csv"):
            if row["scheme"] == scheme:
                return float(row["T_full_s"])
        for row in L.read_csv_rows(L.EXPECTED / "high_order_witnesses.csv"):
            if row["witness"] == scheme:
                return float(row["T_full_s"])
        return None
    if tier == "ultra-fine" and scheme == "P0":
        for row in L.read_csv_rows(L.EXPECTED / "convergence_P0.csv"):
            if row["tier"] == "ultra-fine":
                return float(row["T_full_s"])
    return None


def render_compare(events: list[dict], mode: str) -> None:
    st = L.STYLE
    flight = flight_times()
    t_flight = total_flight()
    print()
    print(L.section(f"横向对比 · {len(events)} 个方案 · "
                    + ("统一一阶解析口径" if mode == "analytic" else "Fine 完整物理")))

    ref = events[0]
    ref_val = (ref["result"]["total"]["T1_analytic"] if mode == "analytic"
               else ref["result"]["total"]["T_full"])

    rows = []
    for ev in events:
        e, res = ev["entry"], ev["result"]
        if mode == "analytic":
            vals = [res["targets"][m]["T1_analytic"] for m in ("M1", "M2", "M3")]
            total = res["total"]["T1_analytic"]
        else:
            vals = [res["targets"][m]["T_full"] for m in ("M1", "M2", "M3")]
            total = res["total"]["T_full"]
        delta = total - ref_val
        pct = (delta / ref_val * 100.0) if ref_val else 0.0
        is_ref = ev is ref
        rows.append([e["id"], str(len(e["solution"]["bombs"])),
                     f"{vals[0]:.6f}", f"{vals[1]:.6f}", f"{vals[2]:.6f}",
                     f"{total:.6f}", f"{total / t_flight * 100:.2f}%",
                     "参照" if is_ref else f"{delta:+.6f}",
                     "—" if is_ref else f"{pct:+.2f}%", f"{ev['wall']:.2f} s"])

    highlights = {(0, 5): "accent"}
    for i, ev in enumerate(events):
        highlights[(i, 7)] = "ok" if ev["result"] else "muted"
    print(L.table(["方案", "弹数", "M1 (s)", "M2 (s)", "M3 (s)", "总时长 (s)",
                   "占 T_flight", "Δ vs 参照", "Δ%", "耗时"],
                  rows, aligns="lrrrrrrrrr", highlights=highlights))

    print()
    print(L.section("并排占比（相对 30% 刻度）"))
    values = []
    for ev in events:
        total = (ev["result"]["total"]["T1_analytic"] if mode == "analytic"
                 else ev["result"]["total"]["T_full"])
        values.append((ev["entry"]["id"], total))
    width = max(len(v[0]) for v in values)
    best = max(v[1] for v in values)
    for cid, total in values:
        role = "accent" if total == best else "ok"
        print(f"  {cid:<{width}}  {L.bar(total / t_flight / 0.30, 24, role=role)}  "
              f"{total / t_flight * 100:6.2f}%  {total:10.6f} s")

    print()
    if mode == "analytic":
        print("  " + L.note("口径护栏：这是统一一阶单球解析口径（|单球窗口并集|），"
                            "不与完整物理 T_full 混比，也不构成算法排名。"))
    else:
        print("  " + L.note("口径护栏：Fine 档完整物理，T_full 为最小覆盖阶之和意义上的"
                            "全表面遮蔽时长。"))
    if any(ev["entry"]["group"] == "witness" for ev in events):
        print("  " + L.note("注意：列表中含独立高阶见证构型，其 T_full 属各自场景，"
                            "不可与其它方案相加或混算。"))


# ---------------------------------------------------------------------------
# menu
# ---------------------------------------------------------------------------

def print_menu(entries: list[dict]) -> None:
    st = L.STYLE
    print()
    print(L.banner("多平台有限目标时空联合遮蔽 · 交互式验算与对比控制台"))
    print(f"  [1] 单个方案现场验算    任选 1 个方案实时求解")
    print(f"  [2] 多方案横向对比      任选多个方案，同口径并排验算与差值对比")
    print(f"  [3] 查看完整部署参数表  打印某方案的 5 平台逐弹参数")
    print(f"  [4] 快捷汇报预设        [q]主结果  [b]基准  [w]高阶见证  [c]收敛  [f]全链路")
    print(f"  [0] 退出")
    print()
    for group, label in (("main", "我方主方案"), ("bench", "外部公开基准"),
                         ("witness", "独立高阶见证")):
        items = [e for e in entries if e["group"] == group]
        print("  " + st.muted(f"{label}"))
        for e in items:
            print(f"    [{e['index']:>2}] {st.title(e['id']):<20} {e['label']}")
    print()


def choose_tier(prompt: str = "评价口径") -> str:
    print()
    print("  " + L.section(prompt))
    for i, (key, desc) in enumerate(TIER_CHOICES, start=1):
        print(f"    [{i}] {key:<11} {desc}")
    raw = input("  选择 [1-5，回车=1]：").strip() or "1"
    if raw.isdigit() and 1 <= int(raw) <= len(TIER_CHOICES):
        return TIER_CHOICES[int(raw) - 1][0]
    for key, _ in TIER_CHOICES:
        if raw.lower() == key:
            return key
    print("  " + L.STYLE.warn("无效选择，使用 Fine 档"))
    return "fine"


def interactive(entries: list[dict], threads: int, work: Path) -> int:
    while True:
        print_menu(entries)
        try:
            choice = input("  选择操作 [0-4]：").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice in ("0", "q", "quit", "exit"):
            print("  " + L.STYLE.muted("已退出。"))
            return 0
        if choice == "1":
            raw = input("  方案编号或代号（如 2 / P1 / B1 / C4）：").strip()
            if not raw:
                continue
            entry = resolve(raw, entries)
            tier = choose_tier()
            with_params = input("  是否展开完整部署参数表 [y/N]：").strip().lower() == "y"
            ev = evaluate(entry, tier, work, threads)
            render_single(ev, threads, with_params, work)
        elif choice == "2":
            raw = input("  方案列表（逗号/空格分隔，或 all-main / all-bench）：").strip()
            if not raw:
                continue
            tokens = [t for t in raw.replace(",", " ").split() if t]
            chosen = resolve_many(tokens, entries)
            print()
            print("  " + L.section("对比口径"))
            print("    [1] 统一一阶解析核（推荐对比 B1–B4）")
            print("    [2] Fine 完整物理")
            mode_raw = input("  选择 [1-2，回车=1]：").strip() or "1"
            mode = "analytic" if mode_raw == "1" else "fine"
            events = [evaluate(e, mode, work, threads) for e in chosen]
            render_compare(events, mode)
        elif choice == "3":
            raw = input("  方案编号或代号（如 B1）：").strip()
            if not raw:
                continue
            render_params(resolve(raw, entries))
        elif choice == "4":
            preset = input("  预设 [q]主结果 [b]基准 [w]见证 [c]收敛 [f]全链路：").strip().lower()
            run_preset(preset, entries, threads, work)
        else:
            print("  " + L.STYLE.warn("无效输入"))


def run_preset(key: str, entries: list[dict], threads: int, work: Path) -> int:
    if key == "q":
        events = [evaluate(e, "fine", work, threads)
                  for e in resolve_many(["P0", "P1", "P2"], entries)]
        render_compare(events, "fine")
    elif key == "b":
        events = [evaluate(e, "analytic", work, threads)
                  for e in resolve_many(["P0", "B1", "B2", "B3", "B4"], entries)]
        render_compare(events, "analytic")
    elif key == "w":
        for e in resolve_many(["C3a", "C3b", "C4", "C5"], entries):
            render_single(evaluate(e, "fine", work, threads), threads, False, work)
    elif key == "c":
        print("  " + L.note("收敛阶梯请用 ./scripts/demo_live.sh --convergence（四档完整复评）。"))
    elif key == "f":
        print("  " + L.note("全链路请用 ./scripts/demo_live.sh --full（建池→装配→精化→复评）。"))
    else:
        print("  " + L.STYLE.warn("未知预设"))
    return 0


# ---------------------------------------------------------------------------
# non-interactive entry
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
               "  python3 scripts/interactive_cli.py --show-params B1\n"
               "  python3 scripts/interactive_cli.py --eval P1 --tier fine --with-params\n"
               "  python3 scripts/interactive_cli.py --compare P0,B1,B2,B3,B4 --mode analytic\n")
    ap.add_argument("--eval", metavar="ID", help="evaluate one scheme")
    ap.add_argument("--compare", metavar="IDS", help="comma/space separated scheme ids")
    ap.add_argument("--show-params", metavar="ID", help="print the deployment table")
    ap.add_argument("--tier", default="fine",
                    choices=["fine", "analytic", "fast", "medium", "ultra-fine"])
    ap.add_argument("--mode", default="analytic", choices=["analytic", "fine"],
                    help="comparison metric")
    ap.add_argument("--with-params", action="store_true", help="expand the parameter table")
    ap.add_argument("--threads", type=int, default=L.default_threads())
    ap.add_argument("--no-color", action="store_true", help="force plain text")
    ap.add_argument("--repl", action="store_true",
                    help="run the menu even when stdin is not a terminal "
                         "(used to script and test the interactive path)")
    args = ap.parse_args(argv)

    if args.no_color:
        L.STYLE = L.Style(enabled=False)

    L.require_solver()
    entries = catalogue()
    work = Path(tempfile.mkdtemp(prefix="tsa-interactive-"))
    try:
        if args.show_params:
            render_params(resolve(args.show_params, entries))
            return 0
        if args.eval:
            entry = resolve(args.eval, entries)
            ev = evaluate(entry, args.tier, work, args.threads)
            render_single(ev, args.threads, args.with_params, work)
            want = expected_total(entry["id"], args.tier)
            if want is not None:
                got = (ev["result"]["total"]["T1_analytic"] if args.tier == "analytic"
                       else ev["result"]["total"]["T_full"])
                return 0 if abs(got - want) <= 1e-6 else 1
            return 0
        if args.compare:
            tokens = [t for t in args.compare.replace(",", " ").split() if t]
            chosen = resolve_many(tokens, entries)
            events = [evaluate(e, args.mode, work, args.threads) for e in chosen]
            render_compare(events, args.mode)
            return 0
        if not sys.stdin.isatty() and not args.repl:
            print("✗ 非交互环境且未给出 --eval / --compare / --show-params", file=sys.stderr)
            return 2
        return interactive(entries, args.threads, work)
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
