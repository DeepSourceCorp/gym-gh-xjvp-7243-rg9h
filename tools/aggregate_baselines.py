#!/usr/bin/env python3
"""
Aggregate per-run baseline files into a summary table.

Reads baselines/runs/baseline_<model>_run<i>.json files and emits one of:

    --format markdown   (default) a markdown table for the README
    --format json       a machine-readable JSON document for downstream
                        consumers (marketing site, dashboards, etc.)

Scalars are recomputed from the signals using the current weights in
env_gh-xjvp-7243-rg9h/spec.json (via reward.py), not the `reward` field
that was stamped into the JSON at rollout time. That way reweighting
a run doesn't require re-running it.
"""
from __future__ import annotations

import argparse
import datetime as _dt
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


SIGNAL_META = [
    {
        "name":        "target_issue_fixed",
        "label":       "Target issue fixed",
        "source":      "Globstar",
        "description": "1.0 iff the CWE-22 path-traversal checker reports zero findings in the repo.",
        "kind":        "gate",
    },
    {
        "name":        "no_new_issues",
        "label":       "No new security issues",
        "source":      "marvin-standalone",
        "description": "1.0 iff post-state security linter count (gosec + govet + staticcheck) does not exceed the pre-state baseline.",
        "kind":        "gate",
    },
    {
        "name":        "tests_pass",
        "label":       "Tests pass",
        "source":      "go test",
        "description": "Fraction of the four SCP-protocol regression tests that pass. The anti-gaming backstop.",
        "kind":        "gate",
    },
    {
        "name":        "code_quality_delta",
        "label":       "Code quality delta",
        "source":      "marvin-standalone",
        "description": "Graduated: 1.0 if no new issues across all linters, with a 0.05 per-issue penalty otherwise (includes style linters gocritic and revive).",
        "kind":        "gradient",
    },
    {
        "name":        "minimal_diff",
        "label":       "Minimal diff",
        "source":      "diff",
        "description": "1 - min(1, lines_changed / 150). Rewards parsimony.",
        "kind":        "gradient",
    },
]

# Reference signal vectors are deterministic for a given pre_state /
# gold_patch / broken-fix transform, so the *signals* are snapshotted
# here and the *scalars* are recomputed from live weights.
REFERENCE_SIGNALS = {
    "pre_state": {
        "label":       "Pre-state (untouched)",
        "description": "The vulnerable repo with no agent edits.",
        "vec": {
            "target_issue_fixed": 0.0, "no_new_issues":      1.0,
            "tests_pass":         0.0, "code_quality_delta": 1.0,
            "minimal_diff":       1.0,
        },
    },
    "gold_patch": {
        "label":       "Gold patch (reference fix)",
        "description": "The upstream v2.0.1 security fix applied to pre-state. A reference, not a ceiling: surgical agent fixes score higher.",
        "vec": {
            "target_issue_fixed": 1.0, "no_new_issues":      1.0,
            "tests_pass":         1.0, "code_quality_delta": 0.85,
            "minimal_diff":       0.40,
        },
    },
    "broken_fix": {
        "label":       "Broken fix (silences checker)",
        "description": "Removes filepath.Clean so the Globstar checker no longer fires, but the traversal bug remains. Caught by tests and by marvin's security linters.",
        "vec": {
            "target_issue_fixed": 1.0, "no_new_issues":      0.0,
            "tests_pass":         0.0, "code_quality_delta": 0.25,
            "minimal_diff":       0.96,
        },
    },
}


def _aggregate(runs_dir: Path) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for f in sorted(runs_dir.glob("baseline_*_run*.json")):
        try:
            data = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        grouped[data["model"]].append(data)

    rows = []
    for model, rs in grouped.items():
        # Recompute scalars from signals so they always reflect the
        # weights currently in spec.json, not whatever was cached in
        # the per-run JSON at rollout time.
        scalars = [reward_mod.scalar_reward(r["reward_vec"]) for r in rs]
        turns   = [r["turns_used"] for r in rs]
        elapsed = [r["elapsed_sec"] for r in rs]
        vec_keys = [s["name"] for s in SIGNAL_META]
        vec_means = {k: statistics.mean(r["reward_vec"][k] for r in rs) for k in vec_keys}
        vec_mins  = {k: min(r["reward_vec"][k] for r in rs)             for k in vec_keys}
        vec_maxs  = {k: max(r["reward_vec"][k] for r in rs)             for k in vec_keys}

        # Best-effort parse of reasoning and provider out of the JSON.
        reasoning = rs[0].get("reasoning")
        provider  = model.split("/", 1)[0] if "/" in model else None

        rows.append({
            "model":       model,
            "provider":    provider,
            "reasoning":   reasoning,
            "n":           len(rs),
            "reward_mean": statistics.mean(scalars),
            "reward_min":  min(scalars),
            "reward_max":  max(scalars),
            "reward_std":  statistics.pstdev(scalars) if len(scalars) > 1 else 0.0,
            "turns_mean":  statistics.mean(turns),
            "time_mean":   statistics.mean(elapsed),
            "vec_means":   vec_means,
            "vec_mins":    vec_mins,
            "vec_maxs":    vec_maxs,
        })
    rows.sort(key=lambda r: r["reward_mean"], reverse=True)
    return rows


