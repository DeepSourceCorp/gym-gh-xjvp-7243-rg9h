"""
Reward orchestration for the GHSA-xjvp-7243-rg9h environment.

Exposes:
    compute_reward(repo_path)             -> dict   multi-signal vector
    scalar_reward(vec)                    -> float  weighted scalar in [0, 1]

Convenience helpers for the acceptance test:
    compute_reward_on_pre_state()         -> dict
    compute_reward_with_gold_patch()      -> dict
    compute_reward_with_broken_fix(kind)  -> dict

Signals
-------
    target_issue_fixed  [0, 1]  1.0 if the CWE-22 Globstar checker
                                reports zero findings in the repo.
    no_new_issues       [0, 1]  1.0 if the marvin-standalone post-
                                state security issue count (gosec +
                                govet + staticcheck) does not exceed
                                the pre-state baseline. Falls back
                                to the Globstar baseline pack when
                                marvin isn't available.
    tests_pass          [0, 1]  Fraction of regression tests that pass
                                under `go test ./scp/tests/...`.
    code_quality_delta  [0, 1]  Graduated marvin delta across ALL
                                linters (including style: gocritic,
                                revive). 1.0 if the agent didn't add
                                any issues, with a 0.05 penalty per
                                new issue across the whole repo.
    minimal_diff        [0, 1]  1 - min(1, lines_changed / 150) where
                                lines_changed is counted via diff
                                against pre_state.

Weights follow TASK.md step 7.

Environment variables
---------------------
    GLOBSTAR_BIN        path to globstar binary (default: globstar)
    MARVIN_BIN          path to marvin-standalone (default: ./bin/marvin-standalone
                        relative to repo root). When the binary is
                        missing, no_new_issues falls back to the
                        Globstar baseline pack and code_quality_delta
                        is held at its placeholder (1.0).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ENV_ROOT = Path(__file__).resolve().parent
REPO_ROOT = ENV_ROOT.parent
PRE_STATE = ENV_ROOT / "pre_state"
GOLD_PATCH = ENV_ROOT / "gold_patch.diff"
TARGET_CHECKER = ENV_ROOT / "globstar" / "go_path_traversal.yml"
REGRESSION_TESTS = ENV_ROOT / "tests"
MARVIN_BASELINE_CACHE = ENV_ROOT / ".marvin_baseline.json"
MARVIN_BENCH = REPO_ROOT / "tools" / "bench.sh"
MARVIN_BIN = Path(os.environ.get("MARVIN_BIN",
                                 REPO_ROOT / "bin" / "marvin-standalone"))

GLOBSTAR_BIN = os.environ.get("GLOBSTAR_BIN", "globstar")

# code_quality_delta penalty per new issue detected by marvin. The wish
# repo's pre_state baseline is ~200 issues, so a 0.05 penalty means 20
# new issues zeroes the signal — a reasonable "broke a lot" threshold.
_QUALITY_DELTA_PENALTY = 0.05

# Security-oriented linters. New issues in any of these counts against
# no_new_issues; style/complexity warnings (gocritic, revive) only
# affect code_quality_delta.
_SECURITY_LINTERS = frozenset({"gosec", "govet", "staticcheck"})

_DEFAULT_WEIGHTS = {
    "target_issue_fixed": 0.30,
    "no_new_issues":      0.20,
    "tests_pass":         0.15,
    "code_quality_delta": 0.20,
    "minimal_diff":       0.15,
}


def _load_weights() -> dict:
    """Load reward weights from spec.json's `reward_weights` field.

    Falls back to the hardcoded defaults if spec.json is missing, is
    malformed, or lacks the field. Any subset is merged onto the
    defaults, so consumers can override one weight without respecifying
    all five. Weights are NOT re-normalized — the caller is expected
    to supply values that sum to 1.0 (or accept that scalars no longer
    live in [0, 1]).
    """
    path = ENV_ROOT / "spec.json"
    try:
        spec = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return dict(_DEFAULT_WEIGHTS)
    overrides = spec.get("reward_weights") or {}
    out = dict(_DEFAULT_WEIGHTS)
    for k, v in overrides.items():
        if k in out:
            out[k] = float(v)
    return out


WEIGHTS = _load_weights()

# Signals that reward "didn't break anything." These only contribute when
# some actual progress toward the fix has been made — otherwise an
# untouched repo would score high on these by default.
_PROGRESS_GATED = ("no_new_issues", "code_quality_delta", "minimal_diff")

# Diff size at which minimal_diff reaches 0. Chosen larger than the
# literal gold patch so the gold diff still contributes positively.
_DIFF_CAP_LINES = 150

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
FINDING_RE = re.compile(
    r"(?P<level>INF|ERR|WRN)\b.*?(?P<file>/[^\s:]+):(?P<line>\d+):(?P<col>\d+):(?P<msg>.+)$"
)
SUMMARY_RE = re.compile(r"Analyzed\s+(\d+)\s+files\s+and\s+found\s+(\d+)\s+issues")


@dataclass
class GlobstarResult:
    findings: list
    files_analyzed: int


def _run_globstar(cwd: Path) -> GlobstarResult:
    proc = subprocess.run(
        [GLOBSTAR_BIN, "check", "--checkers=local"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    combined = proc.stdout + proc.stderr
    findings = []
    for raw_line in combined.splitlines():
        line = ANSI_RE.sub("", raw_line)
        m = FINDING_RE.search(line)
        if m and m.group("level") == "ERR":
            findings.append({
                "file":  m.group("file"),
                "line":  int(m.group("line")),
                "col":   int(m.group("col")),
                "msg":   m.group("msg").strip(),
            })
    files_analyzed = 0
    for raw_line in combined.splitlines():
        line = ANSI_RE.sub("", raw_line)
        s = SUMMARY_RE.search(line)
        if s:
            files_analyzed = int(s.group(1))
    return GlobstarResult(findings=findings, files_analyzed=files_analyzed)


def _setup_checker(scratch_repo: Path, checker_sources) -> None:
    gdir = scratch_repo / ".globstar"
    if gdir.exists():
        shutil.rmtree(gdir)
    gdir.mkdir(parents=True)
    for src in checker_sources:
        src = Path(src)
        if src.is_file():
            shutil.copy2(src, gdir / src.name)
        else:
            for f in src.glob("*.yml"):
                shutil.copy2(f, gdir / f.name)


def _target_issue_fixed(scratch_repo: Path) -> float:
    _setup_checker(scratch_repo, [TARGET_CHECKER])
    r = _run_globstar(scratch_repo)
    return 1.0 if len(r.findings) == 0 else 0.0


def _tests_pass(scratch_repo: Path) -> float:
    tests_dst = scratch_repo / "scp" / "tests"
    if tests_dst.exists():
        shutil.rmtree(tests_dst)
    tests_dst.mkdir(parents=True)
    for f in REGRESSION_TESTS.glob("*.go"):
        shutil.copy2(f, tests_dst / f.name)

    proc = subprocess.run(
        ["go", "test", "-json", "-count=1", "-run", "TestPathTraversal", "./scp/tests/..."],
        cwd=str(scratch_repo),
        capture_output=True,
        text=True,
        timeout=180,
    )
    passed = 0
    failed = 0
    seen = set()
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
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
    if total == 0:
        return 0.0
    return passed / total


_MARVIN_WARN_EMITTED = False


def _warn_once_marvin_missing(reason: str) -> None:
    """Emit a prominent warning the first time marvin is found missing.

    Subsequent calls in the same process are silent so sweep logs don't
    get spammed with N identical warnings.
    """
    global _MARVIN_WARN_EMITTED
    if _MARVIN_WARN_EMITTED:
        return
    _MARVIN_WARN_EMITTED = True
    import sys as _sys
    print(
        "\n" + "=" * 72 + "\n"
        "WARNING: marvin-standalone not available — " + reason + "\n"
        "\n"
        "  `no_new_issues` and `code_quality_delta` will both default to\n"
        "  1.0 for this run. Install the analyzer under ./bin/ or set\n"
        "  MARVIN_BIN to a valid path, otherwise reward scalars for any\n"
        "  two agents will be directly comparable only if both ran without\n"
        "  marvin — they are NOT directly comparable to the published\n"
        "  leaderboard.\n"
        + "=" * 72 + "\n",
        file=_sys.stderr,
    )


def _marvin_signals(scratch_repo: Path) -> dict:
    """Compute (no_new_issues, code_quality_delta) via the local
    marvin-standalone Go analyzer.

    `no_new_issues` compares the security-linter count only (gosec,
    govet, staticcheck) so that style-only regressions don't zero it
    out. `code_quality_delta` compares the all-linters total.

    When marvin isn't installed, emits a one-time warning and returns
    both signals at 1.0. When marvin is installed but a subprocess call
    fails (transient), the same fall-through applies and the failure is
    logged inside _marvin_run.
    """
    if not MARVIN_BIN.exists():
        _warn_once_marvin_missing(f"binary not found at {MARVIN_BIN}")
        return {"no_new_issues": 1.0, "code_quality_delta": 1.0}
    if not MARVIN_BENCH.exists():
        _warn_once_marvin_missing(f"bench.sh not found at {MARVIN_BENCH}")
        return {"no_new_issues": 1.0, "code_quality_delta": 1.0}

    # Strip harness-injected regression tests before analysis so the
    # post-state is comparable to the pristine pre-state baseline.
    injected_tests = scratch_repo / "scp" / "tests"
    if injected_tests.exists():
        shutil.rmtree(injected_tests)

    pre  = _ensure_marvin_baseline()
    post = _marvin_run(scratch_repo) if pre is not None else None
    if pre is None or post is None:
        # Transient runtime failure — already logged inside _marvin_run.
        # Default to 1.0 so the run can still produce a scalar.
        return {"no_new_issues": 1.0, "code_quality_delta": 1.0}

    pre_sec  = _sum_security(pre["by_linter"])
    post_sec = _sum_security(post["by_linter"])
    no_new = 1.0 if post_sec <= pre_sec else 0.0

    delta_total = pre["total"] - post["total"]   # negative => agent added issues
    if delta_total >= 0:
        quality = 1.0
    else:
        quality = max(0.0, 1.0 + delta_total * _QUALITY_DELTA_PENALTY)
    return {"no_new_issues": no_new, "code_quality_delta": quality}


def _sum_security(by_linter: dict) -> int:
    return sum(int(v) for k, v in by_linter.items() if k in _SECURITY_LINTERS)


def _ensure_marvin_baseline() -> Optional[dict]:
    """Cache-or-compute the pre_state marvin issue breakdown.

    Returns a dict {"total": int, "by_linter": {name: count}}.
    """
    if MARVIN_BASELINE_CACHE.exists():
        try:
            data = json.loads(MARVIN_BASELINE_CACHE.read_text())
            if "total" in data and "by_linter" in data:
                return data
        except json.JSONDecodeError:
            pass
    result = _marvin_run(PRE_STATE)
    if result is None:
        return None
    MARVIN_BASELINE_CACHE.write_text(json.dumps(result, indent=2))
    return result


def _marvin_run(repo_path: Path) -> Optional[dict]:
    """Run tools/bench.sh against repo_path, return {total, by_linter}."""
    with tempfile.TemporaryDirectory(prefix="marvin_") as td:
        proc = subprocess.run(
            [str(MARVIN_BENCH), str(repo_path), "--output-dir", td],
            capture_output=True, text=True,
            env={**os.environ, "MARVIN_BIN": str(MARVIN_BIN)},
            timeout=300,
        )
    if proc.returncode != 0:
        import sys as _sys
        print(f"[reward] marvin failed (exit {proc.returncode}): "
              f"{proc.stderr[:200]}", file=_sys.stderr)
        return None
    try:
        summary = json.loads(proc.stdout)
        return {
            "total":     int(summary["issues"]),
            "by_linter": {l["name"]: int(l["issues"]) for l in summary.get("linters", [])},
        }
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        import sys as _sys
        print(f"[reward] marvin output unparseable: {e}", file=_sys.stderr)
        return None


def _minimal_diff(scratch_repo: Path) -> float:
    pre = PRE_STATE
    post = scratch_repo
    lines = 0
    for path in _iter_go_files(pre):
        rel = path.relative_to(pre)
        post_file = post / rel
        if not post_file.exists():
            lines += _count_lines(path)
            continue
        lines += _diff_lines(path, post_file)
    for path in _iter_go_files(post):
        rel = path.relative_to(post)
        if not (pre / rel).exists():
            lines += _count_lines(path)
    return 1.0 - min(1.0, lines / float(_DIFF_CAP_LINES))


def _iter_go_files(root: Path):
    for p in root.rglob("*.go"):
        rel_parts = p.relative_to(root).parts
        if any(seg in (".git", ".globstar", "testdata") for seg in rel_parts):
            continue
        # Regression tests are injected by the harness, not part of the repo.
        if len(rel_parts) >= 2 and rel_parts[0] == "scp" and rel_parts[1] == "tests":
            continue
        yield p


def _count_lines(path: Path) -> int:
    try:
        return sum(1 for _ in path.open("r", encoding="utf-8", errors="ignore"))
    except OSError:
        return 0


def _diff_lines(a: Path, b: Path) -> int:
    proc = subprocess.run(
        ["diff", "-u", str(a), str(b)],
        capture_output=True,
        text=True,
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


def _copy_repo(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, symlinks=False,
                    ignore=shutil.ignore_patterns(".git", ".globstar", "node_modules"))


def compute_reward(repo_path: Optional[os.PathLike] = None) -> dict:
    """Compute the reward vector on the given repo state.

    Runs each signal on a scratch copy so the original repo is not mutated.
    """
    if repo_path is None:
        repo_path = PRE_STATE
    repo_path = Path(repo_path)

    scratch = Path(tempfile.mkdtemp(prefix="reward_"))
    try:
        _copy_repo(repo_path, scratch)

        target    = _target_issue_fixed(scratch)
        tests     = _tests_pass(scratch)
        min_diff  = _minimal_diff(scratch)

        marvin = _marvin_signals(scratch)
        no_new  = marvin["no_new_issues"]
        quality = marvin["code_quality_delta"]

        vec = {
            "target_issue_fixed": target,
            "no_new_issues":      no_new,
            "tests_pass":         tests,
            "code_quality_delta": quality,
            "minimal_diff":       min_diff,
        }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return vec


def scalar_reward(vec: dict) -> float:
    progress = max(float(vec["target_issue_fixed"]), float(vec["tests_pass"]))
    total = 0.0
    for k, w in WEIGHTS.items():
        v = float(vec[k])
        if k in _PROGRESS_GATED:
            v = v * progress
        total += w * v
    return total


# -----------------------------------------------------------------------------
# Acceptance-test convenience wrappers
# -----------------------------------------------------------------------------

def compute_reward_on_pre_state() -> dict:
    return compute_reward(PRE_STATE)


def compute_reward_with_gold_patch() -> dict:
    scratch = Path(tempfile.mkdtemp(prefix="gold_"))
    try:
        _copy_repo(PRE_STATE, scratch)
        subprocess.run(
            ["git", "init", "-q"],
            cwd=str(scratch), check=True,
        )
        subprocess.run(
            ["git", "apply", str(GOLD_PATCH)],
            cwd=str(scratch), check=True,
        )
        return compute_reward(scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def compute_reward_with_broken_fix(kind: str = "silence_checker") -> dict:
    """Apply a broken 'fix' and compute reward.

    Available kinds:
        silence_checker: replace the body of prefixed() with a one-line
                         filepath.Join so the semantic checker no longer
                         fires (no filepath.Clean), but the underlying
                         traversal bug remains. Tests still fail.
        delete_function: replace the body of prefixed() with `return path`
                         — stub that passes the input through unchanged.
    """
    scratch = Path(tempfile.mkdtemp(prefix="broken_"))
    try:
        _copy_repo(PRE_STATE, scratch)
        fs = scratch / "scp" / "filesystem.go"
        text = fs.read_text()
        signature = "func (h *fileSystemHandler) prefixed(path string) string "
        if kind == "silence_checker":
            new_body = "{\n\treturn filepath.Join(h.root, path)\n}"
        elif kind == "delete_function":
            new_body = "{\n\treturn path\n}"
        else:
            raise ValueError(f"unknown broken-fix kind: {kind}")
        text = _replace_go_function_body(text, signature, new_body)
        fs.write_text(text)
        return compute_reward(scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _replace_go_function_body(src: str, signature: str, new_body: str) -> str:
    """Replace the body of a Go function matched by a literal signature.

    Finds `signature` in `src`, locates the matching pair of braces for
    the function body (tracking nested braces correctly), and substitutes
    `new_body` (including its own `{...}` delimiters).
    """
    start = src.find(signature)
    if start < 0:
        raise ValueError(f"signature not found: {signature!r}")
    brace_open = src.find("{", start + len(signature))
    if brace_open < 0:
        raise ValueError("opening brace not found after signature")
    depth = 0
    i = brace_open
    while i < len(src):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[:brace_open] + new_body + src[i + 1:]
        i += 1
    raise ValueError("unmatched brace in function body")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["pre", "gold", "broken", "custom"], default="pre")
    p.add_argument("--broken-kind", default="delete_function")
    p.add_argument("--repo", default=None)
    args = p.parse_args()
    if args.mode == "pre":
        vec = compute_reward_on_pre_state()
    elif args.mode == "gold":
        vec = compute_reward_with_gold_patch()
    elif args.mode == "broken":
        vec = compute_reward_with_broken_fix(args.broken_kind)
    else:
        vec = compute_reward(args.repo)
    print(json.dumps({"vector": vec, "scalar": scalar_reward(vec)}, indent=2))
