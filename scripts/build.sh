#!/usr/bin/env bash
# Build every C++ executable of the release into build/.
#
# The default flags are deliberately portable: no -march=native, because a
# published artefact must run on any x86-64 machine, not just the machine that
# produced it. Set ARCH_NATIVE=1 to optimise for the local CPU when timing.
#
# Output is a single compact build card. `make` runs silently; pass --verbose (or
# VERBOSE=1) to see the full compiler command line.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

CXX="${CXX:-g++}"
JOBS="${BUILD_JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)}"
# ARCH_NATIVE is forwarded to make, which owns the flag set and the staleness stamp;
# a shell-local CXXFLAGS that never reaches make would let a stale portable binary
# survive an ARCH_NATIVE request.
ARCH_NATIVE="${ARCH_NATIVE:-0}"

VERBOSE="${VERBOSE:-0}"
for arg in "$@"; do
    case "$arg" in
        --verbose|-v) VERBOSE=1 ;;
        -h|--help)
            printf 'Usage: %s [--verbose]\n' "$0"
            printf '  --verbose   show the full compiler command line (default: silent make)\n'
            printf 'Environment: ARCH_NATIVE=1 for -march=native, CXXFLAGS to override, '
            printf 'BUILD_JOBS for parallelism\n'
            exit 0 ;;
        *) printf 'unknown argument: %s\n' "$arg" >&2; exit 2 ;;
    esac
done

# Colour only on an interactive terminal unless forced, so piped output stays clean.
# NO_COLOR always wins; FORCE_COLOR opts in even through a pipe.
USE_COLOR=0
if [[ -z "${NO_COLOR:-}" ]]; then
    if [[ "${FORCE_COLOR:-0}" == "1" || -t 1 ]]; then USE_COLOR=1; fi
fi
if [[ "$USE_COLOR" == "1" ]]; then
    C_TITLE=$'\033[38;2;125;207;255m'; C_OK=$'\033[38;2;158;206;106m'
    C_MUTED=$'\033[38;2;122;136;168m'; C_ACCENT=$'\033[38;2;224;175;104m'
    C_WARN=$'\033[38;2;247;118;142m'; C_BOLD=$'\033[1m'; C_OFF=$'\033[0m'
else
    C_TITLE=""; C_OK=""; C_MUTED=""; C_ACCENT=""; C_WARN=""; C_BOLD=""; C_OFF=""
fi

fail() { printf '%s✗%s %s\n' "$C_WARN" "$C_OFF" "$1" >&2; exit 1; }
hr() { printf '%s%s%s\n' "$C_MUTED" "──────────────────────────────────────────────────────────────────" "$C_OFF"; }

command -v "$CXX" >/dev/null || fail "no C++ compiler found; install build-essential"
command -v python3 >/dev/null || fail "python3 not found; install python3"
command -v make >/dev/null || fail "make not found; install build-essential"
command -v sha256sum >/dev/null || fail "sha256sum not found; install coreutils"

# --- facts the card needs, gathered before any output -------------------------
CXX_LINE="$("$CXX" --version | head -n 1)"
CXX_VER="$(printf '%s' "$CXX_LINE" | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n 1)"
CPU="$(awk -F ': ' '/model name/{print $2; exit}' /proc/cpuinfo 2>/dev/null || echo unknown)"
CPU="$(printf '%s' "$CPU" | sed -E 's/\(R\)//g; s/\(TM\)//g; s/ +/ /g; s/^ //; s/ $//')"
CORES="$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo "$JOBS")"
KERNEL="$(uname -r)"
if [[ "${WSL_DISTRO_NAME:-}" != "" || "$KERNEL" == *[Mm]icrosoft* ]]; then
    ENV_KIND="WSL2 $(printf '%s' "$KERNEL" | grep -oE '^[0-9]+\.[0-9]+')"
else
    ENV_KIND="Linux $(printf '%s' "$KERNEL" | grep -oE '^[0-9]+\.[0-9]+')"