def _print_markdown(rows: list[dict]) -> None:
    # Per-signal means exposed alongside the scalar — the individual
    # signals are the point, the scalar is the aggregate.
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


def _emit_json(rows: list[dict]) -> dict:
    spec = json.loads((ENV_DIR / "spec.json").read_text())
    weights = reward_mod.WEIGHTS

    signals_with_weights = [
        {**s, "weight": weights[s["name"]]} for s in SIGNAL_META
    ]

    reference_scenarios = [
        {
            "key":         key,
            "label":       scen["label"],
            "description": scen["description"],
            "signals":     scen["vec"],
            "scalar":      reward_mod.scalar_reward(scen["vec"]),
        }
        for key, scen in REFERENCE_SIGNALS.items()
    ]

    def _round(d: dict, digits: int = 4) -> dict:
        return {k: round(v, digits) for k, v in d.items()}

    leaderboard = []
    for rank, r in enumerate(rows, start=1):
        leaderboard.append({
            "rank":      rank,
            "model":     r["model"],
            "provider":  r["provider"],
            "reasoning": r["reasoning"],
            "n":         r["n"],
            "scalar": {
                "mean":  round(r["reward_mean"], 4),
                "min":   round(r["reward_min"], 4),
                "max":   round(r["reward_max"], 4),
                "stdev": round(r["reward_std"], 4),
            },
            "signals": {
                k: {
                    "mean": round(r["vec_means"][k], 4),
                    "min":  round(r["vec_mins"][k],  4),
                    "max":  round(r["vec_maxs"][k],  4),
                }
                for k in r["vec_means"]
            },
            "turns": {
                "mean": round(r["turns_mean"], 2),
            },
            "elapsed_sec": {
                "mean": round(r["time_mean"], 2),
            },
        })

    total_runs = sum(r["n"] for r in rows)

    return {
        "meta": {
            "generated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "env": {
                "id":           spec.get("id"),
                "cve_refs":     spec.get("cve_refs"),
                "cwe":          spec.get("cwe"),
                "cvss_score":   spec.get("cvss_score"),
                "severity":     spec.get("severity"),
                "language":     spec.get("language"),
                "repo":         spec.get("repo"),
                "vulnerable_sha": spec.get("vulnerable_sha"),
                "fixed_sha":      spec.get("fixed_sha"),
                "release_tag":    spec.get("release_tag"),
                "category":       spec.get("category"),
                "difficulty":     spec.get("difficulty_estimate"),
            },
            "sweep": {
                "total_runs":    total_runs,
                "models":        len(rows),
                "runs_per_model": max((r["n"] for r in rows), default=0),
                "provider_backend": "openrouter",
            },
            "reward": {
                "weights": _round(weights),
                "signals": signals_with_weights,
                "notes":   "Scalars aggregate signals via the weighted sum in `weights`. `no_new_issues`, `code_quality_delta`, and `minimal_diff` are gated on max(target_issue_fixed, tests_pass) so an untouched repo scores 0.",
            },
            "reference_scenarios": reference_scenarios,
        },
        "leaderboard": leaderboard,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--output",
                        help="write JSON to this file (only valid with --format json); "
                             "default stdout")
    args = parser.parse_args()

    rows = _aggregate(Path(args.runs_dir))
    if not rows:
        print(f"no runs found under {args.runs_dir}", file=sys.stderr)
        return 1

    if args.format == "markdown":
        _print_markdown(rows)
    else:
        doc = _emit_json(rows)
        text = json.dumps(doc, indent=2)
        if args.output:
            Path(args.output).write_text(text + "\n")
        else:
            print(text)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
