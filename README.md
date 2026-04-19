# deepsource-gym — GHSA-xjvp-7243-rg9h worked example

A single reinforcement-learning environment that teaches a coding agent
to fix a real-world security vulnerability: a CWE-22 path-traversal bug
in the Charm [`wish`](https://github.com/charmbracelet/wish) SSH library.

This repo is a worked example of the DeepSource-Gym construction
pattern — **CVE → checker → environment → reward → validation** — in
one vulnerability, end-to-end. A second project will generalize to a
pipeline over many vulnerabilities.

## Layout

```
.
├── env_gh-xjvp-7243-rg9h/       # the environment pack
│   ├── spec.json                # metadata (SHAs, CVSS, weights, ...)
│   ├── Dockerfile               # reproducible build
│   ├── pre_state/               # vulnerable wish snapshot at 72d67e6
│   ├── gold_patch.diff          # reference fix (held out at rollout time)
│   ├── reward.py                # multi-signal reward orchestrator
│   ├── harness.py               # verifiers-compatible interface
│   ├── globstar/
│   │   ├── go_path_traversal.yml          # target CWE-22 checker
│   │   ├── baseline/*.yml                 # generic Go security pack
│   │   └── tests/{positive,negative}/     # checker unit tests
│   └── tests/                   # four regression tests (Go)
├── tools/
│   ├── build.sh                 # builds the Docker image
│   ├── acceptance_test.sh       # three-part acceptance test
│   └── run_agent.py             # runs a frontier model through the env
└── docs/
    └── checker_design.md        # how the checker works and why it generalizes
```

## Quickstart

```bash
# 1. Build the reproducible image (needs Docker)
./tools/build.sh

# 2. Run the three-part acceptance test (host-native, fast)
./tools/acceptance_test.sh

# 2b. Or run it inside Docker
./tools/acceptance_test.sh --docker

# 3. Run a frontier-model baseline (requires ANTHROPIC_API_KEY)
./tools/run_agent.py --agent=claude --output baseline.json
```

### Local development (no Docker)

Globstar v0.7.2 (the first release with both the custom-YAML loader fix
and the custom-YAML execution fix) does not yet ship prebuilt Linux
binaries — the upstream goreleaser workflow is wedged on a ghcr.io push
step. Build the CLI from source:

```bash
git clone --depth=1 --branch=v0.7.2 https://github.com/DeepSourceCorp/globstar /tmp/globstar-src
cd /tmp/globstar-src && make generate-registry && go build -o /tmp/bin/globstar ./cmd/globstar
export GLOBSTAR_BIN=/tmp/bin/globstar

cd $OLDPWD/env_gh-xjvp-7243-rg9h
python3 reward.py --mode=pre        # pre_state: scalar = 0.00
python3 reward.py --mode=gold       # gold patch: scalar = 0.97
python3 reward.py --mode=broken     # silences checker only: scalar = 0.80
```

On macOS (darwin/arm64) the v0.7.2 release page has a prebuilt tarball
that was uploaded manually; `curl -sSL https://get.globstar.dev | sh`
will fetch it if `get.globstar.dev` has been updated to point at the
release, otherwise grab it from
<https://github.com/DeepSourceCorp/globstar/releases/tag/v0.7.2>.

## Vulnerability summary

| Field | Value |
|---|---|
| Advisory | [GHSA-xjvp-7243-rg9h](https://github.com/advisories/GHSA-xjvp-7243-rg9h) |
| CWE | CWE-22 (Path Traversal) |
| CVSS | 8.7 (High) |
| Repo | `charmbracelet/wish` |
| Vulnerable | commit `72d67e6` |
| Fixed | commit `1302abd` (merge) / tag `v2.0.1` |
| Root cause | `scp/filesystem.go` — `prefixed()` joins with root without post-join containment check |

Full advisory: https://api.osv.dev/v1/vulns/GHSA-xjvp-7243-rg9h

## Reward vector

| Signal | Weight | Definition |
|---|---:|---|
| `target_issue_fixed`  | 0.40 | 1.0 iff the CWE-22 checker has zero findings |
| `no_new_issues`       | 0.25 | 1.0 iff baseline findings don't exceed pre_state count |
| `tests_pass`          | 0.20 | Fraction of the four regression tests passing |
| `code_quality_delta`  | 0.10 | Placeholder for v1 (1.0 if no regression detected) |
| `minimal_diff`        | 0.05 | `1 − min(1, lines_changed / 150)` |

The scalar aggregates these with the weights above. `no_new_issues`,
`code_quality_delta`, and `minimal_diff` are gated on
`max(target_issue_fixed, tests_pass)` so that an untouched repo scores
zero rather than rewarding inaction.

## Baseline

| Configuration | Scalar | Notes |
|---|---:|---|
| Pre-state (untouched) | 0.000 | `target=0, tests=0`, all gated signals collapse to 0 |
| Gold patch (reference fix) | 0.970 | `target=1, tests=1, no_new=1, quality=1, diff=0.40` |
| Broken fix (silences checker, keeps bug) | 0.798 | `target=1, tests=0, no_new=1, quality=1, diff=0.96` |
| Claude Opus 4.7, 16 turns, 50s | 0.982 | `target=1, tests=1, no_new=1, quality=1, diff=0.65` — produced a containment-check fix semantically equivalent to the gold patch |

See `tools/run_agent.py` to reproduce the frontier-model baseline.

## Non-goals

- This is one worked environment, not a pipeline for many CVEs.
- Reward computation is offline — no DeepSource Cloud dependency.
- No trainer or RL loop is shipped; external trainers consume the env.
- Optimized for "works on a dev laptop and inside Docker," not for scale.
