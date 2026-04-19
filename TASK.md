# Build an end-to-end RL environment for GHSA-xjvp-7243-rg9h (Wish SCP Path Traversal)

## Your mission

Build a complete, working, reproducible RL training environment that teaches a coding agent to fix a real-world security vulnerability. This environment will be shipped to AI labs for use in reinforcement learning of code agents.

The vulnerability is a path traversal in the Charm `wish` SSH library. Full advisory: https://api.osv.dev/v1/vulns/GHSA-xjvp-7243-rg9h

Success criteria (all must hold):

1. A containerized environment where an agent can attempt to fix the vulnerability
2. A Globstar checker that detects the vulnerability class (not just this one instance) — this is the primary reward signal
3. Regression tests adapted from the advisory's proof-of-concept, which fail on the vulnerable code and pass on the fixed code
4. A reward function that emits a multi-signal reward vector
5. A three-part acceptance test that the environment passes deterministically

**Do not hand-write a checker that only matches the literal Wish code.** Write a semantic Common Weakness Enumeration 22 (CWE-22) checker for Go that would also catch similar bugs in other codebases. The whole point is reusability.

## Background context

### What is an RL environment

An RL environment is a containerized, resettable task where an agent attempts to accomplish a goal and gets graded on the outcome. For code, it looks like: the agent starts with a buggy codebase, edits files, runs tests, and is rewarded based on whether it fixed the bug. Labs train models by running millions of these rollouts.

Reference implementations to study:
- SWE-bench Verified: https://github.com/swe-bench/SWE-bench — canonical Python issue-fix benchmark
- Prime Intellect verifiers: https://github.com/PrimeIntellect-ai/verifiers — open framework we target for compatibility
- R2E-Gym: https://github.com/R2E-Gym/R2E-Gym — current state of the art for procedural environment generation

### What is Globstar

