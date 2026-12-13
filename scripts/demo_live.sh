#!/usr/bin/env bash
# One-command live demonstration for a WSL2 terminal.
#
#   ./scripts/demo_live.sh              # quick (default): P0/P1/P2 at the fine tier
#   ./scripts/demo_live.sh --quick      # same, explicit
#   ./scripts/demo_live.sh --witness    # C3a/C3b/C4/C5 high-order configurations
#   ./scripts/demo_live.sh --convergence# P0 across the resolution ladder
#   ./scripts/demo_live.sh --benchmark  # unified first-order comparison P0 vs B1-B4
#   ./scripts/demo_live.sh --full       # pool -> assembly -> multi-scale re-evaluation
#
# All output is produced by a real solver run in this invocation; every printed
# number is checked against results_expected/ and the script exits non-zero on a
# mismatch, so a failed demonstration can never look like a passing one.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
export PYTHONDONTWRITEBYTECODE=1

usage() {
    cat <<'EOF'
Usage: ./scripts/demo_live.sh [MODE] [--threads N] [--verbose]

Modes
  --quick        (default) P0/P1/P2 order decomposition at the fine tier, < 10 s
  --witness      C3a/C3b/C4/C5 independent high-order configurations, 15-30 s
  --convergence  P0 across coarse / medium / fine-wide / ultra-fine, 15-30 s
  --benchmark    unified first-order comparison of P0 against public baselines B1-B4
  --full         pool assembly, hierarchical refinement and multi-scale re-evaluation

  --verbose      expand every per-assertion PASS line (default: one summary capsule)
  --threads N    OpenMP threads for each solver run
  -h, --help     this message
EOF
}

MODE="quick"
THREADS=""
VERBOSE=""

# Colour rule shared by every shell entry point: NO_COLOR always wins, then
# FORCE_COLOR opts in even through a pipe, then the TTY test decides.
use_color() {
    [[ -n "${NO_COLOR:-}" ]] && return 1
    [[ "${FORCE_COLOR:-0}" == "1" ]] && return 0
    [[ -t 1 ]]
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --quick|--witness|--convergence|--benchmark|--full) MODE="${1#--}" ;;
        --threads) THREADS="${2:?--threads needs a value}"; shift ;;
        --threads=*) THREADS="${1#*=}" ;;
        --verbose|-v) VERBOSE="--verbose" ;;
        -h|--help) usage; exit 0 ;;
        *) printf '[FAIL] unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

if [[ ! -x build/joint_solver ]]; then
    printf '✗ build/joint_solver 不存在；正在自动编译…\n' >&2
    ./scripts/build.sh >/dev/null 2>&1 || {
        printf '✗ 自动编译失败，请手动运行 ./scripts/build.sh 查看原因\n' >&2
        exit 1
    }
fi

cmd=(python3 scripts/demo_report.py --mode "$MODE")
[[ -n "$THREADS" ]] && cmd+=(--threads "$THREADS")
[[ -n "$VERBOSE" ]] && cmd+=("$VERBOSE")

START=$(date +%s)
"${cmd[@]}"
STATUS=$?
ELAPSED=$(( $(date +%s) - START ))

if use_color; then
    printf '\n\033[38;2;122;136;168m总耗时 %s s\033[0m\n' "$ELAPSED"
else
    printf '\n总耗时 %s s\n' "$ELAPSED"
fi
exit "$STATUS"
