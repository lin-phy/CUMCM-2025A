#!/usr/bin/env bash
# Reproduce the numeric tables of the paper.
#
#   ./scripts/reproduce_tables.sh                 # every table
#   ./scripts/reproduce_tables.sh --only table04  # one table
#   ./scripts/reproduce_tables.sh --list          # available table ids
#
# Tables 2-6 and 8 are recomputed by running the solver on the shipped solutions.
# Tables 7 and 10 are recomputed from the shipped sample tables (9036 evaluated
# plans and the eight-seed staged/direct run log), so their values are derived
# here rather than transcribed from the manuscript.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
export PYTHONDONTWRITEBYTECODE=1

OUTPUT_DIR="results_reproduced"
EXTRA=()

usage() {
    cat <<'EOF'
Usage: ./scripts/reproduce_tables.sh [--output-dir DIR] [--only ID] [--threads N] [--list]

  --output-dir DIR  where the per-table CSV files are written (default results_reproduced)
  --only ID         reproduce a single table (accepts a prefix such as table04)
  --threads N       OpenMP threads handed to each solver run
  --list            print the available table ids and exit
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --output-dir) OUTPUT_DIR="${2:?--output-dir needs a value}"; shift ;;
        --output-dir=*) OUTPUT_DIR="${1#*=}" ;;
        --only) EXTRA+=(--only "${2:?--only needs a value}"); shift ;;
        --only=*) EXTRA+=(--only "${1#*=}") ;;
        --threads) EXTRA+=(--threads "${2:?--threads needs a value}"); shift ;;
        --threads=*) EXTRA+=(--threads "${1#*=}") ;;
        --list) EXTRA+=(--list) ;;
        -h|--help) usage; exit 0 ;;
        *) printf '[FAIL] unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

if [[ ! -x build/joint_solver ]]; then
    printf '[FAIL] build/joint_solver not found. Run ./scripts/build.sh first.\n' >&2
    exit 1
fi

START=$(date +%s)
python3 scripts/reproduce_tables.py --output-dir "$OUTPUT_DIR" "${EXTRA[@]}"
STATUS=$?
printf '\nTotal wall clock: %s s\n' "$(( $(date +%s) - START ))"
exit "$STATUS"