fi
if [[ "$ARCH_NATIVE" == "1" ]]; then TARGET_KIND="native"; else TARGET_KIND="portable"; fi
if [[ -n "${CXXFLAGS:-}" ]]; then FLAGS_DISPLAY="$CXXFLAGS"; else
    FLAGS_DISPLAY="-O3 -fopenmp -std=c++17"
    [[ "$ARCH_NATIVE" == "1" ]] && FLAGS_DISPLAY="$FLAGS_DISPLAY -march=native"
fi

printf '%s╭──────────────────────────────────────────────────────────────────╮%s\n' "$C_TITLE" "$C_OFF"
TITLE_TEXT="▸ Cover-Order Solver · Build & Environment Check"
PAD_LEN=$(( 64 - ${#TITLE_TEXT} ))
PAD="$(printf '%*s' "$PAD_LEN" '')"
printf '%s│%s %s%s%s%s│%s\n' \
    "$C_TITLE" "$C_OFF" "$C_BOLD$C_TITLE" "$TITLE_TEXT" "$C_OFF" "$PAD" "$C_TITLE"
printf '%s╰──────────────────────────────────────────────────────────────────╯%s\n' "$C_TITLE" "$C_OFF"

# --- OpenMP probe: required by the solver, detected before the build ----------
mkdir -p build
probe="build/.omp_probe"
printf '#include <omp.h>\n#include <cstdio>\nint main(){ std::printf("%%d\\n", omp_get_max_threads()); }\n' | \
    "$CXX" -fopenmp -x c++ - -o "$probe" 2>/dev/null || \
    fail "OpenMP is not available for $CXX; install libgomp (build-essential)"
OMP_THREADS="$("$probe")"

printf '  %sToolchain%s   %s %s (%s) · OpenMP %sT\n' "$C_MUTED" "$C_OFF" \
    "$CXX" "$CXX_VER" "$FLAGS_DISPLAY" "$OMP_THREADS"
printf '  %sHost%s        %s · %s · %sT available\n' "$C_MUTED" "$C_OFF" \
    "$CPU" "$ENV_KIND" "$CORES"
printf '  %sTarget%s      %sbuild/joint_solver%s  [%s%s%s]\n\n' "$C_MUTED" "$C_OFF" \
    "$C_BOLD" "$C_OFF" "$C_ACCENT" "$TARGET_KIND" "$C_OFF"

# --- build --------------------------------------------------------------------
START=$(date +%s%N)
if [[ "$VERBOSE" == "1" ]]; then
    make -C "$REPO_ROOT" -j "$JOBS" CXX="$CXX" ARCH_NATIVE="$ARCH_NATIVE" \
        ${CXXFLAGS:+CXXFLAGS="$CXXFLAGS"} all
else
    make -s -C "$REPO_ROOT" -j "$JOBS" CXX="$CXX" ARCH_NATIVE="$ARCH_NATIVE" \
        ${CXXFLAGS:+CXXFLAGS="$CXXFLAGS"} all >/dev/null
fi
ELAPSED_MS=$(( ($(date +%s%N) - START) / 1000000 ))

BUILT=0
for program in build/*; do
    [[ -x "$program" ]] || continue
    BUILT=$((BUILT + 1))
    SIZE_KB=$(( ($(stat -c%s "$program") + 1023) / 1024 ))
    printf '  %s✓%s 编译完成  %s%s%s (%s KB · 耗时 %s.%01d s)\n' \
        "$C_OK" "$C_OFF" "$C_BOLD" "${program#"$REPO_ROOT"/}" "$C_OFF" \
        "$SIZE_KB" "$((ELAPSED_MS / 1000))" "$(((ELAPSED_MS % 1000) / 100))"
done

[[ "$BUILT" -gt 0 ]] || fail "no executable was produced"
printf '\n  %s产物仅写入 build/（已被 .gitignore 排除）%s\n' "$C_MUTED" "$C_OFF"
