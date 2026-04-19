# Frontier-model baselines

One JSON file per model rollout against the GHSA-xjvp-7243-rg9h
environment. Each file was produced by a single run of
`tools/run_agent.py --agent={claude,openai,gemini} --model=<id>
--output=baselines/baseline_<id>.json`.

## File schema

```json
{
  "agent":       "claude" | "openai" | "gemini",
  "model":       "<provider model ID>",
  "turns_used":  <number of tool-call turns before submit/stop>,
  "elapsed_sec": <wall-clock seconds>,
  "trajectory":  [{"turn": int, "tool": str, "input": {...}}, ...],
  "reward_vec":  {
    "target_issue_fixed":  0.0 | 1.0,
    "no_new_issues":       0.0 | 1.0,
    "tests_pass":          0.0 - 1.0,
    "code_quality_delta":  0.0 | 1.0,
    "minimal_diff":        0.0 - 1.0
  },
  "reward":      <weighted scalar in [0, 1]>,
  "completed":   true | false
}
```

See the root `README.md` for the full leaderboard and the weighting
formula.

## Reproducibility

Rollouts are single-run and not deterministic across invocations;
these snapshots capture one sample per model. Re-running the same
model against the same environment state will produce similar but not
identical trajectories and rewards.
