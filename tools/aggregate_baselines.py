#!/usr/bin/env python3
"""
Aggregate per-run baseline files into a summary table.

Reads baselines/runs/baseline_<model>_run<i>.json files and emits a
markdown table ordered by mean reward. Each row reports mean ± range
for the scalar plus per-signal means.
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "baselines" / "runs"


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
        scalars = [r["reward"] for r in rs]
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

    print("| Model | Runs | Reward (mean) | Range | Turns | Time | target | tests | no_new | diff |")
    print("|---|---:|---:|---|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        rng = f"{r['reward_min']:.3f}–{r['reward_max']:.3f}"
        vm = r["vec_means"]
        print("| {model} | {n} | **{rm:.3f}** | {rng} | {t:.0f} | {e:.0f}s | {tgt:.2f} | {ts:.2f} | {nn:.2f} | {d:.2f} |".format(
            model=r["model"], n=r["n"], rm=r["reward_mean"], rng=rng,
            t=r["turns_mean"], e=r["time_mean"],
            tgt=vm["target_issue_fixed"], ts=vm["tests_pass"],
            nn=vm["no_new_issues"], d=vm["minimal_diff"],
        ))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
