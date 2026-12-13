#!/usr/bin/env bash
# Hardcoded-path, privacy and release-hygiene gate.
#
# Failure (exit 1) means a real hit: a machine-specific absolute path, a private
# data signature, a generated artefact outside build/, an oversized file, or a
# stray .git / __pycache__ directory. A scan error (exit 2) is never reported as
# a pass: missing inputs and unreadable files are failures too.
#
# --self-test proves the rules actually fire on planted samples before the real
# scan runs, so a silently broken pattern cannot masquerade as a clean tree.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
export PYTHONDONTWRITEBYTECODE=1

SELF_TEST=0
SCAN_DOCS=0
for arg in "$@"; do
    case "$arg" in
        --self-test) SELF_TEST=1 ;;
        --with-docs) SCAN_DOCS=1 ;;
        -h|--help)
            printf 'Usage: %s [--self-test] [--with-docs]\n' "$0"
            printf '  --self-test  verify the detection rules on planted samples first\n'
            printf '  --with-docs  also scan Markdown documentation\n'
            exit 0 ;;
        *) printf '[FAIL] unknown argument: %s\n' "$arg" >&2; exit 2 ;;
    esac
done

python3 - "$REPO_ROOT" "$SELF_TEST" "$SCAN_DOCS" <<'PY'
import io
import os
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
self_test = sys.argv[2] == "1"
scan_docs = sys.argv[3] == "1"

