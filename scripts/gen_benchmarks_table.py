#!/usr/bin/env python3
"""Generate data/benchmarks_params_table.md from the shipped baseline records.

The table exists so the four public baselines can be read and pasted into notes
without opening JSON. Every cell comes from data/solutions/B*.json, and the
provenance columns come from data/benchmarks_index.json, so the document cannot
drift from the data it claims to describe.

Run:
    python3 scripts/gen_benchmarks_table.py            # write the file
    python3 scripts/gen_benchmarks_table.py --check    # fail if it is stale
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tsa_lib as L

OUT = L.repo_path("data", "benchmarks_params_table.md")
IDS = ["B1", "B2", "B3", "B4"]


def render() -> str:
    index = {e["id"]: e for e in L.load_json(L.repo_path("data", "benchmarks_index.json"))["entries"]}
    lines = [
        "# 外部公开基准部署参数汇总表",
        "",
        "本表由 `scripts/gen_benchmarks_table.py` 从 `data/solutions/B*.json` 与",
        "`data/benchmarks_index.json` 自动生成，**请勿手工编辑**；数据更新后重跑脚本即可。",
        "",
        "## 口径说明",
        "",
        "- 角度单位为度：0° 指向 +x，逆时针为正（右手系，+z 向上）。",
        "- 速度单位 m/s；投放时刻 `t_d` 与引信延时 `t_f` 单位 s。",
        "- 「统一一阶复评」为本地解析双圆盘核在 `--t1-only` 口径下的三导弹单球并集之和；",
        "  它是**一阶量**，不与完整物理 `T_full` 混比。",
        "- B1 为 12 弹可行子集（原解 15 弹中 3 弹在有限线段核下无贡献）。",
        "",
        "## 汇总",
        "",
        "| 基准 | 作者 | 有效弹数 | 统一一阶复评 (s) | 作者自报 (s) | 作者统计口径 |",
        "|---|---|---:|---:|---:|---|",
    ]
    for bid in IDS:
        sol = L.load_solution(bid)
        meta = index.get(bid, {})
        lines.append(
            "| {} | {} | {} | {} | {} | {} |".format(
                bid, meta.get("author", "—"), len(sol["bombs"]),
                meta.get("unified_total_s", "—"), meta.get("author_reported_s", "—"),
                meta.get("author_statistic", "—").replace("|", "\\|"))
        )
    lines += ["", "## 来源与核验", "",
              "| 基准 | 仓库 | 核验 Commit |", "|---|---|---|"]
    for bid in IDS:
        meta = index.get(bid, {})
        lines.append("| {} | {} | `{}` |".format(
            bid, meta.get("repository", "—"), meta.get("commit", "—")))
    lines += ["", "> 本表仅记录公开方案的数值决策向量，用于统一口径下的学术比较与数值复评。",
              "> 本仓库不包含第三方源码，GPL-3.0-only 许可证不延伸至所引用的第三方仓库。", ""]

    for bid in IDS:
        sol = L.load_solution(bid)
        meta = index.get(bid, {})
        lines.append(f"## {bid} · {meta.get('author', '—')}（{len(sol['bombs'])} 弹）")
        lines.append("")
        lines.append("| 平台 | 航向 θ (°) | 速率 v (m/s) | 弹序 j | 投放 t_d (s) | 引信 t_f (s) |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for u in sol["uavs"]:
            bombs = sorted([b for b in sol["bombs"] if b["uav"] == u["id"]],
                           key=lambda b: b["index"])
            if not bombs:
                lines.append("| {} | {:.6f} | {:.6f} | — | — | — |".format(
                    u["id"], u["theta_deg"], u["v_mps"]))
                continue
            for b in bombs:
                lines.append("| {} | {:.6f} | {:.6f} | {} | {:.6f} | {:.6f} |".format(
                    u["id"], u["theta_deg"], u["v_mps"], b["index"], b["t_d"], b["t_f"]))
        lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if the committed file differs from a fresh render")
    args = ap.parse_args(argv)

    content = render()
    if args.check:
        if not OUT.is_file():
            print(f"✗ {L.rel(OUT)} is missing", file=sys.stderr)
            return 1
        if OUT.read_text(encoding="utf-8") != content:
            print(f"✗ {L.rel(OUT)} is stale; rerun scripts/gen_benchmarks_table.py",
                  file=sys.stderr)
            return 1
        print(f"✓ {L.rel(OUT)} is up to date")
        return 0

    OUT.write_text(content, encoding="utf-8")
    print(f"✓ wrote {L.rel(OUT)} ({len(content.splitlines())} lines, "
          f"{OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
