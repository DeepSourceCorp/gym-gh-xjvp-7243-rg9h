# deepsource/gh-xjvp-7243-rg9h — Harbor task

A [Harbor](https://www.harborframework.com) port of the
`deepsource-gym` CWE-22 path-traversal task.

The agent is dropped into the `charmbracelet/wish` repo at the
vulnerable commit and asked to fix the SCP path-traversal bug
([GHSA-xjvp-7243-rg9h](https://github.com/charmbracelet/wish/security/advisories/GHSA-xjvp-7243-rg9h),
CVSS 8.7). The verifier scores the result against five signals
(target-issue-fixed / no-new-issues / tests-pass / code-quality-delta /
minimal-diff) and writes a multi-signal `reward.json` that Harbor
picks up natively.

## Run it

```bash
# Default — uses the Oracle agent (applies the upstream v2.0.1 fix).
# Sanity-tests the verifier against a known-good fix.
harbor run --path gh-xjvp-7243-rg9h --agent oracle --yes

# Run a frontier model.
harbor run --path gh-xjvp-7243-rg9h \
    --agent claude-code --model anthropic/claude-opus-4-1 --yes

# Enable the marvin-dependent signals (requires a Linux marvin-standalone
# binary mounted into the verifier sandbox).
harbor run --path gh-xjvp-7243-rg9h --agent oracle --yes \
    --ve MARVIN_BIN=/path/to/marvin-standalone
```

Results land under `jobs/<timestamp>/...`. The reward vector is at
`<trial_dir>/verifier/reward.json` and the scalar is at
`<trial_dir>/verifier/reward.txt`.

## Layout

```
gh-xjvp-7243-rg9h/
├── instruction.md            # task brief seen by the agent
├── task.toml                 # Harbor schema_version 1.2
├── README.md                 # this file
├── environment/
│   ├── Dockerfile            # golang:1.25 + Globstar v0.7.2 from source
│   ├── pre_state/            # vulnerable wish repo @ 72d67e6
│   ├── checker/              # CWE-22 Globstar checker (also at /opt/checker
│   │                         # in the running container, so the agent can
│   │                         # invoke it themselves)
│   └── marvin_baseline.json  # cached marvin pre-state breakdown
├── tests/
│   ├── test.sh               # verifier entrypoint
│   ├── verify.py             # multi-signal reward, writes reward.json
│   ├── globstar/             # checker uploaded with the verifier
│   └── regression_tests/     # 4 SCP-protocol tests, injected into
│                             # /app/scp/tests/ at verify time
└── solution/
    ├── solve.sh              # oracle: applies the gold patch
    └── gold_patch.diff       # upstream v2.0.1 reference fix
```

## Reward vector

| Signal | Range | Source | Weight |
|---|---|---|---|
| `target_issue_fixed` | {0, 1} | Globstar CWE-22 checker | 0.30 |
| `no_new_issues`      | {0, 1} | marvin (gosec/govet/staticcheck) | 0.20 |
| `tests_pass`         | [0, 1] | `go test ./scp/tests/...` | 0.15 |
| `code_quality_delta` | [0, 1] | marvin (all linters) | 0.20 |
| `minimal_diff`       | [0, 1] | `1 - min(1, lines/150)` | 0.15 |

The "didn't break anything" signals (`no_new_issues`,
`code_quality_delta`, `minimal_diff`) are gated on
`max(target_issue_fixed, tests_pass)` so an unedited repo scores 0.

Weights are applied directly inside `tests/verify.py`. To override,
drop a `tests/weights.json` next to `verify.py` mapping any subset of
the five signal names to floats.

## marvin-standalone

The `no_new_issues` and `code_quality_delta` signals depend on the
DeepSource [marvin-standalone](https://www.deepsource.com) Go
analyzer. The binary is platform-specific and not bundled in the
image. When `MARVIN_BIN` is unset the verifier emits a warning and
both signals fall back to `1.0` — runs without marvin are
self-consistent but **not** comparable to the published leaderboard
on the [main branch](../README.md).

## Relationship to the original env

The pre-Harbor environment under `env_gh-xjvp-7243-rg9h/` (still in
the repo) is the source of truth for the task content — this
directory is a translation layer. The 36-rollout baseline in
`baselines/` was produced against the original layout via
`tools/run_agent.py`; rerunning under Harbor will produce a parallel
leaderboard that the dashboard can render side-by-side.
