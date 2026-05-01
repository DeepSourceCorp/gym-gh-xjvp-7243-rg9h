#!/usr/bin/env python3
"""
Collapse a Harbor jobs directory into a (agent, model) leaderboard.

Reads every `<jobs-dir>/<run>/<trial>/result.json`, groups trials by
(agent.name, agent.model_name), and emits a leaderboard JSON whose
rows mirror the schema terminal-bench@2.0 publishes:

    {
      "rank": int,
      "agent": str,                # e.g. "codex"
      "model": str,                # e.g. "openai/gpt-5.4"
      "n_attempts": int,
      "scalar": {mean, min, max, stdev},
      "signals": {
          "target_issue_fixed": {mean, min, max},
          "no_new_issues":      {...},
          "tests_pass":         {...},
          "code_quality_delta": {...},
          "minimal_diff":       {...},
      },
      "elapsed_sec":  {mean},
      "exceptions":   int,         # trials that errored out
    }

Run:
    python3 tools/aggregate.py --jobs-dir baselines --output baselines/leaderboard.json
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_JOBS_DIR = ROOT / "baselines"
DEFAULT_OUTPUT   = ROOT / "baselines" / "leaderboard.json"

SIGNAL_KEYS = (
    "target_issue_fixed",
    "no_new_issues",
    "tests_pass",
    "code_quality_delta",
    "minimal_diff",
)


def _iter_trials(jobs_dir: Path):
    """Yield every trial result.json under <jobs_dir>/<run>/<trial>/."""
    for run_dir in sorted(p for p in jobs_dir.iterdir() if p.is_dir()):
        for trial_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
            res = trial_dir / "result.json"
            if res.exists():
                yield trial_dir, res


def _trial_record(result_path: Path) -> dict | None:
    try:
        data = json.loads(result_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    agent_cfg  = data.get("config", {}).get("agent") or {}
    agent_name = agent_cfg.get("name") or "unknown"
    model_name = agent_cfg.get("model_name")
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    exception = data.get("exception_info") is not None
    return {
        "agent":      agent_name,
        "model":      model_name,
        "rewards":    rewards,
        "exception":  exception,
        "started_at": data.get("started_at"),
        "finished_at": data.get("finished_at"),
        "task_name":  data.get("task_name"),
    }


def _elapsed_sec(rec: dict) -> float | None:
    try:
        s = _dt.datetime.fromisoformat(rec["started_at"].replace("Z", "+00:00"))
        f = _dt.datetime.fromisoformat(rec["finished_at"].replace("Z", "+00:00"))
        return (f - s).total_seconds()
    except (TypeError, ValueError, AttributeError):
        return None


def _signal_stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "min": 0.0, "max": 0.0}
    return {
        "mean": round(statistics.mean(values), 4),
        "min":  round(min(values),  4),
        "max":  round(max(values),  4),
    }


def _scalar_stats(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "min": None, "max": None, "stdev": None}
    return {
        "mean":  round(statistics.mean(values), 4),
        "min":   round(min(values),  4),
        "max":   round(max(values),  4),
        "stdev": round(statistics.pstdev(values) if len(values) > 1 else 0.0, 4),
    }


def _aggregate(records: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str | None], list[dict]] = defaultdict(list)
    for r in records:
        grouped[(r["agent"], r["model"])].append(r)

    rows = []
    for (agent, model), rs in grouped.items():
        ok = [r for r in rs if not r["exception"] and r["rewards"]]
        scalars = [float(r["rewards"].get("reward", 0.0)) for r in ok]
        signals = {
            k: [float(r["rewards"].get(k, 0.0)) for r in ok]
            for k in SIGNAL_KEYS
        }
        elapsed = [e for e in (_elapsed_sec(r) for r in ok) if e is not None]
        rows.append({
            "agent":      agent,
            "model":      model,
            "n_attempts": len(rs),
            "n_ok":       len(ok),
            "exceptions": sum(1 for r in rs if r["exception"]),
            "scalar":     _scalar_stats(scalars),
            "signals":    {k: _signal_stats(signals[k]) for k in SIGNAL_KEYS},
            "elapsed_sec": {
                "mean": round(statistics.mean(elapsed), 2) if elapsed else None,
            },
        })

    # Cells with no successful trials sort to the bottom regardless of score.
    rows.sort(key=lambda r: (r["scalar"]["mean"] is None, -(r["scalar"]["mean"] or 0)))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    # Reorder so rank lands first.
    return [{"rank": r.pop("rank"), **r} for r in rows]


def _provider(model: str | None) -> str | None:
    if not model or "/" not in model:
        return None
    return model.split("/", 1)[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs-dir", default=str(DEFAULT_JOBS_DIR),
                        help="harbor jobs directory (default: baselines/)")
    parser.add_argument("--output",   default=str(DEFAULT_OUTPUT),
                        help="leaderboard JSON output path "
                             "(default: baselines/leaderboard.json)")
    args = parser.parse_args()

    jobs_dir = Path(args.jobs_dir)
    if not jobs_dir.is_dir():
        print(f"jobs-dir not found: {jobs_dir}", file=sys.stderr)
        return 1

    records = []
    for _trial_dir, res in _iter_trials(jobs_dir):
        rec = _trial_record(res)
        if rec is not None:
            records.append(rec)

    if not records:
        print(f"no trial results found under {jobs_dir}", file=sys.stderr)
        return 1

    leaderboard = _aggregate(records)
    for row in leaderboard:
        row["provider"] = _provider(row["model"])

    doc = {
        "meta": {
            "generated_at": _dt.datetime.now(_dt.timezone.utc)
                              .replace(microsecond=0).isoformat()
                              .replace("+00:00", "Z"),
            "task":         "deepsource/gh-xjvp-7243-rg9h",
            "jobs_dir":     str(jobs_dir.resolve()),
            "n_trials":     sum(r["n_attempts"] for r in leaderboard),
            "n_cells":      len(leaderboard),
            "signals":      list(SIGNAL_KEYS),
        },
        "leaderboard": leaderboard,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {len(leaderboard)} cells "
          f"({doc['meta']['n_trials']} trials) to {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
