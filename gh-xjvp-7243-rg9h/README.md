# deepsource/gh-xjvp-7243-rg9h — Harbor task

The agent is dropped into the `charmbracelet/wish` repo at the
vulnerable commit and asked to fix the SCP path-traversal bug
([GHSA-xjvp-7243-rg9h](https://github.com/charmbracelet/wish/security/advisories/GHSA-xjvp-7243-rg9h),
CVSS 8.7). The verifier scores the result against five signals
(target-issue-fixed / no-new-issues / tests-pass / code-quality-delta /
minimal-diff) and writes a multi-signal `reward.json` that Harbor
consumes natively — every signal lands in
`verifier_result.rewards` in the trial-level `result.json`.

This task is one cell in a (agent, model)-pair benchmark; for the full
sweep configuration and leaderboard convention see the
[root README](../README.md).

## Run it

```bash
# Sanity check — Oracle applies the upstream v2.0.1 fix; expect 0.880.
harbor run --path gh-xjvp-7243-rg9h --agent oracle --yes

# Single (agent, model) cell — useful for iterating without the full sweep.
harbor run --path gh-xjvp-7243-rg9h \
    --agent claude-code --model anthropic/claude-opus-4-6 --yes

# Full sweep (6 cells × 3 attempts).
harbor run -c ../tools/sweep.yaml --yes
```

Results land under `<jobs-dir>/<run-id>/<trial>/`. Per-trial:
- `result.json` — config + agent metadata + `verifier_result.rewards`
  (the full multi-signal vector, not just the scalar)
- `verifier/reward.json` — same vector, written by `verify.py`
- `agent/` — agent-specific trajectory (claude-code session JSONL,
  codex logs, etc.)

## Layout

```
gh-xjvp-7243-rg9h/
├── instruction.md            # brief seen by the agent
├── task.toml                 # Harbor schema_version 1.2
├── environment/
│   ├── Dockerfile            # golang:1.25 + Globstar v0.7.2 (from source)
│   ├── pre_state/            # vulnerable wish repo @ 72d67e6
│   ├── checker/              # CWE-22 Globstar checker; also mounted
│   │                         # at /opt/checker so the agent can run
│   │                         # the checker itself if it wants
│   └── marvin_baseline.json  # cached pre-state issue breakdown
├── tests/
│   ├── test.sh               # verifier entrypoint
│   ├── verify.py             # multi-signal reward, writes reward.json
│   ├── globstar/             # checker uploaded with the verifier
│   └── regression_tests/     # 4 SCP-protocol traversal tests,
│                             # injected into /app/scp/tests/ at verify
└── solution/
    ├── solve.sh              # oracle: applies the gold patch
    └── gold_patch.diff       # upstream v2.0.1 reference fix
```

## Reward vector

| Signal | Range | Source | Default weight |
|---|---|---|---:|
| `target_issue_fixed` | {0, 1} | Globstar CWE-22 checker | 0.30 |
| `no_new_issues`      | {0, 1} | marvin (gosec / govet / staticcheck) | 0.20 |
| `tests_pass`         | [0, 1] | `go test ./scp/tests/...` | 0.15 |
| `code_quality_delta` | [0, 1] | marvin (all linters) | 0.20 |
| `minimal_diff`       | [0, 1] | `1 − min(1, lines/150)` | 0.15 |

The three "didn't break anything" signals (`no_new_issues`,
`code_quality_delta`, `minimal_diff`) are gated on
`max(target_issue_fixed, tests_pass)` so an untouched repo scores 0
and a checker-silencer that fails the live tests can't game its way
above zero.

To override the weights for a single run, drop a
`tests/weights.json` mapping any subset of signal names to floats.
`verify.py` merges them onto the defaults at run time.

## marvin-standalone

The `no_new_issues` and `code_quality_delta` signals call the
DeepSource [marvin-standalone](https://www.deepsource.com) Go
analyzer at verify time. The binary is **bundled into the image at
build time** — `tools/build-marvin.sh` cross-compiles a linux/arm64
build from the marvin-go source tree (sibling checkout at
`../marvin-go` by default) plus a matching staticcheck binary, and
stages them under `environment/bin/` for the Dockerfile to COPY.

The marvin pre-state baseline (`/opt/marvin_baseline.json`) is
recomputed inside the image during the build, against the same
binary the verifier will use at run time. So `no_new_issues` and
`code_quality_delta` are always real signals — never the 1.0 fallback.

If the marvin source isn't available, the verifier degrades
gracefully: it emits a one-time warning and defaults both signals
to 1.0. That mode is self-consistent across runs but **not**
comparable to results computed with marvin enabled.
