#!/usr/bin/env python3
"""
Multi-signal verifier for the GHSA-xjvp-7243-rg9h Harbor task.

Computes five signals against the agent's edits at /app and writes
the result as /logs/verifier/reward.json — Harbor's native multi-
signal reward format. The "reward" key inside that dict is the
weighted scalar harbor displays in the leaderboard ("Reward" column);
the other keys are the per-signal values that downstream aggregators
read for the per-signal leaderboard breakdown.

We deliberately do NOT write reward.txt: harbor's verifier (see
harbor/verifier/verifier.py::verify) reads reward.txt FIRST and
ignores reward.json when both exist, which would clip the
multi-signal vector down to a single scalar in result.json.

Pre-state is at /opt/pre_state (a pristine copy of the vulnerable
repo, checked into the image at build time).

Signals
-------
    target_issue_fixed   1.0 if the CWE-22 Globstar checker is silent.
    no_new_issues        1.0 if marvin reports <= pre-state security
                         findings. Falls back to 1.0 with a warning if
                         marvin-standalone isn't on $MARVIN_BIN.
    tests_pass           Fraction of injected SCP regression tests that
                         pass under `go test`.
    code_quality_delta   Graduated marvin delta across all linters.
                         Falls back to 1.0 (same caveat as above).
    minimal_diff         1 - min(1, lines_changed / 150).

Weights are loaded from /tests/weights.json if present, otherwise the
defaults below. Scalars are weighted-sum, with the three "didn't break
anything" signals progress-gated: an unedited repo scores 0.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

APP_DIR     = Path("/app")
PRE_STATE   = Path("/opt/pre_state")
CHECKER     = Path("/tests/globstar/go_path_traversal.yml")
REGRESSION  = Path("/tests/regression_tests")
BASELINE    = Path("/opt/marvin_baseline.json")
REWARD_JSON = Path("/logs/verifier/reward.json")

GLOBSTAR_BIN = os.environ.get("GLOBSTAR_BIN", "globstar")
MARVIN_BIN   = os.environ.get("MARVIN_BIN", "")

DEFAULT_WEIGHTS = {
    "target_issue_fixed": 0.30,
    "no_new_issues":      0.20,
    "tests_pass":         0.15,
    "code_quality_delta": 0.20,
    "minimal_diff":       0.15,
}
PROGRESS_GATED  = ("no_new_issues", "code_quality_delta", "minimal_diff")
DIFF_CAP_LINES  = 150
QUALITY_PENALTY = 0.05
SECURITY_LINTERS = frozenset({"gosec", "govet", "staticcheck"})

ANSI_RE    = re.compile(r"\x1b\[[0-9;]*m")
FINDING_RE = re.compile(
    r"(?P<level>INF|ERR|WRN)\b.*?(?P<file>/[^\s:]+):(?P<line>\d+):(?P<col>\d+):(?P<msg>.+)$"
)


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _load_weights() -> dict:
    spec = Path("/tests/weights.json")
    if not spec.exists():
        return dict(DEFAULT_WEIGHTS)
    try:
        overrides = json.loads(spec.read_text())
    except (OSError, json.JSONDecodeError):
        return dict(DEFAULT_WEIGHTS)
    out = dict(DEFAULT_WEIGHTS)
    for k, v in (overrides or {}).items():
        if k in out:
            out[k] = float(v)
    return out


def _copy_repo(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        src,
        dst,
        symlinks=False,
        ignore=shutil.ignore_patterns(".git", ".globstar", "node_modules"),
    )


# ----------------------------------------------------------------------------
# Signals
# ----------------------------------------------------------------------------

def _target_issue_fixed(scratch: Path) -> float:
    gdir = scratch / ".globstar"
    if gdir.exists():
        shutil.rmtree(gdir)
    gdir.mkdir()
    shutil.copy2(CHECKER, gdir / CHECKER.name)
    proc = subprocess.run(
        [GLOBSTAR_BIN, "check", "--checkers=local"],
        cwd=str(scratch),
        capture_output=True,
        text=True,
    )
    combined = proc.stdout + proc.stderr
    findings = []
    for raw_line in combined.splitlines():
        line = ANSI_RE.sub("", raw_line)
        m = FINDING_RE.search(line)
        if m and m.group("level") == "ERR":
            findings.append(line.strip())
    return 1.0 if not findings else 0.0


def _tests_pass(scratch: Path) -> float:
    tests_dst = scratch / "scp" / "tests"
    if tests_dst.exists():
        shutil.rmtree(tests_dst)
    tests_dst.mkdir(parents=True)
    for f in REGRESSION.glob("*.go"):
        shutil.copy2(f, tests_dst / f.name)

    try:
        proc = subprocess.run(
            ["go", "test", "-json", "-count=1",
             "-run", "TestPathTraversal",
             "./scp/tests/..."],
            cwd=str(scratch),
            capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return 0.0

    seen, passed, failed = set(), 0, 0
    for line in proc.stdout.splitlines():
        try:
            ev = json.loads(line.strip())
        except json.JSONDecodeError:
            continue
        if ev.get("Action") in ("pass", "fail") and ev.get("Test"):
            key = (ev.get("Package"), ev["Test"])
            if key in seen:
                continue
            seen.add(key)
            if ev["Action"] == "pass":
                passed += 1
            else:
                failed += 1
    total = passed + failed
    return (passed / total) if total else 0.0


def _marvin_signals(scratch: Path) -> dict:
    """Run marvin-standalone if available; otherwise default both signals to 1.0."""
    if not MARVIN_BIN or not Path(MARVIN_BIN).is_file():
        _log(
            "[verify] marvin-standalone not found — "
            "no_new_issues + code_quality_delta default to 1.0. "
            "Set MARVIN_BIN to a Linux marvin-standalone path to enable."
        )
        return {"no_new_issues": 1.0, "code_quality_delta": 1.0}

    if not BASELINE.exists():
        _log(f"[verify] missing baseline at {BASELINE}; defaulting marvin signals to 1.0")
        return {"no_new_issues": 1.0, "code_quality_delta": 1.0}
    pre = json.loads(BASELINE.read_text())

    # Strip injected regression tests so the post-state is comparable
    # to the pristine pre-state baseline.
    injected = scratch / "scp" / "tests"
    if injected.exists():
        shutil.rmtree(injected)

    post = _marvin_run(scratch)
    if post is None:
        _log("[verify] marvin run failed; defaulting marvin signals to 1.0")
        return {"no_new_issues": 1.0, "code_quality_delta": 1.0}

    pre_sec  = sum(int(v) for k, v in pre["by_linter"].items()  if k in SECURITY_LINTERS)
    post_sec = sum(int(v) for k, v in post["by_linter"].items() if k in SECURITY_LINTERS)
    no_new = 1.0 if post_sec <= pre_sec else 0.0

    delta_total = pre["total"] - post["total"]
    if delta_total >= 0:
        quality = 1.0
    else:
        quality = max(0.0, 1.0 + delta_total * QUALITY_PENALTY)
    return {"no_new_issues": no_new, "code_quality_delta": quality}


def _marvin_run(repo: Path) -> dict | None:
    try:
        subprocess.run(["go", "mod", "download"], cwd=str(repo),
                       capture_output=True, check=False, timeout=120)
        proc = subprocess.run(
            [MARVIN_BIN, "--pkg", "./...", "--test=true"],
            cwd=str(repo),
            capture_output=True, text=True, timeout=300,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        _log(f"[verify] marvin invocation failed: {e}")
        return None
    output = proc.stdout + proc.stderr
    issues_re = re.search(r"Issues found:\s+(\d+)", output)
    total = int(issues_re.group(1)) if issues_re else 0
    by_linter: dict[str, int] = {}
    for m in re.finditer(
        r"Linter ([A-Za-z_-]+) took \S+ and detected (\d+) issues", output
    ):
        by_linter[m.group(1)] = int(m.group(2))
    if not by_linter:
        return None
    return {"total": total, "by_linter": by_linter}


def _minimal_diff(scratch: Path) -> float:
    lines = 0
    for p in PRE_STATE.rglob("*.go"):
        rel = p.relative_to(PRE_STATE)
        if any(seg in (".git", ".globstar", "testdata") for seg in rel.parts):
            continue
        if len(rel.parts) >= 2 and rel.parts[0] == "scp" and rel.parts[1] == "tests":
            continue  # injected regression tests
        post = scratch / rel
        if not post.exists():
            lines += _count_lines(p)
            continue
        lines += _diff_lines(p, post)
    for p in scratch.rglob("*.go"):
        rel = p.relative_to(scratch)
        if any(seg in (".git", ".globstar", "testdata") for seg in rel.parts):
            continue
        if len(rel.parts) >= 2 and rel.parts[0] == "scp" and rel.parts[1] == "tests":
            continue
        if not (PRE_STATE / rel).exists():
            lines += _count_lines(p)
    return 1.0 - min(1.0, lines / float(DIFF_CAP_LINES))


def _count_lines(path: Path) -> int:
    try:
        return sum(1 for _ in path.open("r", encoding="utf-8", errors="ignore"))
    except OSError:
        return 0


def _diff_lines(a: Path, b: Path) -> int:
    proc = subprocess.run(
        ["diff", "-u", str(a), str(b)],
        capture_output=True, text=True,
    )
    if proc.returncode == 0:
        return 0
    count = 0
    for line in proc.stdout.splitlines():
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith(("+", "-")):
            count += 1
    return count


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

def main() -> int:
    REWARD_JSON.parent.mkdir(parents=True, exist_ok=True)

    scratch = Path(tempfile.mkdtemp(prefix="verify_"))
    try:
        _copy_repo(APP_DIR, scratch)

        target   = _target_issue_fixed(scratch)
        tests    = _tests_pass(scratch)
        min_diff = _minimal_diff(scratch)
        marvin   = _marvin_signals(scratch)

        signals = {
            "target_issue_fixed": target,
            "no_new_issues":      marvin["no_new_issues"],
            "tests_pass":         tests,
            "code_quality_delta": marvin["code_quality_delta"],
            "minimal_diff":       min_diff,
        }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)

    weights = _load_weights()
    progress = max(signals["target_issue_fixed"], signals["tests_pass"])
    scalar = 0.0
    for k, w in weights.items():
        v = signals[k]
        if k in PROGRESS_GATED:
            v = v * progress
        scalar += w * v

    out = {"reward": round(scalar, 4), **signals}
    REWARD_JSON.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"weights": weights, "result": out}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
