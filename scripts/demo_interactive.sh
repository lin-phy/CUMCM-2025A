#!/usr/bin/env bash
# Interactive verification console: builds on demand, then hands over to Python.
#
#   ./scripts/demo_interactive.sh                       # menu
#   ./scripts/demo_interactive.sh --compare P0,B1,B2    # one-shot, non-interactive
#   ./scripts/demo_interactive.sh --show-params B1
#
# The launcher only prepares the environment; every argument is passed through to
# scripts/interactive_cli.py unchanged.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
export PYTHONDONTWRITEBYTECODE=1

# Colour rule shared by every shell entry point: NO_COLOR always wins, then
# FORCE_COLOR opts in even through a pipe, then the TTY test decides.
use_color() {
    [[ -n "${NO_COLOR:-}" ]] && return 1
    [[ "${FORCE_COLOR:-0}" == "1" ]] && return 0
    [[ -t 1 ]]
}


if [[ ! -x build/joint_solver ]]; then
    if use_color; then
        printf '\033[38;2;122;136;168m▸ 未发现 build/joint_solver，先编译…\033[0m\n'
    else
        printf '▸ 未发现 build/joint_solver，先编译…\n'
    fi
    ./scripts/build.sh || {
        printf '✗ 编译失败，终止\n' >&2
        exit 1
    }
fi

exec python3 scripts/interactive_cli.py "$@"
