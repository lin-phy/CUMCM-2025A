"""Shared helpers for the cover-order decomposition release.

Everything here resolves paths from the repository root, never from the caller's
working directory, and every subprocess is invoked with an argument list so that
paths containing spaces survive intact.

Terminal presentation also lives here, so every script shares one palette and one
table renderer: ``Style`` decides whether colour is appropriate, ``table`` draws the
three-line academic table, ``bar`` the inline meter, ``banner`` the title card. The
palette is a low-saturation "quiet research" variant of Nord / Tokyo-Night, and the
harsh ANSI bright variants are never emitted.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SOLVER = REPO_ROOT / "build" / "joint_solver"
CONFIG = REPO_ROOT / "configs" / "problem_params.json"
TIERS = REPO_ROOT / "configs" / "resolution_tiers.json"
SOLUTIONS = REPO_ROOT / "data" / "solutions"
EXPECTED = REPO_ROOT / "results_expected"
POOL = REPO_ROOT / "data" / "pool" / "l1_plans.json.gz"

# ----------------------------------------------------------------------------
# paths
# ----------------------------------------------------------------------------

def repo_path(*parts) -> Path:
    return REPO_ROOT.joinpath(*parts)


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def require_solver() -> Path:
    if not SOLVER.is_file() or not os.access(SOLVER, os.X_OK):
        raise SystemExit(
            f"[FAIL] solver binary missing at {rel(SOLVER)}; run ./scripts/build.sh first"
        )
    return SOLVER


def rel(path) -> str:
    """Repository-relative path for display, so no machine prefix ever leaks."""
    try:
        return str(Path(path).resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


# ----------------------------------------------------------------------------
# terminal styling
# ----------------------------------------------------------------------------

# The six semantic roles are the entire vocabulary. RGB is TrueColor; the 256-colour
# fallback keeps older terminals readable.
RGB = {
    "title": (125, 207, 255),   # soft slate-cyan   #7DCFFF
    "accent": (224, 175, 104),  # warm amber        #E0AF68
    "ok": (158, 206, 106),      # sage mint         #9ECE6A
    "warn": (247, 118, 142),    # muted coral       #F7768E
    "muted": (122, 136, 168),   # quiet slate       #7A88A8
}
FALLBACK_256 = {"title": 117, "accent": 179, "ok": 114, "warn": 210, "muted": 103}

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _truthy(value) -> bool:
    return value is not None and str(value).strip().lower() not in ("", "0", "false", "no", "off")


def color_enabled(stream=None) -> bool:
    """True when ANSI colour should be emitted on ``stream`` (default: stdout).

    1. ``NO_COLOR`` set   -> never colour; the user's opt-out wins over everything.
    2. ``FORCE_COLOR=1``  -> colour even into a pipe, for screenshots and demos.
    3. not a TTY          -> no colour, so redirected logs stay byte-clean.
    4. otherwise colour, unless ``TERM`` is ``dumb``.
    """
    if _truthy(os.environ.get("NO_COLOR")):
        return False
    if _truthy(os.environ.get("FORCE_COLOR")):
        return True
    stream = stream or sys.stdout
    if not getattr(stream, "isatty", lambda: False)():
        return False
    return os.environ.get("TERM", "") not in ("dumb", "")


def _truecolor_supported() -> bool:
    return os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")


class Style:
    """Escape-sequence factory; inert when colour is disabled."""

    RESET = "\x1b[0m"
    BOLD = "\x1b[1m"

    def __init__(self, enabled: bool | None = None):
        self.enabled = color_enabled() if enabled is None else enabled

    def role(self, name: str, text: str, bold: bool = False) -> str:
        if not self.enabled or not text:
            return text
        if _truecolor_supported():
            r, g, b = RGB[name]
            seq = f"\x1b[38;2;{r};{g};{b}m"
        else:
            seq = f"\x1b[38;5;{FALLBACK_256[name]}m"
        if bold:
            seq = self.BOLD + seq
        return f"{seq}{text}{self.RESET}"

    def title(self, text: str, bold: bool = True) -> str:
        return self.role("title", text, bold)

    def accent(self, text: str, bold: bool = True) -> str:
        return self.role("accent", text, bold)

    def ok(self, text: str, bold: bool = False) -> str:
        return self.role("ok", text, bold)

    def warn(self, text: str, bold: bool = False) -> str:
        return self.role("warn", text, bold)

    def muted(self, text: str) -> str:
        return self.role("muted", text)

    def bold(self, text: str) -> str:
        return self.role("title", text, bold=True)


# Module-level default; scripts that need a forced setting construct their own Style.
STYLE = Style()


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def display_width(text: str) -> int:
    """Column width with ANSI escapes removed and wide characters counted twice."""
    return sum(char_width(ch) for ch in strip_ansi(text))


def pad(text: str, width: int, align: str = "l") -> str:
    gap = max(0, width - display_width(text))
    if align == "r":
        return " " * gap + text
    if align == "c":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


BOX_WIDTH = 68


def banner(title: str, subtitle: str | None = None, style: Style | None = None) -> str:
    """Rounded title card in soft slate-cyan with an optional muted subtitle."""
    st = style or STYLE
    inner = BOX_WIDTH - 2
    lines = [
        st.muted("╭" + "─" * inner + "╮"),
        st.muted("│") + " " + st.title(pad("▸ " + title, inner - 1)) + st.muted("│"),
        st.muted("╰" + "─" * inner + "╯"),
    ]
    if subtitle:
        lines.append("  " + st.muted(subtitle))
    return "\n".join(lines)


def section(title: str, style: Style | None = None) -> str:
    st = style or STYLE
    return st.title("▸ " + title, bold=True)


def rule(width: int = BOX_WIDTH, style: Style | None = None) -> str:
    st = style or STYLE
    return st.muted("─" * width)


def bar(ratio: float, width: int = 18, style: Style | None = None, role: str = "ok") -> str:
    """Inline meter: filled blocks over a muted track, fixed width."""
    st = style or STYLE
    ratio = max(0.0, min(1.0, float(ratio)))
    filled = int(round(ratio * width))
    return st.role(role, "█" * filled) + st.muted("░" * (width - filled))


def badge_ok(message: str, style: Style | None = None) -> str:
    st = style or STYLE
    return st.ok("✓ ", bold=True) + st.ok(message)


def badge_fail(message: str, style: Style | None = None) -> str:
    st = style or STYLE
    return st.warn("✗ ", bold=True) + st.warn(message, bold=True)


def badge_warn(message: str, style: Style | None = None) -> str:
    st = style or STYLE
    return st.accent("! ", bold=True) + st.accent(message)


def kv_line(items, style: Style | None = None) -> str:
    """One muted environment strip instead of a six-line key/value block."""
    st = style or STYLE
    return st.muted(" · ".join(f"{k}: {v}" for k, v in items))


def note(text: str, style: Style | None = None) -> str:
    st = style or STYLE
    return st.muted(text)


# ----------------------------------------------------------------------------
# configuration
# ----------------------------------------------------------------------------

def load_json(path: Path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_config() -> dict:
    return load_json(CONFIG)


def load_tiers() -> dict:
    return load_json(TIERS)


def tier_config(name: str) -> dict:
    tiers = load_tiers()["evaluation_configs"]
    if name not in tiers:
        raise SystemExit(
            f"[FAIL] unknown evaluation tier '{name}'; known: {', '.join(sorted(tiers))}"
        )
    return tiers[name]


# ----------------------------------------------------------------------------
# plan text
# ----------------------------------------------------------------------------

def plan_header(cfg: dict) -> list[str]:
    """Physics block of a plan file, in the order the solver parser expects."""
    lines = [
        f"g {cfg['gravity_mps2']!r}",
        f"cloud_radius {cfg['cloud_radius_m']!r}",
        f"sink_speed {cfg['cloud_sink_speed_mps']!r}",
        f"effective {cfg['cloud_effective_s']!r}",
        "target_center " + " ".join(repr(v) for v in cfg["target"]["center_m"]),
        f"target_radius {cfg['target']['radius_m']!r}",
        f"target_height {cfg['target']['height_m']!r}",
        f"missile_speed {cfg['missile_speed_mps']!r}",
        "aim " + " ".join(repr(v) for v in cfg["aim_point_m"]),
    ]
    for m in cfg["missiles"]:
        lines.append("missile %s %s" % (m["id"], " ".join(repr(v) for v in m["start_m"])))
    return lines


def solution_to_plan(solution: dict, cfg: dict | None = None, header: list[str] | None = None) -> str:
    """Render a solution record as plan text the solver accepts verbatim."""
    cfg = cfg or load_config()
    lines = ["# generated by scripts/tsa_lib.py from data/solutions"]
    lines.extend(header if header is not None else plan_header(cfg))
    for u in solution["uavs"]:
        coords = " ".join(repr(v) for v in u["start_m"])
        lines.append(
            f"uav {u['id']} {coords} {u['theta_deg']!r} {u['v_mps']!r}"
        )
    for b in solution["bombs"]:
        lines.append(
            "bomb %s %d %s %s" % (b["uav"], int(b["index"]), repr(b["t_d"]), repr(b["t_f"]))
        )
    return "\n".join(lines) + "\n"


def write_plan(solution: dict, out: Path, cfg: dict | None = None) -> Path:
    ensure_dir(Path(out).parent)
    Path(out).write_text(solution_to_plan(solution, cfg), encoding="utf-8")
    return Path(out)


def load_solution(name: str) -> dict:
    """Load a solution or witness by id from data/solutions."""
    for path in sorted(SOLUTIONS.glob("*.json")):
        data = load_json(path)
        if isinstance(data, dict) and "schema" not in data:
            if name in data:
                return data[name]
            continue
        if data.get("id") == name:
            return data
    raise SystemExit(f"[FAIL] no solution record with id '{name}' in {rel(SOLUTIONS)}")


def load_solution_file(filename: str) -> dict:
    return load_json(SOLUTIONS / filename)


def bomb_labels(solution: dict, zero_based_indices) -> list[str]:
    """Map kernel bomb indices to human labels such as ``FY3#2``.

    The kernel reports witness subsets as **zero-based indices into the plan's bomb
    array** (see the ``witness`` field emitted by ``--at``). Averaging them as one-based
    ordinals shifts every label by one, so the conversion lives here and nowhere else.
    """
    bombs = solution["bombs"]
    labels = []
    for raw in zero_based_indices:
        idx = int(raw)
        if idx < 0 or idx >= len(bombs):
            raise SystemExit(
                f"[FAIL] bomb index {idx} is outside the {len(bombs)}-bomb plan of "
                f"solution {solution.get('id')}"
            )
        entry = bombs[idx]
        labels.append(f"{entry['uav']}#{entry['index']}")
    return labels


# ----------------------------------------------------------------------------
# solver invocation
# ----------------------------------------------------------------------------

def run_solver(plan: Path, out_json: Path, *, tier: str = "fine", threads: int | None = None,
               t1_only: bool = False, wins_csv: Path | None = None,
               extra: list[str] | None = None, quiet: bool = True) -> dict:
    """Run the solver on one plan and return the parsed JSON result."""
    require_solver()
    spec = tier_config(tier)
    ensure_dir(Path(out_json).parent)
    argv = [
        str(SOLVER),
        "--plan", str(plan),
        "--mesh", spec["mesh"],
        "--dt", repr(spec["dt_s"]),
        "--eps-t", repr(spec["eps_t_s"]),
        "--phases", str(spec["phases"]),
        "--out", str(out_json),
    ]
    if t1_only:
        argv.append("--t1-only")
    else:
        argv += ["--mode", "VERIFY"]
    if wins_csv is not None:
        argv += ["--wins-csv", str(wins_csv)]
    if threads:
        argv += ["--threads", str(threads)]
    argv += extra or []
    proc = subprocess.run(argv, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise SystemExit(f"[FAIL] solver exited {proc.returncode} on {rel(plan)}")
    if not quiet:
        sys.stdout.write(proc.stdout)
    return load_json(Path(out_json))


def total_of(result: dict) -> dict:
    return result["total"]


def classify_at(plan: Path, time_s: float, tier: str = "fine",
                target: str = "M1", threads: int | None = None) -> dict:
    """Classify one instant and return the probe record.

    The solver writes the ``--at`` schema to stdout (informational lines go to
    stderr), so the JSON is parsed from the captured stream rather than a file.
    """
    require_solver()
    spec = tier_config(tier)
    argv = [
        str(SOLVER), "--plan", str(plan), "--mesh", spec["mesh"],
        "--dt", repr(spec["dt_s"]), "--eps-t", repr(spec["eps_t_s"]),
        "--phases", str(spec["phases"]), "--at", repr(time_s),
    ]
    if threads:
        argv += ["--threads", str(threads)]
    proc = subprocess.run(argv, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit(f"[FAIL] --at probe exited {proc.returncode} on {rel(plan)}")
    payload = proc.stdout.strip()
    if not payload:
        raise SystemExit(f"[FAIL] --at probe produced no JSON on {rel(plan)}")
    start = payload.find("{")
    record = json.loads(payload[start:])
    for probe in record.get("probes", []):
        if probe.get("target") == target:
            return probe
    raise SystemExit(f"[FAIL] --at probe returned no record for target {target}")


# ----------------------------------------------------------------------------
# reporting
# ----------------------------------------------------------------------------

PASS = "[PASS]"
FAIL = "[FAIL]"
WARN = "[WARN]"


class Checker:
    """Asserts values and reports them either verbosely or as one summary capsule.

    Default mode (``verbose=False``) stays silent on success and prints only failures,
    so a live demonstration shows a single confirmation line rather than a wall of
    ``[PASS]``. ``verbose=True`` restores per-assertion detail, which is what a reader
    auditing the gate wants. Failures are always printed in full, in either mode.
    """

    def __init__(self, title: str, verbose: bool = False, style: Style | None = None,
                 started: float | None = None):
        self.title = title
        self.verbose = verbose
        self.style = style or STYLE
        self.failures = 0
        self.checks = 0
        self.max_delta = 0.0
        # Callers may pass the wall-clock start of the work being summarised; a capsule
        # that reports 0.0 s because the Checker was built after the solver runs would be
        # misleading.
        self.started = time.perf_counter() if started is None else started

    # -- reporting --------------------------------------------------------
    def _ok(self, text: str) -> None:
        if self.verbose:
            print(f"{self.style.ok('[PASS]')} {text}")

    def _bad(self, text: str) -> None:
        print(f"{self.style.warn('[FAIL]', bold=True)} {text}")

    # -- assertions -------------------------------------------------------
    def close(self, actual, expected, tol, label: str) -> bool:
        self.checks += 1
        if actual is None:
            self.failures += 1
            self._bad(f"{label}: missing value (expected {expected:.9f})")
            return False
        delta = float(actual) - float(expected)
        self.max_delta = max(self.max_delta, abs(delta))
        detail = (f"{label}: {float(actual):.9f} vs {float(expected):.9f} "
                  f"(|Δ| = {abs(delta):.3e} <= {tol:.1e})")
        if abs(delta) <= tol:
            self._ok(detail)
            return True
        self.failures += 1
        self._bad(f"{label}: {float(actual):.9f} vs {float(expected):.9f} "
                  f"(|Δ| = {abs(delta):.3e} > {tol:.1e})")
        return False

    def equal(self, actual, expected, label: str) -> bool:
        self.checks += 1
        if actual == expected:
            self._ok(f"{label}: {actual}")
            return True
        self.failures += 1
        self._bad(f"{label}: {actual!r} != {expected!r}")
        return False

    def truth(self, condition: bool, label: str, detail: str = "") -> bool:
        self.checks += 1
        suffix = f" — {detail}" if detail else ""
        if condition:
            self._ok(f"{label}{suffix}")
            return True
        self.failures += 1
        self._bad(f"{label}{suffix}")
        return False

    def note(self, message: str) -> None:
        if self.verbose:
            print("       " + self.style.muted(message))

    # -- outcome ----------------------------------------------------------
    def elapsed(self) -> float:
        return time.perf_counter() - self.started

    def finish(self) -> int:
        if self.failures:
            print()
            print(badge_fail(f"{self.title}: {self.failures} / {self.checks} 项断言失败",
                             self.style))
            return 1
        if not self.verbose:
            delta = f"{self.max_delta:.1e}" if self.max_delta else "0"
            message = (f"{self.title}  {self.checks}/{self.checks} 项通过"
                       f" · max |Δ| = {self.style.accent(delta)} s"
                       f" · {self.elapsed():.1f} s")
            print()
            print(badge_ok(message, self.style))
        else:
            print()
            print(badge_ok(f"{self.title}: all {self.checks} assertions passed", self.style))
        return 0


# ----------------------------------------------------------------------------
# table formatting
# ----------------------------------------------------------------------------

def table(headers: list[str], rows: list[list[str]], aligns: str | None = None,
          style: Style | None = None, highlights: dict | None = None) -> str:
    """Three-line academic table: bold slate-cyan header, muted heavy rule, aligned body.

    ``highlights`` maps ``(row_index, column_index)`` to a palette role so a single
    decisive number can be emphasised without tinting a whole column. Colour is applied
    after padding, so it never disturbs alignment.
    """
    st = style or STYLE
    aligns = aligns or ("l" + "r" * (len(headers) - 1))
    widths = []
    for i, head in enumerate(headers):
        widest = display_width(head)
        for row in rows:
            if i < len(row):
                widest = max(widest, display_width(str(row[i])))
        widths.append(widest)

    def plain(cells):
        return "  ".join(pad(str(c), widths[i], aligns[i]) for i, c in enumerate(cells)).rstrip()

    head_line = plain(headers)
    out = [st.title(head_line, bold=True),
           st.muted("━" * display_width(head_line))]
    for r_i, row in enumerate(rows):
        cells = []
        for c_i, cell in enumerate(row):
            text = pad(str(cell), widths[c_i], aligns[c_i])
            role = (highlights or {}).get((r_i, c_i))
            cells.append(st.role(role, text) if role else text)
        out.append("  ".join(cells).rstrip())
    return "\n".join(out)


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown"


def logical_cpus() -> int:
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def default_threads() -> int:
    """Leave headroom for the shell so the wall clock stays honest."""
    return max(1, min(16, logical_cpus()))


def hardware_report() -> str:
    kernel = "unknown"
    try:
        kernel = Path("/proc/sys/kernel/osrelease").read_text().strip()
    except OSError:
        pass
    wsl = "yes" if os.environ.get("WSL_DISTRO_NAME") or "microsoft" in kernel.lower() else "no"
    return "\n".join(
        [
            f"CPU              : {cpu_model()}",
            f"Logical CPUs     : {logical_cpus()}",
            f"Kernel           : {kernel}",
            f"WSL2             : {wsl}",
            f"Default threads  : {default_threads()}",
            f"Compiler         : {compiler_version()}",
        ]
    )


def compiler_version() -> str:
    cxx = os.environ.get("CXX", "g++")
    try:
        out = subprocess.run([cxx, "--version"], capture_output=True, text=True, check=False)
        return out.stdout.splitlines()[0] if out.stdout else "unknown"
    except OSError:
        return "not found"


# ----------------------------------------------------------------------------
# pool
# ----------------------------------------------------------------------------

def load_pool(max_records_per_platform: int | None = None) -> dict:
    """Load the shipped platform-level pool as {platform: [record, ...]}."""
    if not POOL.is_file():
        raise SystemExit(f"[FAIL] pool artefact missing at {rel(POOL)}; run: python3 scripts/build_pool.py")
    pool: dict[str, list] = {}
    with gzip.open(POOL, "rt", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            pool.setdefault(rec["uav"], []).append(rec)
    if max_records_per_platform:
        pool = {u: v[:max_records_per_platform] for u, v in pool.items()}
    return pool


def read_csv_rows(path: Path) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def sha256_of(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def paper_percent(delta: float, denominator: float) -> float:
    """Percentage as the paper reports it: both inputs rounded to 6 decimals first.

    The manuscript computes 11.447661 / 37.260114 = 30.723633856... %, i.e. from the
    six-decimal published values. Computing from unrounded doubles gives 30.723633 %,
    which differs in the last printed digit, so the convention lives here and every
    printed percentage goes through it.
    """
    return round(delta, 6) / round(denominator, 6) * 100.0


def which(name: str) -> str | None:
    return shutil.which(name)
