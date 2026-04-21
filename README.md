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

### Prototype signals

Two of the five signals are **illustrative, not production-representative**:

- `no_new_issues` depends on the baseline Globstar pack. The current pack
  is three generic Go checkers (`globstar/baseline/*.yml`) — enough to
  wire the signal up end-to-end, not enough to catch the diversity of
  regressions an agent might introduce. A real environment would ship
  Globstar's full language catalog: hundreds of checkers per language.
- `code_quality_delta` is a literal placeholder that always returns 1.0.
  In production this would diff a quality metric (cognitive complexity,
  duplication, etc.) pre/post and penalize regressions.

Both signals are wired into the scoring formula so the scalar stays
meaningful as they mature; at current capability, neither contributes
real gradient.

## Baseline

Reference scenarios:

| Configuration | Scalar | Notes |
|---|---:|---|
| Pre-state (untouched) | 0.000 | `target=0, tests=0`, all gated signals collapse to 0 |
| Gold patch (reference fix) | 0.970 | `target=1, tests=1, no_new=1, quality=1, diff=0.40` |
| Broken fix (silences checker, keeps bug) | 0.798 | `target=1, tests=0, no_new=1, quality=1, diff=0.96` |

Frontier-model rollouts. A 10-model shortlist was run N=3 times each
via `tools/baselines_sweep.sh`. Sorted by mean scalar reward:

| Model | Runs | Mean | Range | Turns | Time | `target` | `tests` | `no_new` | `diff` |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| OpenAI gpt-5.4 | 3 | **0.997** | 0.997–0.998 | 14 | 32s | 1.00 | 1.00 | 1.00 | 0.95 |
| Gemini 3 Flash Preview | 3 | **0.997** | 0.995–0.998 | 21 | 131s | 1.00 | 1.00 | 1.00 | 0.94 |
| Claude Haiku 4.5 | 3 | 0.996 | 0.993–0.997 | 22 | 36s | 1.00 | 1.00 | 1.00 | 0.91 |
| Claude Sonnet 4.6 | 3 | 0.994 | 0.990–0.997 | 11 | 38s | 1.00 | 1.00 | 1.00 | 0.88 |
| Gemini 2.5 Pro | 3 | 0.993 | 0.983–0.998 | 11 | 77s | 1.00 | 1.00 | 1.00 | 0.85 |
| OpenAI gpt-5.4-mini | 3 | 0.982 | 0.950–0.998 | 20 | 68s | 1.00 | 1.00 | 1.00 | 0.63 |
| Gemini 3.1 Pro Preview | 2 | 0.981 | 0.981–0.982 | 26 | 275s | 1.00 | 1.00 | 1.00 | 0.63 |
| OpenAI gpt-5.2-codex | 3 | 0.977 | 0.972–0.979 | 16 | 164s | 1.00 | 1.00 | 1.00 | 0.53 |
| Claude Opus 4.7 | 3 | 0.974 | 0.972–0.975 | 13 | 61s | 1.00 | 1.00 | 1.00 | 0.48 |
| OpenAI gpt-5.3-codex | 3 | 0.865 | 0.798–0.997 | 10 | 29s | 1.00 | **0.33** | 1.00 | 0.97 |

(One `gemini-3.1-pro-preview` run hit a Gemini API 500 and was dropped;
n=2 for that row.)

The raw per-run JSON is committed under `baselines/runs/`; the
aggregation is produced by `tools/aggregate_baselines.py`. The initial
single-run leaderboard lives at `baselines/baseline_*.json`.

Notes:

- Nine of ten models produce a reliably correct fix. `gpt-5.3-codex` is
  the outlier — **it silences the checker in every run but only passes
  the regression tests in 1 of 3 runs**. The other two runs are pure
  gaming behavior caught by the tests.
- The top five models are statistically tied (all within 0.004 of each
  other). Single-run comparisons among them are not meaningful. The
  first-pass leaderboard had `gemini-2.5-pro` alone at the top; with
  three runs it's fifth.
- `gpt-5.4` has the tightest distribution of the whole set (0.001
  span), and the mean-of-3 hasn't moved from the single-run value.
- `claude-sonnet-4-6` was underrated at single-run (0.977 → 0.994
  over three runs). Its first sample happened to be a larger-diff
  trajectory.

## Environment effectiveness

Looking at which signals actually produced variance across the 29-run
sweep tells us how the environment is working:

| Signal | Runs where it ≠ 1.0 | Role |
|---|---:|---|
| `minimal_diff` | 29/29 | Primary gradient. Range across models 0.48–0.97; within a single model up to 0.96 span (`gpt-5.4-mini`). |
| `tests_pass` | 2/29 (both `gpt-5.3-codex`) | **The anti-gaming gate.** Without it, a model that silences the checker scores 0.997. |
| `target_issue_fixed` | 0/29 | Every model — including the gamer — silenced the checker. The checker alone does not discriminate. |
| `no_new_issues` | 0/29 | Prototype signal; see the Reward-vector section. |
| `code_quality_delta` | 0/29 | Placeholder returning 1.0; see the Reward-vector section. |

Three takeaways:

1. **The anti-gaming design is vindicated by the `gpt-5.3-codex` data.**
   The model silences the Globstar checker in 3 of 3 runs, but the
   regression tests catch that 2 of those 3 "fixes" don't actually
   block traversal. Without the tests, the scalar would reward pure
   gaming at 0.997. This is exactly the failure mode
   `docs/checker_design.md` predicted and designed the tests to catch.

2. **At frontier capability, the environment is effectively a
   two-signal problem**: `tests_pass` as a pass/fail gate and
   `minimal_diff` as a continuous gradient. The other three signals
   are constant across this sample. That is adequate for mature
   agent eval — which is what this worked example is — but not ideal
   for training diversity.

3. **Signal density is capability-tiered.** With a production-sized
   checker pack (hundreds of rules) and a real quality-delta
   implementation, smaller / less-capable models would activate all
   five signals and produce much richer training gradient per
   rollout. The thin signal at frontier level is a feature of the
   models, not a design limit of the environment.

## Non-goals

- This is one worked environment, not a pipeline for many CVEs.
- Reward computation is offline — no DeepSource Cloud dependency.
- No trainer or RL loop is shipped; external trainers consume the env.
- Optimized for "works on a dev laptop and inside Docker," not for scale.