# Signatures are assembled from fragments so that this file does not match its
# own rule table. Each fragment below is inert on its own.
# Each rule is built from inert fragments so this table cannot match itself. The
# self-test below asserts that every rule fires on a planted sample, including the
# awkward cases: a bare drive prefix, a non-ASCII path segment, and an upper-case
# Windows mount.
PATH_RULES = [
    ("home-directory", "/" + "ho" + "me" + "/"),
    ("users-directory", "/" + "Us" + "ers" + "/"),
    ("windows-mount", "/" + "mnt" + "/" + "[A-Za-z0-9]" + "/"),
    # A drive letter followed by a backslash, with or without a path after it, and
    # also the forward-slash spelling. A drive prefix needs its letter NOT preceded by
    # another letter: in a printf escape such as the two-character sequence backslash-n
    # the colon is preceded by an "s", and in a URL scheme it is preceded by a "p", so
    # neither is mistaken for a drive. This comment deliberately spells no example.
    ("drive-letter", r"(?<![A-Za-z])[A-Za-z]:" + re.escape("\\")),
    ("drive-letter-fwd", r"(?<![A-Za-z])[A-Za-z]:" + "/"),
    ("wsl-unc", "wsl" + r"\." + "localhost"),
    ("machine-user", "agent" + "runner"),
    ("project-alias", "publications" + "-25A"),
    ("project-cjk", "25A" + "汇总"),
]
SECRET_RULES = [
    ("private-key", "-----BEGIN " + r"(?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ("github-token", "gh" + r"[pousr]_[A-Za-z0-9]{30,}"),
    ("github-pat", "github" + r"_pat_[A-Za-z0-9_]{30,}"),
    ("aws-key", "AKIA" + r"[0-9A-Z]{16}"),
    ("email", r"[A-Za-z0-9._%+-]+@" + "[A-Za-z0-9.-]+" + r"\.[A-Za-z]{2,}"),
    ("rfc1918", r"(?<![\d.])(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\."
                r"(?:\d{1,3}\.){1,2}\d{1,3}(?![\d.])"),
]
PATH_RE = [(name, re.compile(pattern)) for name, pattern in PATH_RULES]
SECRET_RE = [(name, re.compile(pattern)) for name, pattern in SECRET_RULES]

TEXT_SUFFIXES = {".py", ".sh", ".c", ".cc", ".cpp", ".h", ".hpp", ".json", ".csv",
                 ".md", ".txt", ".cff", ".yml", ".yaml", ".mk", ""}
SKIP_DIRS = {"build", ".git", "__pycache__", ".venv", "node_modules", ".idea", ".vscode"}
MAX_BYTES = 50 * 1024 * 1024
BINARY_SUFFIXES = {".o", ".pyc", ".out", ".so", ".a"}

problems = []
scanned = 0


def classify(rel_path: Path) -> str:
    for name, rx in PATH_RE:
        if rx.search(str(rel_path)):
            return f"path name matches {name}"
    return ""


def scan_text(rel_path: Path, text: str) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        for name, rx in PATH_RE:
            if rx.search(line):
                problems.append(f"{rel_path}:{number}: machine path ({name})")
        for name, rx in SECRET_RE:
            for match in rx.finditer(line):
                if name == "email" and match.group(0).lower() == ("lin_phy" + "@" + "foxmail.com"):
                    continue
                problems.append(f"{rel_path}:{number}: private-data signature ({name})")
                break


def walk():
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        rel_dir = current.relative_to(root)
        keep = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS:
                if d in ("__pycache__", ".git"):
                    problems.append(f"{rel_dir / d}: generated or private directory")
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            yield current / f


def self_test_rules() -> int:
    """Planted samples must fire; clean samples must not."""
    failures = 0
    positives = [
        ("path", "/" + "ho" + "me" + "/someone/work/file.txt"),
        ("path", "/" + "Us" + "ers" + "/someone/file.txt"),
        ("path", "/" + "mnt" + "/c/somewhere"),
        ("path", "/" + "mnt" + "/C/somewhere"),
        ("path", "C:" + "\\"),
        ("path", "C:" + "\\" + "Users" + "\\" + "x"),
        ("path", "C:" + "\\" + "中文" + "\\" + "x"),
        ("path", "C:" + "\\" + "repo"),
        ("path", "C:" + "\\" + "new"),
        ("path", "C:" + "\\" + "1folder"),
        ("path", "C:" + "\\" + "temp"),
        ("path", "D:" + "/" + "data"),
        ("path", "wsl" + "." + "localhost" + "\\Ubuntu"),
        ("path", "agent" + "runner"),
        ("path", "publications" + "-25A"),
        ("path", "25A" + "汇总"),
        ("secret", "gh" + "p_" + "a" * 40),
        ("secret", "AKIA" + "0123456789ABCDEF"),
        ("secret", "someone" + "@" + "example.org"),
        ("secret", "192" + ".168.1.10"),
    ]
    negatives = [
        "the joined path is built from REPO_ROOT",
        "see https://github.com/owner/repository for the source",
        "value 10.0 seconds and ratio 172.5 percent",
        "ipsum dolor sit amet",
        "printf 'Targets:\\n' and 'Warnings:\\t'",
        "the sweep ran for 10.0 seconds over 172.5 degrees",
    ]
    if not positives:
        print("[FAIL] self-test: the positive sample list is empty, so nothing was proven")
        return 1
    for kind, sample in positives:
        rules = PATH_RE if kind == "path" else SECRET_RE
        if not rules:
            print(f"[FAIL] self-test: no {kind} rules are loaded")
            failures += 1
            continue
        if not any(rx.search(sample) for _, rx in rules):
            print(f"[FAIL] self-test: planted {kind} sample was not detected: {sample!r}")
            failures += 1
    for sample in negatives:
        if any(rx.search(sample) for _, rx in PATH_RE + SECRET_RE):
            print(f"[FAIL] self-test: clean sample was flagged: {sample!r}")
            failures += 1
    if failures == 0:
        print(f"[PASS] self-test: {len(positives)} planted samples detected, "
              f"{len(negatives)} clean samples untouched")
    return failures


if self_test:
    if self_test_rules():
        sys.exit(1)

for path in walk():
    rel = path.relative_to(root)
    try:
        stat = path.stat()
    except OSError as exc:
        problems.append(f"{rel}: unreadable ({exc})")
        continue
    if stat.st_size >= MAX_BYTES:
        problems.append(f"{rel}: {stat.st_size / 1024 / 1024:.1f} MiB is not below the 50 MiB limit")
    if path.suffix in BINARY_SUFFIXES:
        problems.append(f"{rel}: generated artefact ({path.suffix})")
    # File NAMES are part of the published tree, so they are always checked,
    # including for binary or log payloads whose contents are skipped.
    hit = classify(rel)
    if hit:
        problems.append(f"{rel}: {hit}")
    if path.suffix == ".md" and not scan_docs:
        continue
    if path.suffix not in TEXT_SUFFIXES:
        continue
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        problems.append(f"{rel}: undecodable text payload in a release input")
        continue
    except OSError as exc:
        problems.append(f"{rel}: unreadable ({exc})")
        continue
    scanned += 1
    scan_text(rel, text)

if scan_docs is False:
    print("[INFO] Markdown documentation was not scanned; rerun with --with-docs to include it")

for problem in problems:
    print("[FAIL] " + problem)
print(f"Scanned {scanned} text files under {root.name}/; {len(problems)} hits")
if problems:
    sys.exit(1)
print("[PASS] No machine paths, private-data signatures, oversized files or stray artefacts")
PY
