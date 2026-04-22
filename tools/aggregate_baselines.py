#!/usr/bin/env python3
"""
Aggregate per-run baseline files into a summary table.

Reads baselines/runs/baseline_<model>_run<i>.json files and emits a
markdown table ordered by mean reward. Each row reports mean ± range
for the scalar plus per-signal means.

Scalars are recomputed from the signals using the current weights in
env_gh-xjvp-7243-rg9h/spec.json (via reward.py), not the `reward` field
that was stamped into the JSON at rollout time. That way reweighting
a run doesn't require re-running it.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "baselines" / "runs"
ENV_DIR = ROOT / "env_gh-xjvp-7243-rg9h"
sys.path.insert(0, str(ENV_DIR))
import reward as reward_mod  # noqa: E402 — after sys.path tweak


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    args = parser.parse_args()

    runs_dir = Path(args.runs_dir)
    grouped: dict[str, list[dict]] = defaultdict(list)
    for f in sorted(runs_dir.glob("baseline_*_run*.json")):
        try:
            data = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        grouped[data["model"]].append(data)

    if not grouped:
        print(f"no runs found under {runs_dir}")
        return 1

    rows = []
    for model, rs in grouped.items():
        # Recompute scalars from signals so they always reflect the
        # weights currently in spec.json, not whatever was cached in
        # the per-run JSON at rollout time.
        scalars = [reward_mod.scalar_reward(r["reward_vec"]) for r in rs]
        turns   = [r["turns_used"] for r in rs]
        elapsed = [r["elapsed_sec"] for r in rs]
        vec_keys = ["target_issue_fixed", "no_new_issues", "tests_pass",
                    "code_quality_delta", "minimal_diff"]
        vec_means = {k: statistics.mean(r["reward_vec"][k] for r in rs) for k in vec_keys}

        rows.append({
            "model":       model,
            "n":           len(rs),
            "reward_mean": statistics.mean(scalars),
            "reward_min":  min(scalars),
            "reward_max":  max(scalars),
            "reward_std":  statistics.pstdev(scalars) if len(scalars) > 1 else 0.0,
            "turns_mean":  statistics.mean(turns),
            "time_mean":   statistics.mean(elapsed),
            "vec_means":   vec_means,
        })

    rows.sort(key=lambda r: r["reward_mean"], reverse=True)

    # Per-signal means exposed alongside the scalar — the individual
    # signals are the point, the scalar is the aggregate. Order of the
    # signal columns mirrors the reward-vector section in the root
    # README.
    print("| Model | N | Scalar | Range | `target` | `tests` | `no_new` | `quality` | `diff` | Turns | Time |")
    print("|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        rng = f"{r['reward_min']:.3f}–{r['reward_max']:.3f}"
        vm = r["vec_means"]
        print("| {model} | {n} | **{rm:.3f}** | {rng} | {tgt:.2f} | {ts:.2f} | {nn:.2f} | {q:.2f} | {d:.2f} | {t:.0f} | {e:.0f}s |".format(
            model=r["model"], n=r["n"], rm=r["reward_mean"], rng=rng,
            tgt=vm["target_issue_fixed"], ts=vm["tests_pass"],
            nn=vm["no_new_issues"],       q=vm["code_quality_delta"],
            d=vm["minimal_diff"],
            t=r["turns_mean"], e=r["time_mean"],
        ))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
