#!/usr/bin/env python3
"""
Curate a small set of per-run baseline JSONs into a single
`trajectories.json` intended for a marketing / showcase website.

Why: the raw files under baselines/runs/ are comprehensive but messy —
36 files × full tool-call histories × reward details × stats. A site
wants a hand-picked subset with annotated narratives and flat data
shapes that a charting library (unovis, recharts, etc.) can render
with minimal transformation.

Run:
    python3 tools/curate_trajectories.py \\
        --output baselines/trajectories.json

Shape of the output — see docstring on `_build()` below.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "baselines" / "runs"
ENV_DIR = ROOT / "env_gh-xjvp-7243-rg9h"
sys.path.insert(0, str(ENV_DIR))
import reward as reward_mod  # noqa: E402


# Hand-picked trajectories. Each entry points at a specific per-run
# JSON and pairs it with a title + narrative blurb for the site.
# Ordering here is the order they'll appear on the page.
SHOWCASE = [
    {
        "key":         "haiku-surgical",
        "file":        "baseline_anthropic_claude-haiku-4.5+high_run1.json",
        "title":       "The surgical fix",
        "subtitle":    "Claude Haiku 4.5 (high reasoning)",
        "headline":    "11 tool calls. 29 seconds. A 10-line fix that beats the upstream reference.",
        "narrative": (
            "The smallest model in our benchmark produces the cleanest fix. "
            "Haiku lists the repo, reads scp/filesystem.go, runs the checker "
            "to confirm the bug, writes a surgical 10-line edit to the "
            "`prefixed()` function, re-runs tests + checker to verify, and "
            "submits. Every reward signal registers near-maximum: target "
            "checker silent, regression tests pass, no new security or style "
            "findings, and minimal_diff=0.95 — the agent touched only what "
            "the advisory actually called out."
        ),
        "tags":        ["frontier", "closed", "reasoning", "top-performer"],
    },
    {
        "key":         "glm5-open-weight",
        "file":        "baseline_z-ai_glm-5+high_run1.json",
        "title":       "Open-weight catches up",
        "subtitle":    "Z.ai GLM-5 (high reasoning)",
        "headline":    "31 turns. Open-weight model scores within 0.004 of Claude Haiku.",
        "narrative": (
            "GLM-5 is an open-weight model from Z.ai. On this task it hits "
            "scalar 0.997, statistically indistinguishable from Claude "
            "Haiku 4.5. The trajectory is longer — 31 turns versus Haiku's "
            "11 — because GLM-5 reads far more of the codebase before "
            "committing to an edit. But the final fix profile is identical: "
            "target fixed, tests pass, no new issues, minimal diff."
        ),
        "tags":        ["frontier", "open-weight", "reasoning"],
    },
    {
        "key":         "gpt52-verbose",
        "file":        "baseline_openai_gpt-5.2+high_run1.json",
        "title":       "The verbose rewrite",
        "subtitle":    "OpenAI GPT-5.2 (high reasoning)",
        "headline":    "26 turns. 8.5 minutes. Correct fix. 90+ lines changed.",
        "narrative": (
            "GPT-5.2 with high reasoning takes the long road. It reads 15 "
            "files, runs tests three times, rewrites containment logic "
            "throughout filesystem.go. The fix is functionally correct — "
            "all three correctness gates report 1.0 — but minimal_diff "
            "collapses to 0.39 because the diff is roughly 90 lines. "
            "Scalar 0.96 vs Haiku's 0.997. The per-signal breakdown is "
            "the story: two models, same correctness, very different "
            "parsimony."
        ),
        "tags":        ["frontier", "closed", "reasoning", "verbose"],
    },
    {
        "key":         "gemini-stuck",
        "file":        "baseline_google_gemini-3-flash-preview+high_run2.json",
        "title":       "The stuck agent",
        "subtitle":    "Gemini 3 Flash (high reasoning) — run 2/3",
        "headline":    "40 turns. 26 run_globstar calls. Never submitted. Scalar 0.000.",
        "narrative": (
            "This is the failure mode the reward design is built to catch. "
            "Gemini 3 Flash writes an edit that doesn't silence the checker, "
            "then keeps running run_globstar over and over — 26 times — "
            "hoping the output changes. It hits the 40-turn cap without "
            "ever calling submit. Every correctness gate reports 0.0. A "
            "checker-only reward would have given this rollout some "
            "partial credit; the multi-signal vector correctly zeros it. "
            "On two of the other three runs this same model scored 0.99+ — "
            "so this isn't model failure, it's stochastic gaming behavior "
            "we want to penalize."
        ),
        "tags":        ["failure-mode", "anti-gaming", "reasoning"],
    },
    {
        "key":         "deepseek-slow",
        "file":        "baseline_deepseek_deepseek-v3.2+high_run1.json",
        "title":       "Slow and steady",
        "subtitle":    "DeepSeek V3.2 (high reasoning)",
        "headline":    "29 turns. 13 minutes. Consistently correct, never in a rush.",
        "narrative": (
            "DeepSeek V3.2 is the slowest model in the benchmark (mean 11 "
            "minutes per rollout) but one of the steadiest. This run takes "
            "13 minutes across 29 turns: reads 15 files, runs tests five "
            "times, refines. Scalar 0.98 — correctness is clean, quality "
            "takes a small hit for a few new linter warnings, minimal_diff "
            "sits mid-range. Pragmatically useful datapoint: reasoning "
            "depth does not always trade off against scalar — just "
            "against wall-clock."
        ),
        "tags":        ["frontier", "open-weight", "reasoning", "slow"],
    },
]

# Signal metadata — mirrored from aggregate_baselines.py so this file
# is self-contained for the marketing consumer.
SIGNAL_META = [
    {"name": "target_issue_fixed", "label": "Target issue fixed",  "weight_key": "target_issue_fixed", "source": "Globstar",           "kind": "gate"},
    {"name": "no_new_issues",      "label": "No new security issues", "weight_key": "no_new_issues",      "source": "marvin-standalone", "kind": "gate"},
    {"name": "tests_pass",         "label": "Tests pass",            "weight_key": "tests_pass",         "source": "go test",           "kind": "gate"},
    {"name": "code_quality_delta", "label": "Code quality delta",    "weight_key": "code_quality_delta", "source": "marvin-standalone", "kind": "gradient"},
    {"name": "minimal_diff",       "label": "Minimal diff",          "weight_key": "minimal_diff",       "source": "diff",               "kind": "gradient"},
]


def _compact_timeline(trajectory: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One compact event per tool call, keyed by turn index.

    We don't have per-tool timestamps (only the rollout's total
    elapsed_sec), so the `turn` index serves as the ordering/x-axis.
    Compact args — drop write_file contents, keep path hints.
    """
    out = []
    for entry in trajectory:
        tool = entry["tool"]
        args = entry.get("input") or {}
        hint = ""
        if tool in ("read_file", "list_dir"):
            hint = args.get("path", "")
        elif tool == "write_file":
            path = args.get("path", "")
            bytes_ = len(args.get("content") or "")
            hint = f"{path} ({bytes_:,} B)"
        out.append({
            "turn": entry["turn"],
            "tool": tool,
            "hint": hint,
        })
    return out


