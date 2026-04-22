# deepsource-gym — GHSA-xjvp-7243-rg9h worked example

A reinforcement-learning environment that teaches a coding agent to fix
a real-world security vulnerability: a CWE-22 path-traversal bug in the
Charm [`wish`](https://github.com/charmbracelet/wish) SSH library
([GHSA-xjvp-7243-rg9h](https://github.com/advisories/GHSA-xjvp-7243-rg9h)).

One worked example of the DeepSource-Gym construction pattern —
**CVE → checker → environment → reward → validation** — end to end. A
second project will generalize this to a pipeline over many CVEs.

## Layout

```
.
├── env_gh-xjvp-7243-rg9h/              # the environment pack
│   ├── spec.json                       # metadata (SHAs, CVSS, weights, …)
│   ├── Dockerfile                      # reproducible build
│   ├── pre_state/                      # vulnerable wish snapshot at 72d67e6
│   ├── gold_patch.diff                 # reference fix (held out at rollout time)
│   ├── reward.py                       # five-signal reward orchestrator
│   ├── harness.py                      # verifiers-compatible interface
│   ├── globstar/
│   │   ├── go_path_traversal.yml       # target CWE-22 checker
│   │   └── tests/{positive,negative}/  # checker unit tests
│   └── tests/                          # four SCP-protocol regression tests
├── bin/                                # NOT committed: drop marvin-standalone here
├── baselines/
│   ├── README.md
│   └── runs/                           # one JSON per model × run
├── tools/
│   ├── build.sh                        # builds the Docker image
│   ├── acceptance_test.sh              # three-part acceptance test
│   ├── bench.sh                        # wraps marvin-standalone → JSON summary
│   ├── run_agent.py                    # one-shot: run a model through the env
│   ├── baselines_sweep.sh              # parallel N-runs-per-model driver
│   ├── aggregate_baselines.py          # collapse per-run JSONs into a table
│   └── baseline_models.txt             # model list for the sweep
└── docs/
    └── checker_design.md               # how the semantic checker generalizes
```

## Prerequisites

- **Go 1.25+** — required to compile the vulnerable repo and run the
  regression tests.
- **Globstar v0.7.2+** — runs the target CWE-22 checker. Current
  upstream goreleaser has a broken Linux build, so install from source:
  ```bash
  git clone --depth=1 --branch=v0.7.2 https://github.com/DeepSourceCorp/globstar /tmp/globstar-src
  cd /tmp/globstar-src && make generate-registry && go build -o /tmp/bin/globstar ./cmd/globstar
  export GLOBSTAR_BIN=/tmp/bin/globstar
  ```
- **`bin/marvin-standalone`** — the DeepSource Go analyzer used for
  `no_new_issues` and `code_quality_delta`. Place the binary at
  `./bin/marvin-standalone` or set `MARVIN_BIN` to its path. **If
  missing, the reward function prints a one-time warning and defaults
  both signals to 1.0 for the run** — scalars are still produced but
  should not be compared directly to the published leaderboard.
- **Python 3.11+** with the `openai` package.
- **`OPENROUTER_API_KEY`** — used by `tools/run_agent.py`. The agent
  harness uses OpenRouter for all providers (Anthropic, OpenAI, Google,
  DeepSeek, MiniMax, Moonshot, Z.ai) through one SDK.

## Quickstart

```bash
# 1. Acceptance test (host-native)
./tools/acceptance_test.sh

# 2. Single rollout — any OpenRouter model ID
./tools/run_agent.py --model anthropic/claude-haiku-4.5 --reasoning high \
                     --output baselines/haiku.json

# 3. Full N=3 sweep across all 12 shortlisted models
./tools/baselines_sweep.sh 3

# 4. Aggregate per-run JSONs into a leaderboard
python3 tools/aggregate_baselines.py
```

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

| Signal | Weight | Source | Definition |
|---|---:|---|---|
| `target_issue_fixed` | 0.40 | Globstar | 1.0 iff the CWE-22 checker has zero findings |
| `no_new_issues`      | 0.25 | marvin    | 1.0 iff post-state *security* issues (gosec + govet + staticcheck) don't exceed the pre-state baseline |
| `tests_pass`         | 0.20 | `go test` | Fraction of the four SCP-protocol regression tests passing |
| `code_quality_delta` | 0.10 | marvin    | 1.0 if no new total issues; graduated 0.05/issue penalty otherwise (includes style linters: gocritic, revive) |
| `minimal_diff`       | 0.05 | `diff`    | `1 − min(1, lines_changed / 150)` |

The scalar is the weighted sum. `no_new_issues`, `code_quality_delta`,
and `minimal_diff` are gated on `max(target_issue_fixed, tests_pass)`
so an untouched repo scores zero rather than rewarding inaction.

**The `no_new_issues` / `code_quality_delta` split:** `no_new_issues`
is a *security* gate (any new gosec / govet / staticcheck finding zeros
it out). `code_quality_delta` is a graduated *style + security* delta
so small refactors that add one or two linter warnings aren't punished
as hard as code that actively weakens the attack surface.

## Reference scenarios

| Configuration | Scalar | Notes |
|---|---:|---|
| Pre-state (untouched) | 0.000 | `target=0, tests=0`, all gated signals collapse to 0 |
| Gold patch (reference fix) | 0.955 | `target=tests=no_new=1.0; quality=0.85; diff=0.40` — the reference fix adds 3 revive (style) warnings; it is a fix, not a ceiling |
| Broken fix (silences checker, keeps bug) | 0.473 | `target=1; tests=0; no_new=0; quality=0.25; diff=0.96` — removing `filepath.Clean` silences the checker but surfaces new gosec taint warnings downstream |

The acceptance test (`tools/acceptance_test.sh`) locks these three
scenarios into a three-part deterministic gate.

## Baseline

12-model shortlist, N=3 runs per model, via
`tools/baselines_sweep.sh 3`. Sorted by mean scalar. Per-signal means
in the right half of the table — that's the point:

| Model | N | Scalar | Range | `target` | `tests` | `no_new` | `quality` | `diff` | Turns | Time |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| anthropic/claude-haiku-4.5 (high) | 3 | **0.997** | 0.997–0.998 | 1.00 | 1.00 | 1.00 | 1.00 | 0.95 | 15 | 44 s |
| z-ai/glm-5 (high) | 3 | **0.996** | 0.995–0.997 | 1.00 | 1.00 | 1.00 | 1.00 | 0.92 | 31 | 177 s |
| openai/gpt-5.2-codex | 3 | **0.994** | 0.991–0.997 | 1.00 | 1.00 | 1.00 | 1.00 | 0.89 | 15 | 132 s |
| openai/gpt-5-mini | 3 | **0.987** | 0.975–0.994 | 1.00 | 1.00 | 1.00 | 0.97 | 0.81 | 11 | 102 s |
| minimax/minimax-m2.5 (high) | 3 | **0.985** | 0.960–0.997 | 1.00 | 1.00 | 1.00 | 0.98 | 0.72 | 15 | 111 s |
| moonshotai/kimi-k2.5 (high) | 3 | **0.984** | 0.976–0.997 | 1.00 | 1.00 | 1.00 | 0.97 | 0.74 | 27 | 264 s |
| google/gemini-3.1-pro-preview | 3 | **0.981** | 0.973–0.994 | 1.00 | 1.00 | 1.00 | 0.97 | 0.69 | 28 | 224 s |
| anthropic/claude-opus-4.6 | 3 | **0.978** | 0.972–0.991 | 1.00 | 1.00 | 1.00 | 0.97 | 0.63 | 16 | 55 s |
| deepseek/deepseek-v3.2 (high) | 3 | **0.974** | 0.970–0.976 | 1.00 | 1.00 | 1.00 | 0.95 | 0.58 | 25 | 668 s |
| anthropic/claude-opus-4.5 (high) | 3 | **0.969** | 0.967–0.972 | 1.00 | 1.00 | 1.00 | 0.92 | 0.54 | 14 | 48 s |
| openai/gpt-5.2 (high) | 3 | **0.965** | 0.963–0.966 | 1.00 | 1.00 | 1.00 | 0.95 | 0.39 | 31 | 455 s |
| google/gemini-3-flash-preview (high) | 3 | **0.663** | 0.000–0.997 | 0.67 | 0.67 | 0.67 | 0.65 | 0.81 | 22 | 238 s |

Raw per-run JSON lives under `baselines/runs/`;
`tools/aggregate_baselines.py` reproduces this table.

### Why the per-signal columns matter

If you only look at the scalar column, **eleven of the twelve models
look interchangeable** — every mean sits between 0.965 and 0.997, a
0.032 spread. The per-signal breakdown is where the thesis lives:

- **`target` / `tests` / `no_new` are correctness gates.** Eleven
  models hit 1.00 across all three every run — they reliably produce
  a functionally correct fix with no new security regressions.
  Gemini 3 Flash (high) hits 0.67 because one of three runs never
  produced a working fix.
- **`quality` isolates style drift.** Three models — `haiku-4.5`,
  `glm-5`, `gpt-5.2-codex` — added zero linter issues on every run
  (quality = 1.00). The rest drifted by 1–2 revive / gocritic
  findings per run (quality 0.92–0.98). The reference gold patch
  scores 0.85 here, so most agents are *cleaner* than the reference.
- **`diff` is the parsimony gradient.** Range across the 11 working
  models: `haiku-4.5` at 0.95 (≈ 8 lines changed) down to `gpt-5.2`
  at 0.39 (≈ 90 lines changed). This alone accounts for most of the
  0.032 spread in scalar.

The scalar ordering agrees with every individual signal for the top
three, but starts to disagree further down. `gpt-5-mini` outscores
`kimi-k2.5` on scalar but actually has a slightly *worse* `quality`
(0.97 vs 0.97 — tie) and *better* `diff` (0.81 vs 0.74). The scalar
just happens to favor smaller diffs more than style cleanliness at
these weights. A trainer that cares more about safety would reweight
`no_new` up, and the ordering would change.

### Observations

- **`haiku-4.5` takes the top slot** with the tightest distribution
  (0.001 scalar range). Smallest + fastest + surgical.
- **`glm-5` is a hair behind at 0.996** — highest-scoring open-weight
  model, competitive with closed frontier models.
- **Size doesn't win.** `haiku-4.5` > `opus-4.5`; `gpt-5-mini` >
  `gpt-5.2`; `gpt-5.2-codex` > `gpt-5.2`. On every per-signal column
  the smaller model matches or beats the bigger one.
- **Gemini 3 Flash with reasoning on is unreliable.** One of three
  runs hit the 40-turn cap calling `run_globstar` 26 times without
  ever submitting — the correctness gates (target / tests / no_new)
  drop to 0.67 to reflect it. The scalar of 0.663 is real signal,
  not infra.
- **DeepSeek V3.2 is the slowest** (11 min/rollout average) but
  reliably correct on every gate; `quality=0.95` means it adds one
  extra linter issue on average.

## Environment effectiveness

Per-signal fire rates across the 36-run sweep:

| Signal | Runs ≠ 1.0 | Runs == 0 | Role |
|---|---:|---:|---|
| `minimal_diff`       | 36/36 | 0  | **Primary gradient** — every fix gets scored for parsimony. Range 0.39–0.95. |
| `code_quality_delta` | 19/36 | 1  | **Secondary gradient** — marvin catches style / linter drift. ~half of runs add 1–3 revive or gocritic findings; the failed gemini-3-flash run also zeros it. |
| `target_issue_fixed` | 1/36  | 1  | **Correctness gate.** 35 of 36 runs silenced the CWE-22 checker. |
| `tests_pass`         | 1/36  | 1  | **Anti-gaming gate.** Catches fixes that silence the checker without blocking the traversal in the live SCP protocol. |
| `no_new_issues`      | 1/36  | 1  | **Security-regression gate.** Fires on any net-new gosec / govet / staticcheck finding anywhere in the repo. |

The three correctness/safety gates fire together on the one failing
gemini-3-flash run — that agent got stuck calling `run_globstar` 26
times trying to silence the checker and timed out at the 40-turn cap.
Outside that run, every model produced a functionally correct fix.

**What this says about the environment:**

1. **The anti-gaming design holds.** Across two sweeps now: the earlier
   single-run sweep caught `gpt-5.3-codex` silencing the checker while
   keeping the bug (trapped by `tests_pass`); this sweep caught a
   `gemini-3-flash-preview` run that got stuck *attempting* to game
   the checker and never converged. Both failure modes collapse the
   scalar.

2. **At frontier capability, the two gradients matter: `diff` and
   `quality`.** `diff` always fires; `quality` fires in a majority
   of runs. Together they produce a 0.032 scalar spread across the
   eleven otherwise-correct models — and the per-signal decomposition
   shows that spread is *informative*, not noise. (See the thesis
   section above the leaderboard.)

3. **The correctness gates are load-bearing even when they rarely
   fire.** They fired once in 36 runs, on the gaming/stuck attempt.
   Without them the scalar for that run would have been ~0.9 instead
   of 0. That's the whole point of the anti-gaming design: the gates
   cost nothing when models behave, and prevent a whole class of
   reward hacking when they don't.

4. **For less-capable models, all five signals would activate more
   often.** The current sweep is frontier-only; a sweep that included
   small open-source models (< 30B) would see the correctness gates
   fire more frequently and produce a richer training gradient.

## Non-goals

- This is one worked environment, not a pipeline for many CVEs.
- Reward computation is offline — no hosted API dependency. `marvin`
  runs locally, `globstar` runs locally, tests run locally.
- No trainer or RL loop is shipped; external trainers consume the env.
- Optimized for "works on a dev laptop and inside Docker," not for scale.
