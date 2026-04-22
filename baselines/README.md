# Frontier-model baselines

Per-run rollout records against the GHSA-xjvp-7243-rg9h environment.
Each rollout was produced by `tools/run_agent.py` (OpenRouter backend,
one unified chat-completions code path across all providers). Sweeps
are orchestrated by `tools/baselines_sweep.sh` using the model list
at `tools/baseline_models.txt`.

Results land in `runs/baseline_<safe-model-id>[+<reasoning>]_run<N>.json`.
`tools/aggregate_baselines.py` collapses them into a leaderboard
sorted by mean reward. The same script emits:

- `tools/aggregate_baselines.py` → markdown table (for the README)
- `tools/aggregate_baselines.py --format json --output leaderboard.json`
  → structured JSON intended for external consumers (marketing site,
  dashboards). Shape: `{meta: {env, sweep, reward, reference_scenarios},
  leaderboard: [{rank, model, provider, reasoning, n, scalar,
  signals, turns, elapsed_sec}, …]}`. Scalars are recomputed from
  saved signals using the weights currently in
  `env_gh-xjvp-7243-rg9h/spec.json`, so changing weights and rerunning
  the aggregator gives a fresh table without rerunning any rollouts.

The generated `leaderboard.json` is checked in alongside the per-run
artifacts; regenerate after re-running the sweep or changing weights.

## File schema

```json
{
  "model":       "<openrouter model ID, e.g. anthropic/claude-haiku-4.5>",
  "reasoning":   "high" | "medium" | ... | null,
  "turns_used":  <number of tool-call turns>,
  "elapsed_sec": <wall-clock seconds>,
  "trajectory":  [{"turn": int, "tool": str, "input": {...}}, ...],
  "reward_vec":  {
    "target_issue_fixed":  0.0 | 1.0,
    "no_new_issues":       0.0 | 1.0,
    "tests_pass":          0.0 - 1.0,
    "code_quality_delta":  0.0 - 1.0,
    "minimal_diff":        0.0 - 1.0
  },
  "reward":      <weighted scalar in [0, 1]>,
  "completed":   true | false
}
```

See the root `README.md` for the weighting formula and the published
leaderboard.

## Reproducibility

Rollouts are not deterministic across invocations. The sweep runs
each model N=3 times; per-model variance is reported in the
aggregator output. `no_new_issues` and `code_quality_delta` are
computed by running the local `bin/marvin-standalone` Go analyzer
against the pre-state and the post-state.
