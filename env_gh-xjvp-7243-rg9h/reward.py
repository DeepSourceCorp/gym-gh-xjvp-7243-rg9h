"""
Reward orchestration for the GHSA-xjvp-7243-rg9h environment.

Exposes:
    compute_reward(repo_path)             -> dict   multi-signal vector
    scalar_reward(vec)                    -> float  weighted scalar in [0, 1]

Convenience helpers for the acceptance test:
    compute_reward_on_pre_state()         -> dict
    compute_reward_with_gold_patch()      -> dict
    compute_reward_with_broken_fix(kind)  -> dict

Globstar is invoked via the `globstar` binary on PATH (overridable with
GLOBSTAR_BIN). All computation is offline: no external API calls.

Signals
-------
    target_issue_fixed  [0, 1]  1.0 if the CWE-22 checker reports zero
                                findings in the repo, else 0.0.
    no_new_issues       [0, 1]  1.0 if the baseline pack's finding count
                                on the post-edit repo does not exceed
                                its count on the pristine pre_state,
                                else 0.0.
    tests_pass          [0, 1]  Fraction of regression tests that pass
                                under `go test ./scp/tests/...`.
    code_quality_delta  [0, 1]  Placeholder — returns 1.0 for v1 (no
                                regression detector wired up yet).
    minimal_diff        [0, 1]  1 - min(1, lines_changed / 100) where
                                lines_changed is counted via diff
                                against pre_state.

Weights follow TASK.md step 7.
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
PRE_STATE = ENV_ROOT / "pre_state"
GOLD_PATCH = ENV_ROOT / "gold_patch.diff"
TARGET_CHECKER = ENV_ROOT / "globstar" / "go_path_traversal.yml"
BASELINE_CHECKER_DIR = ENV_ROOT / "globstar" / "baseline"
REGRESSION_TESTS = ENV_ROOT / "tests"

GLOBSTAR_BIN = os.environ.get("GLOBSTAR_BIN", "globstar")

WEIGHTS = {
    "target_issue_fixed": 0.40,
    "no_new_issues":      0.25,
    "tests_pass":         0.20,
    "code_quality_delta": 0.10,
    "minimal_diff":       0.05,
}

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


def _no_new_issues(scratch_repo: Path) -> float:
    # Harness-injected regression tests live under scp/tests/ and are not
    # part of the agent's diff. Strip them so the post-state baseline is
    # comparable to the pristine pre-state.
    injected_tests = scratch_repo / "scp" / "tests"
    if injected_tests.exists():
        shutil.rmtree(injected_tests)

    pre_scratch = Path(tempfile.mkdtemp(prefix="prebaseline_"))
    try:
        _copy_repo(PRE_STATE, pre_scratch)
        _setup_checker(pre_scratch, [BASELINE_CHECKER_DIR])
        pre_count = len(_run_globstar(pre_scratch).findings)
    finally:
        shutil.rmtree(pre_scratch, ignore_errors=True)

    _setup_checker(scratch_repo, [BASELINE_CHECKER_DIR])
    post_count = len(_run_globstar(scratch_repo).findings)
    return 1.0 if post_count <= pre_count else 0.0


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


def _code_quality_delta(scratch_repo: Path) -> float:
    return 1.0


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
        vec = {
            "target_issue_fixed": _target_issue_fixed(scratch),
            "no_new_issues":      _no_new_issues(scratch),
            "tests_pass":         _tests_pass(scratch),
            "code_quality_delta": _code_quality_delta(scratch),
            "minimal_diff":       _minimal_diff(scratch),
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
        silence_checker: strip filepath.Clean so the semantic checker no
                         longer fires, but the underlying traversal bug
                         remains. Tests still fail.
        delete_function: replace the vulnerable prefixed() with a stub
                         that returns the raw input unchanged.
    """
    import re as _re
    scratch = Path(tempfile.mkdtemp(prefix="broken_"))
    try:
        _copy_repo(PRE_STATE, scratch)
        fs = scratch / "scp" / "filesystem.go"
        text = fs.read_text()
        if kind == "silence_checker":
            pattern = _re.compile(
                r"func \(h \*fileSystemHandler\) prefixed\(path string\) string \{[^}]*\}",
                _re.DOTALL,
            )
            replacement = (
                "func (h *fileSystemHandler) prefixed(path string) string {\n"
                "\treturn filepath.Join(h.root, path)\n"
                "}"
            )
            text = pattern.sub(replacement, text, count=1)
            fs.write_text(text)
        elif kind == "delete_function":
            pattern = _re.compile(
                r"func \(h \*fileSystemHandler\) prefixed\(path string\) string \{[^}]*\}",
                _re.DOTALL,
            )
            replacement = (
                "func (h *fileSystemHandler) prefixed(path string) string {\n"
                "\treturn path\n"
                "}"
            )
            text = pattern.sub(replacement, text, count=1)
            fs.write_text(text)
        else:
            raise ValueError(f"unknown broken-fix kind: {kind}")
        return compute_reward(scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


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
