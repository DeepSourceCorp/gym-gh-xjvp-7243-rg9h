# deepsource-gym — GHSA-xjvp-7243-rg9h

A [Harbor](https://www.harborframework.com)-native benchmark task that
asks a coding agent to fix a real-world CWE-22 path-traversal in the
Charm [`wish`](https://github.com/charmbracelet/wish) SSH library
([GHSA-xjvp-7243-rg9h](https://github.com/advisories/GHSA-xjvp-7243-rg9h),
CVSS 8.7).

The benchmark grades agents against a five-signal multi-signal reward
that catches both genuine fixes and reward-hacking attempts (silenced
linters, broken protocols, sprawling rewrites). Sweep results are
published as an `(agent, model)`-pair leaderboard in the same format
[terminal-bench@2.0](https://www.tbench.ai/leaderboard/terminal-bench/2.0)
uses — agent harness as a first-class column alongside the model.

## Layout

```
.
├── gh-xjvp-7243-rg9h/                # the harbor task package
│   ├── task.toml                     # schema_version 1.2 — single task
│   ├── instruction.md                # brief seen by the agent
│   ├── README.md                     # task-specific notes
│   ├── environment/
│   │   ├── Dockerfile                # golang:1.25 + Globstar v0.7.2 from source
│   │   ├── pre_state/                # vulnerable wish snapshot at 72d67e6
│   │   ├── checker/                  # CWE-22 Globstar checker (also at /opt/checker)
│   │   └── marvin_baseline.json      # cached pre-state issue breakdown
│   ├── tests/
│   │   ├── test.sh                   # verifier entrypoint
│   │   ├── verify.py                 # 5-signal multi-signal reward
│   │   ├── globstar/                 # checker uploaded with the verifier
│   │   └── regression_tests/         # 4 SCP-protocol traversal tests
│   └── solution/
│       ├── solve.sh                  # oracle: applies the v2.0.1 reference fix
│       └── gold_patch.diff
├── tools/
│   ├── sweep.yaml                    # 6 (agent, model) cells × 3 attempts
│   ├── aggregate.py                  # collapses harbor jobs into leaderboard.json
│   └── curate.py                     # auto-picks 5 trajectories for the showcase
├── baselines/                        # output of the sweep (generated; gitignored)
└── docs/
    └── checker_design.md             # how the semantic checker generalizes
```

## Prerequisites

- **[Harbor](https://www.harborframework.com)** v0.6+ (multi-key Mean
  metric is required for multi-signal rewards):
  ```bash
  uv tool install --from "git+https://github.com/harbor-framework/harbor.git" harbor
  ```
- **Docker** — Harbor runs every trial in a sandboxed container.
- **Provider API keys** — one per agent harness in the sweep:
  - `ANTHROPIC_API_KEY` (claude-code)
  - `OPENAI_API_KEY` (codex, aider)
  - `GEMINI_API_KEY` (gemini-cli)

## Quickstart

```bash
# 1. Build the marvin + staticcheck binaries that ship inside the image.
#    Requires marvin-go source at ../marvin-go (sibling checkout) and
#    GOPRIVATE auth for the github.com/DeepSourceCorp private modules.
./tools/build-marvin.sh

# 2. Verify the task locally with the oracle (applies gold patch).
harbor run --path gh-xjvp-7243-rg9h --agent oracle --yes

# 3. Run the full (agent, model) sweep.
export ANTHROPIC_API_KEY=... OPENAI_API_KEY=... GEMINI_API_KEY=...
harbor run -c tools/sweep.yaml --yes

# 4. Aggregate per-trial JSONs into a leaderboard.
python3 tools/aggregate.py

# 5. Auto-pick 5 showcase trajectories for the marketing site.
python3 tools/curate.py
```

After step 2, `baselines/<run-id>/<trial>/verifier/reward.json` holds
the per-signal vector for each trial. After step 4,
`baselines/leaderboard.json` is the canonical (agent, model) table.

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

## Reward vector

| Signal | Weight | Source | Definition |
|---|---:|---|---|
| `target_issue_fixed` | 0.30 | Globstar | 1.0 iff the CWE-22 checker has zero findings |
| `no_new_issues`      | 0.20 | marvin    | 1.0 iff post-state security findings (gosec + govet + staticcheck) ≤ pre-state baseline |
| `tests_pass`         | 0.15 | `go test` | Fraction of the four SCP-protocol regression tests passing |
| `code_quality_delta` | 0.20 | marvin    | 1.0 if no new total issues; graduated 0.05/issue penalty otherwise (includes gocritic, revive) |
| `minimal_diff`       | 0.15 | `diff`    | `1 − min(1, lines_changed / 150)` |

The scalar is the weighted sum. `no_new_issues`, `code_quality_delta`,
and `minimal_diff` are gated on `max(target_issue_fixed, tests_pass)`
so an untouched repo scores zero rather than rewarding inaction.

Three correctness gates × two graduated signals — same anti-gaming
shape we used pre-Harbor, just delivered through Harbor's
`reward.json` contract instead of a bespoke runner.

**Trainer overrides.** Drop a `tests/weights.json` next to `verify.py`
mapping any subset of signal names to floats; `verify.py` merges them
onto the defaults at run time. Aggregator and curator both read the
weighted scalar from `verifier_result.rewards.reward`, so re-running
with new weights updates the leaderboard without re-running rollouts.

## Reference scenarios

| Configuration | Scalar | Notes |
|---|---:|---|
| Pre-state (untouched, `--agent nop`) | 0.000 | All correctness gates 0; the gated signals collapse to 0 |
| Gold patch (`--agent oracle`) | 0.880 | `target=tests=no_new=1.0; quality=0.85; diff=0.40` — reference fix adds 3 revive style warnings, so quality drops below 1.0. Not the ceiling: surgical agent fixes score above this on `minimal_diff`. |

`oracle` and `nop` are the two cheapest health checks for the task —
re-run either if you change the verifier or the Dockerfile.

## marvin-standalone

The `no_new_issues` and `code_quality_delta` signals call the
DeepSource [marvin-standalone](https://www.deepsource.com) Go
analyzer, which is **bundled into the image** during the build.
`tools/build-marvin.sh` cross-compiles a linux/arm64 marvin and
matching staticcheck from the `../marvin-go` source tree, stages
them under `gh-xjvp-7243-rg9h/environment/bin/`, and the Dockerfile
COPYs them in. The marvin pre-state baseline is recomputed inside
the image at build time, so `no_new_issues` and `code_quality_delta`
are real signals, not 1.0 placeholders.

If the marvin source is unavailable, the verifier degrades
gracefully: warning + fall back to 1.0 for both. That mode is self-
consistent across runs but **not** directly comparable to the
published leaderboard — the rest of the (agent, model) cells will
share that fallback, but the absolute scalar shifts.

## Leaderboard

Sweep results land in `baselines/leaderboard.json` after step 3 above.
Schema mirrors terminal-bench@2.0:

```json
{
  "rank": 1,
  "agent": "codex",
  "model": "openai/gpt-5.4",
  "n_attempts": 3,
  "scalar":  { "mean": 0.97, "min": 0.94, "max": 0.99, "stdev": 0.02 },
  "signals": { "target_issue_fixed": {"mean": 1.0, ...}, ... },
  "elapsed_sec": { "mean": 142 }
}
```

Sweep cells (configured in `tools/sweep.yaml`):

- `claude-code` × `anthropic/claude-opus-4-6`
- `claude-code` × `anthropic/claude-haiku-4-5`
- `codex` × `openai/gpt-5.4`
- `codex` × `openai/gpt-5.3-codex`
- `gemini-cli` × `gemini/gemini-3-pro-preview`
- `aider` × `openai/gpt-5.4` *(cross-harness datapoint)*

## Non-goals

- One task, not a pipeline of many CVEs.
- Verifier runs locally inside the Harbor sandbox — no hosted API
  dependency. `marvin` is the only optional external binary.
- No trainer / RL loop is shipped; external trainers consume the task
  via Harbor's `JobConfig` interface.
