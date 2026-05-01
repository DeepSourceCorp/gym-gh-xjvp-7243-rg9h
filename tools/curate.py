#!/usr/bin/env python3
"""
Hand-pick a small set of (agent, model) trials from a harbor jobs
directory into a `trajectories.json` for the marketing site.

Why: the raw harbor jobs dir is comprehensive but messy —
6 (agent, model) cells × 3 attempts × {agent/, verifier/, result.json,
trial.log, ...} per trial. The marketing site wants a hand-picked
subset with annotated narratives and a flat data shape a chart
library can render directly.

The script auto-picks five categories of trial by default:
    - top         : highest scalar across all cells
    - surgical    : highest minimal_diff among trials with reward >= 0.7
    - verbose     : lowest  minimal_diff among trials with reward >= 0.7
    - stuck       : a zero-or-near-zero rollout (anti-gaming case)
    - cross_model : a "same harness, different model" comparison if
                    one is available — illustrates that the model still
                    matters within a fixed agent

Each pick gets a generated title + headline. The `narrative` field
starts empty — fill it in after running, then re-run with
`--keep-narratives` so existing annotations aren't overwritten.

Run:
    python3 tools/curate.py --jobs-dir baselines --output baselines/trajectories.json
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_JOBS_DIR = ROOT / "baselines"
DEFAULT_OUTPUT   = ROOT / "baselines" / "trajectories.json"

SIGNAL_KEYS = (
    "target_issue_fixed",
    "no_new_issues",
    "tests_pass",
    "code_quality_delta",
    "minimal_diff",
)


def _iter_trials(jobs_dir: Path) -> Iterable[Path]:
    for run_dir in sorted(p for p in jobs_dir.iterdir() if p.is_dir()):
        for trial_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
            if (trial_dir / "result.json").exists():
                yield trial_dir


def _trial_summary(trial_dir: Path) -> dict | None:
    try:
        data = json.loads((trial_dir / "result.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None

    agent_cfg = (data.get("config") or {}).get("agent") or {}
    agent     = agent_cfg.get("name") or "unknown"
    model     = agent_cfg.get("model_name")
    rewards   = (data.get("verifier_result") or {}).get("rewards") or {}
    if not rewards:
        return None

    elapsed = None
    try:
        s = _dt.datetime.fromisoformat(data["started_at"].replace("Z", "+00:00"))
        f = _dt.datetime.fromisoformat(data["finished_at"].replace("Z", "+00:00"))
        elapsed = round((f - s).total_seconds(), 1)
    except (TypeError, ValueError, AttributeError, KeyError):
        pass

    return {
        "trial_dir":  str(trial_dir.resolve()),
        "trial_name": data.get("trial_name") or trial_dir.name,
        "agent":      agent,
        "model":      model,
        "scalar":     float(rewards.get("reward", 0.0)),
        "signals":    {k: float(rewards.get(k, 0.0)) for k in SIGNAL_KEYS},
        "elapsed_sec": elapsed,
        "exception":  data.get("exception_info") is not None,
    }


def _pick_top(trials: list[dict]) -> dict | None:
    return max((t for t in trials if not t["exception"]),
               key=lambda t: t["scalar"], default=None)


def _pick_surgical(trials: list[dict]) -> dict | None:
    cands = [t for t in trials if not t["exception"] and t["scalar"] >= 0.7]
    return max(cands, key=lambda t: t["signals"]["minimal_diff"], default=None)


def _pick_verbose(trials: list[dict]) -> dict | None:
    cands = [t for t in trials if not t["exception"] and t["scalar"] >= 0.7]
    return min(cands, key=lambda t: t["signals"]["minimal_diff"], default=None)


def _pick_stuck(trials: list[dict]) -> dict | None:
    cands = [t for t in trials if not t["exception"] and t["scalar"] < 0.3]
    return min(cands, key=lambda t: t["scalar"], default=None)


def _pick_cross_model(trials: list[dict], top: dict | None) -> dict | None:
    """Same agent as `top`, different model, highest scalar among the rest."""
    if top is None:
        return None
    cands = [
        t for t in trials
        if t["agent"] == top["agent"] and t["model"] != top["model"]
        and not t["exception"]
    ]
    return max(cands, key=lambda t: t["scalar"], default=None)


def _generated_title(kind: str, t: dict) -> str:
    return {
        "top":         "Top of the leaderboard",
        "surgical":    "The surgical fix",
        "verbose":     "The verbose rewrite",
        "stuck":       "The stuck agent",
        "cross_model": "Same harness, different model",
    }.get(kind, kind)


def _generated_headline(kind: str, t: dict) -> str:
    a, m = t["agent"], t["model"] or "—"
    s = t["scalar"]
    md = t["signals"]["minimal_diff"]
    if kind == "top":
        return f"{a} × {m} reaches scalar {s:.2f} — best of the sweep."
    if kind == "surgical":
        return f"{a} × {m}: scalar {s:.2f}, minimal_diff {md:.2f} — touches almost nothing."
    if kind == "verbose":
        return f"{a} × {m}: scalar {s:.2f}, minimal_diff {md:.2f} — correct but rewrites broadly."
    if kind == "stuck":
        return f"{a} × {m} hits scalar {s:.2f}. The progress-gate fires here by design."
    if kind == "cross_model":
        return f"{a} × {m}: scalar {s:.2f} — useful contrast against the same harness with a different model."
    return f"{a} × {m}: scalar {s:.2f}"


def _build_entry(kind: str, t: dict, narrative: str) -> dict:
    return {
        "key":         kind,
        "title":       _generated_title(kind, t),
        "headline":    _generated_headline(kind, t),
        "narrative":   narrative,
        "agent":       t["agent"],
        "model":       t["model"],
        "trial_name":  t["trial_name"],
        "trial_dir":   t["trial_dir"],
        "scalar":      round(t["scalar"], 4),
        "signals":     {k: round(v, 4) for k, v in t["signals"].items()},
        "elapsed_sec": t["elapsed_sec"],
    }


def _load_existing_narratives(out_path: Path) -> dict[str, str]:
    """Return key -> narrative from a pre-existing trajectories.json."""
    if not out_path.exists():
        return {}
    try:
        prev = json.loads(out_path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        e["key"]: e.get("narrative", "")
        for e in (prev.get("trajectories") or [])
        if e.get("key")
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs-dir", default=str(DEFAULT_JOBS_DIR))
    parser.add_argument("--output",   default=str(DEFAULT_OUTPUT))
    parser.add_argument("--keep-narratives", action="store_true",
                        help="Preserve narrative text from an existing "
                             "trajectories.json at --output. Default is to "
                             "drop them and start fresh.")
    args = parser.parse_args()

    jobs_dir = Path(args.jobs_dir)
    if not jobs_dir.is_dir():
        print(f"jobs-dir not found: {jobs_dir}", file=sys.stderr)
        return 1

    trials = [s for s in (_trial_summary(d) for d in _iter_trials(jobs_dir)) if s]
    if not trials:
        print(f"no trial results found under {jobs_dir}", file=sys.stderr)
        return 1

    out_path = Path(args.output)
    prev_narratives = (
        _load_existing_narratives(out_path) if args.keep_narratives else {}
    )

    top    = _pick_top(trials)
    cross  = _pick_cross_model(trials, top)
    picks: dict[str, dict | None] = {
        "top":         top,
        "surgical":    _pick_surgical(trials),
        "verbose":     _pick_verbose(trials),
        "cross_model": cross,
        "stuck":       _pick_stuck(trials),
    }

    # Drop duplicates — if `top` and `surgical` are the same trial, keep top.
    seen_keys: set[tuple[str, str | None, str]] = set()
    entries = []
    for kind, t in picks.items():
        if t is None:
            continue
        sig = (t["agent"], t["model"], t["trial_name"])
        if sig in seen_keys:
            continue
        seen_keys.add(sig)
        entries.append(_build_entry(kind, t, prev_narratives.get(kind, "")))

    cells = defaultdict(list)
    for t in trials:
        cells[(t["agent"], t["model"])].append(t)
    summary = {
        "n_trials":    len(trials),
        "n_cells":     len(cells),
        "n_with_exc":  sum(1 for t in trials if t["exception"]),
    }

    doc = {
        "meta": {
            "generated_at": _dt.datetime.now(_dt.timezone.utc)
                              .replace(microsecond=0).isoformat()
                              .replace("+00:00", "Z"),
            "task":         "deepsource/gh-xjvp-7243-rg9h",
            "jobs_dir":     str(jobs_dir.resolve()),
            "summary":      summary,
            "signals":      list(SIGNAL_KEYS),
            "schema_notes": (
                "trajectories[*].narrative is hand-written. After editing, "
                "rerun this script with --keep-narratives to refresh stats "
                "without losing the prose."
            ),
        },
        "trajectories": entries,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {len(entries)} curated trajectories to {out_path}",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