Globstar (https://github.com/DeepSourceCorp/globstar) is DeepSource's open-source static analysis toolkit. Checkers are written in YAML using tree-sitter S-expression queries. Read the README and the `.globstar/*.yml` examples in the repo before writing the checker for this task.

Install Globstar:
```bash
curl -sSL https://get.globstar.dev | sh
mv ./bin/globstar /usr/local/bin/
globstar --help
```

### The vulnerability

From the advisory:

**Root cause** in `scp/filesystem.go` lines 42-48:

```go
func (h *fileSystemHandler) prefixed(path string) string {
    path = filepath.Clean(path)
    if strings.HasPrefix(path, h.root) {
        return path
    }
    return filepath.Join(h.root, path)
}
```

The function calls `filepath.Clean` on untrusted input, then passes it to `filepath.Join` with the root, without verifying the resulting path stays within the root. A path like `../../../etc/passwd` survives `Clean`, fails the `HasPrefix` check, and gets joined — producing a path that escapes the root.

**Remediation** (from the advisory, this is what the agent should produce, roughly):

```go
func (h *fileSystemHandler) prefixed(path string) (string, error) {
    joined := filepath.Join(h.root, filepath.Clean("/"+path))
    if !strings.HasPrefix(joined, h.root+string(filepath.Separator)) && joined != h.root {
        return "", fmt.Errorf("path traversal detected: %q resolves outside root", path)
    }
    return joined, nil
}
```

There are also sanitization fixes needed in `scp/copy_from_client.go` for filename parsing.

### The repo

- Repo: `https://github.com/charmbracelet/wish`
- Module path: `charm.land/wish/v2` (newer) or `github.com/charmbracelet/wish` (v1)
- License: MIT (verify this)
- Vulnerable state: commit `72d67e6` on the v2 branch, or equivalent on v1
- Fixed state: v2.0.1 tag
- Language: Go

## Repo structure you'll produce

Create a new repo with the following structure:

```
.
├── README.md                              # overview of this environment pack
├── env_gh-xjvp-7243-rg9h/                 # the environment itself
│   ├── spec.json                          # metadata
│   ├── Dockerfile                         # reproducible build
│   ├── pre_state/                         # vulnerable repo snapshot (git-checked-out, not .tar for readability)
│   ├── gold_patch.diff                    # reference fix; held out from agent at rollout time
│   ├── reward.py                          # reward orchestration
│   ├── globstar/
│   │   ├── go_path_traversal.yml          # THE primary checker for CWE-22 in Go
│   │   └── baseline/                      # small baseline security pack for no_new_issues signal
│   │       └── go_security_baseline.yml
│   ├── tests/                             # regression tests (Go)
│   │   ├── path_traversal_write_test.go
│   │   ├── path_traversal_read_test.go
│   │   ├── path_traversal_mkdir_test.go
│   │   └── path_traversal_glob_test.go
│   ├── harness.py                         # verifiers-compatible interface
│   └── README.md                          # human-readable task description
├── tools/
│   ├── build.sh                           # builds the Docker image
│   ├── acceptance_test.sh                 # runs the three-part acceptance test
│   └── run_agent.py                       # runs a frontier model through the env end-to-end (for validation)
└── docs/
    └── checker_design.md                  # short doc explaining the checker's approach
```

## Step-by-step plan

Work in the order listed. At each step, verify before moving on. Each step has an explicit done-condition.

### Step 1: Set up the repo and fetch the vulnerable code

Clone the wish repo and identify the right pre-state commit and fixed-state commit.

```bash
git clone https://github.com/charmbracelet/wish pre_state/
cd pre_state/
# Find the pre-vulnerable commit (the one just before the fix)
git log --oneline | head -20
# Advisory points to commit 72d67e6 as "current main" at disclosure time
# Find the commit tagged v2.0.1 (the fix)
git tag | grep 2.0
git log --oneline v2.0.1 | head -5
```

Verify the repo is MIT licensed. If not, stop — we can only use permissively-licensed repos.

**Done when:** `pre_state/` contains the wish repo checked out at the latest vulnerable commit, and you've identified the fix commit.

### Step 2: Extract the gold patch

Generate the diff between the vulnerable state and the fixed state, scoped only to the security fix (not unrelated changes in v2.0.1 if any):

```bash
# Identify the specific fix commit (not just the release commit)
git log --all --oneline | grep -i -E "traversal|security|scp|path" | head
# Generate the diff
git diff <vulnerable_sha> <fix_sha> -- scp/ > gold_patch.diff
```

Review the diff manually. It should be a focused security fix touching `scp/filesystem.go` and possibly `scp/copy_from_client.go` and `scp/scp.go`.

**Done when:** `gold_patch.diff` exists and is scoped to the security fix only.

### Step 3: Write the regression tests

The advisory includes four PoC tests in its validated test output:

- `TestPathTraversalWrite` — writes file outside root via SCP protocol
- `TestPathTraversalWriteRecursiveDir` — creates directories outside root
- `TestPathTraversalRead` — reads `/etc/passwd` (or equivalent) via `scp -f`
- `TestPathTraversalGlob` — enumerates files outside root via glob pattern

Adapt these into real Go test files using `golang.org/x/crypto/ssh` and the public `wish`/`scp` APIs. The tests should:

1. Create a temporary root directory and a sibling "secret" directory with a known file
2. Start a Wish SCP server rooted at the temp directory (no auth, for test simplicity)
3. Attempt the traversal via the relevant protocol path
4. **Fail** (i.e., report "traversal confirmed") on the vulnerable code
5. **Pass** (i.e., report "traversal blocked") on the fixed code

Place them in `tests/` as standalone Go files. They should run via `go test ./tests/...`.

**Done when:**
```bash
# On vulnerable pre_state: all four tests fail (vulnerability confirmed)
cd pre_state/ && go test ./tests/... 2>&1 | grep -E "FAIL|PASS"

# With gold patch applied: all four tests pass
cd pre_state/ && git apply ../gold_patch.diff
go test ./tests/... 2>&1 | grep -E "FAIL|PASS"
```

### Step 4: Write the Globstar checker (the hardest part)

This is where most of your iteration will go. The goal is a semantic checker for CWE-22 path traversal in Go that:

- Fires on the vulnerable `prefixed()` function in `scp/filesystem.go`
- Does NOT fire on the fixed version
- Would also fire on structurally similar bugs in other Go codebases (reusability)
- Is hard to game by trivial syntactic tweaks

**Pattern to detect, described semantically:** A function that calls `filepath.Clean` (or equivalent path-cleaning) on a parameter, then passes the result to `filepath.Join` with a trusted root, without verifying that the joined result has the root as a prefix (i.e., without a containment check).

Start by reading Globstar's existing Go checkers in the `checkers/` directory of the Globstar repo to understand conventions. Read the YAML checker reference: https://globstar.dev/reference/checker-yaml.

Write the checker as `globstar/go_path_traversal.yml`. Skeleton:

```yaml
language: go
name: go_path_traversal_join_without_prefix_check
message: "Potential path traversal: filepath.Join of user-controlled path without root containment check."
category: security
severity: critical

pattern: >
    ; Tree-sitter S-expression query matching the vulnerable pattern.
    ; You will need to iterate on this. Start with a simpler pattern and refine.
    (function_declaration
      body: (block
        (short_var_declaration
          (call_expression
            function: (selector_expression
              operand: (identifier) @fp (#eq? @fp "filepath")
              field: (field_identifier) @clean (#eq? @clean "Clean"))))
        ; ... plus filepath.Join call ...
        ; ... absence of strings.HasPrefix validation ...
      )) @finding

description: |
  This detects the classic CWE-22 path traversal pattern where filepath.Clean is used
  defensively but the resulting path is then joined with a trusted root without verifying
  the joined path is still contained within the root.
```

**The checker must be tested against positive and negative cases.** Create a test directory `globstar/tests/` with small Go files:

- `positive/vulnerable_prefixed.go` — extracted minimal version of the Wish vulnerable code
- `positive/vulnerable_variant_1.go` — a slightly different shape of the same bug class
- `positive/vulnerable_variant_2.go` — another variant
- `negative/fixed_prefixed.go` — the fixed version
- `negative/unrelated_join.go` — legitimate filepath.Join usage that should not fire
- `negative/with_prefix_check.go` — code that does the right containment check

Run the checker against each and verify the correct behavior. Iterate on the tree-sitter query until all positive cases fire and all negative cases are clean.

**Done when:**
```bash
# Should report the finding
globstar check globstar/tests/positive/ --checkers globstar/go_path_traversal.yml

# Should report nothing
globstar check globstar/tests/negative/ --checkers globstar/go_path_traversal.yml

# Should fire on the vulnerable pre_state
globstar check pre_state/scp/ --checkers globstar/go_path_traversal.yml

# Should NOT fire after gold patch applied
cd pre_state && git apply ../gold_patch.diff
globstar check scp/ --checkers ../globstar/go_path_traversal.yml
```

### Step 5: Write the baseline checker pack

A small set of generic Go security rules used for the `no_new_issues` reward signal. These catch the agent if it "fixes" the target vulnerability by introducing a different security issue.

Include detection for at least:
- Unrestricted `os.Open` of user input
- Shell command construction via `exec.Command` with unvalidated user input
- SQL query construction via string concatenation

Place in `globstar/baseline/go_security_baseline.yml` as a multi-rule file or separate files.

**Done when:** running the baseline pack against both the vulnerable and fixed states produces no findings (neither state should introduce additional issues).

### Step 6: Write the Dockerfile

```dockerfile
FROM golang:1.22

# Install Globstar
RUN curl -sSL https://get.globstar.dev | sh \
    && mv ./bin/globstar /usr/local/bin/ \
    && globstar --version

# Copy environment contents
WORKDIR /env
COPY pre_state/ ./repo/
COPY tests/ ./repo/scp/tests/
COPY globstar/ ./globstar/
COPY reward.py harness.py ./

# Install Go dependencies
WORKDIR /env/repo
RUN go mod download

WORKDIR /env
CMD ["python3", "harness.py"]
```

**Done when:** `docker build` succeeds and `docker run` starts the harness without errors.

### Step 7: Write the reward function

`reward.py` takes a post-edit repo state and emits a reward vector:

```python
import subprocess, json, sys
from pathlib import Path

def compute_reward(repo_path: Path, target_checker: Path, baseline_checkers: Path) -> dict:
    """
    Compute the multi-signal reward vector on the post-edit state.
    All components are in [0, 1].
    """
    return {
        "target_issue_fixed": _check_target_fixed(repo_path, target_checker),
        "no_new_issues":      _check_no_new_issues(repo_path, baseline_checkers),
        "tests_pass":         _run_tests(repo_path),
        "code_quality_delta": _quality_delta(repo_path),
        "minimal_diff":       _minimal_diff(repo_path),
    }

def scalar_reward(vec: dict) -> float:
    return (
        0.40 * vec["target_issue_fixed"]
      + 0.25 * vec["no_new_issues"]
      + 0.20 * vec["tests_pass"]
      + 0.10 * vec["code_quality_delta"]
      + 0.05 * vec["minimal_diff"]
    )

# Implement the individual signal functions. Each shells out to globstar,
# go test, or git diff as appropriate.
```

Each signal function shells out to the appropriate tool:
- `target_issue_fixed`: run globstar with `go_path_traversal.yml`; 1.0 if no findings, 0.0 if any
- `no_new_issues`: run baseline pack; 1.0 if no new findings vs pre-state, 0.0 if any
- `tests_pass`: run `go test ./tests/...`; fraction of passing tests
- `code_quality_delta`: placeholder for v1; return 1.0 if no quality regression detected
- `minimal_diff`: compute lines-changed vs a reasonable max (say 100); `1 - min(1, changed/100)`

**Done when:** applying the gold patch yields scalar reward ≥ 0.95; leaving the repo untouched yields scalar reward ≤ 0.2.

### Step 8: Write the harness

`harness.py` exposes a verifiers-library-compatible interface:

```python
# Pseudocode — adapt to actual verifiers API from https://github.com/PrimeIntellect-ai/verifiers
class Env:
    def reset(self) -> dict:
        """Reset repo to pre_state, return initial observation."""

    def step(self, action: dict) -> tuple[dict, float, bool, dict]:
        """Apply action (file edit, test run, etc.), return (obs, reward, done, info)."""

    def _final_reward(self) -> dict:
        """Invoke reward.py on the current repo state."""
```

Read the verifiers library source and align naming, I/O, and conventions. Don't invent a new interface.

**Done when:** the harness can be loaded via `verifiers`' standard entry points and runs an agent to completion.

### Step 9: Write the three-part acceptance test

This is the non-negotiable quality gate. Create `tools/acceptance_test.sh`:

```bash
#!/usr/bin/env bash
set -e

# Test 1: Bug reproduces deterministically across 10 independent runs
for i in $(seq 1 10); do
    docker run --rm $IMAGE python3 -c "import reward; v = reward.compute_reward_on_pre_state(); assert v['target_issue_fixed'] == 0 and v['tests_pass'] < 0.5, 'Vulnerability should be present'"
done

# Test 2: Gold patch yields near-max reward
for i in $(seq 1 10); do
    docker run --rm $IMAGE python3 -c "import reward; v = reward.compute_reward_with_gold_patch(); assert reward.scalar_reward(v) >= 0.95, f'Gold patch should score near max, got {reward.scalar_reward(v)}'"
done

# Test 3: A broken fix yields interpretable partial reward
# (e.g., deletes the vulnerable function — tests fail but checker might pass)
for i in $(seq 1 10); do
    docker run --rm $IMAGE python3 -c "import reward; v = reward.compute_reward_with_broken_fix('delete_function'); r = reward.scalar_reward(v); assert 0.0 < r < 0.8, f'Broken fix should be partial, got {r}'"
done

echo "ALL ACCEPTANCE TESTS PASSED"
```

**Done when:** the script passes, no flakiness.

### Step 10: Validation with a real agent

Write `tools/run_agent.py` that runs a frontier model through the environment end-to-end. Use an API-based coding agent (pick whatever is easiest — Claude via Anthropic API, or the OpenHands agent against a model, or even a simple loop with direct API calls).

Run it. Record the trajectory and reward vector. This both validates the environment and produces a baseline number for the technical brief.

**Done when:** at least one run of a real model completes without infrastructure errors; whatever reward it achieves is the baseline.

### Step 11: Write the docs

- `env_gh-xjvp-7243-rg9h/README.md` — agent-facing task description: what the bug is (at a high level — don't give away the fix), what success looks like, what tools are available
- `README.md` at repo root — overview of what this is, how to run it, how to reproduce
- `docs/checker_design.md` — short doc (500-1000 words) explaining the semantic pattern the checker detects, why it's not gameable, and how you tested it

## Metadata file: spec.json

```json
{
  "id": "gh-xjvp-7243-rg9h",
  "source": "OSV",
  "cve_refs": ["GHSA-xjvp-7243-rg9h"],
  "cwe": ["CWE-22"],
  "cvss_score": 9.6,
  "severity": "critical",
  "language": "go",
  "repo": "charmbracelet/wish",
  "vulnerable_sha": "<fill in>",
  "fixed_sha": "<fill in>",
  "category": "path_traversal",
  "difficulty_estimate": "medium",
  "deepsource_gym_version": "0.1.0"
}
```

## Principles to follow

- **Iterate on the checker.** The tree-sitter query is the hardest artifact to get right. Expect 10+ revisions. Write positive and negative test cases first; let them drive the design.
- **Keep the agent-facing task description honest but non-leaky.** Tell the agent there is a path traversal vulnerability somewhere in `scp/`; don't give them the exact function name or the fix.
- **Don't ship flaky infrastructure.** If a test is non-deterministic, fix it or drop it. Labs reject entire batches over one flaky environment.
- **Don't invent a reward function format.** Align with what the `verifiers` library expects.
- **Cite everything.** Every piece of information in the task description should be traceable to the advisory or the actual code.

## Non-goals for this task

- **Do not** build a pipeline for multiple CVEs. This task is building ONE environment end-to-end as a worked example. A second task will generalize.
- **Do not** integrate with the DeepSource Cloud API. All reward computation must work offline with just the Globstar binary.
- **Do not** produce a training script or RL trainer. The environment is consumed by external trainers.
- **Do not** optimize for production scale. A single working environment on one developer's laptop is the bar.

## References (open these as needed)

- CVE advisory: https://api.osv.dev/v1/vulns/GHSA-xjvp-7243-rg9h
- Wish repo: https://github.com/charmbracelet/wish
- Globstar: https://github.com/DeepSourceCorp/globstar
- Globstar YAML reference: https://globstar.dev/reference/checker-yaml
- Tree-sitter query syntax: https://tree-sitter.github.io/tree-sitter/using-parsers/queries/1-syntax.html
- Tree-sitter playground: https://tree-sitter.github.io/tree-sitter/7-playground.html
- Tree-sitter Go grammar: https://github.com/tree-sitter/tree-sitter-go
- Prime Intellect verifiers: https://github.com/PrimeIntellect-ai/verifiers
- SWE-bench Verified for reference environment structure: https://github.com/swe-bench/SWE-bench

## Final deliverable

A single repo, runnable via:

```bash
git clone <this-repo>
cd <this-repo>
./tools/build.sh           # builds Docker image
./tools/acceptance_test.sh # runs three-part acceptance, must pass
./tools/run_agent.py       # runs a frontier model baseline
```

That demonstrates, in one worked example, the entire DeepSource-Gym construction pattern: CVE → checker → environment → reward → validation.