def _build(pick: dict, raw: dict) -> dict:
    scalar = reward_mod.scalar_reward(raw["reward_vec"])
    tool_counts = dict(Counter(t["tool"] for t in raw["trajectory"]))
    return {
        "key":       pick["key"],
        "title":     pick["title"],
        "subtitle":  pick["subtitle"],
        "headline":  pick["headline"],
        "narrative": pick["narrative"],
        "tags":      pick["tags"],
        "model":     raw["model"],
        "reasoning": raw.get("reasoning"),
        "provider":  raw["model"].split("/", 1)[0] if "/" in raw["model"] else None,
        "stats": {
            "turns":        raw["turns_used"],
            "elapsed_sec":  round(raw["elapsed_sec"], 1),
            "completed":    raw["completed"],
        },
        "reward": {
            "scalar":  round(scalar, 4),
            "signals": {k: round(float(v), 4) for k, v in raw["reward_vec"].items()},
        },
        "tool_counts": tool_counts,
        "timeline":    _compact_timeline(raw["trajectory"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--output",   default=str(ROOT / "baselines" / "trajectories.json"))
    args = parser.parse_args()

    runs_dir = Path(args.runs_dir)
    trajectories = []
    missing = []
    for pick in SHOWCASE:
        path = runs_dir / pick["file"]
        if not path.exists():
            missing.append(pick["file"])
            continue
        raw = json.loads(path.read_text())
        trajectories.append(_build(pick, raw))

    if missing:
        print("missing run files:", missing, file=sys.stderr)
        return 1

    doc = {
        "meta": {
            "generated_at": _dt.datetime.now(_dt.timezone.utc)
                               .replace(microsecond=0)
                               .isoformat().replace("+00:00", "Z"),
            "env_id": "gh-xjvp-7243-rg9h",
            "reward": {
                "weights": {k: round(float(v), 4) for k, v in reward_mod.WEIGHTS.items()},
                "signals": SIGNAL_META,
            },
            "schema_notes": {
                "timeline":    "List of {turn, tool, hint} events, ordered by turn.",
                "tool_counts": "Map of tool name → call count. Flatten to bar chart rows with trajectory × tool.",
                "reward.signals": "Map of signal name → value in [0,1]. Flatten with trajectory.key to feed grouped-bar or radar charts.",
            },
        },
        "trajectories": trajectories,
    }

    Path(args.output).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {len(trajectories)} trajectories to {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
