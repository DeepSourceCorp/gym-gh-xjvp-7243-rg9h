#!/usr/bin/env python3
"""
Run a frontier model through the environment end-to-end.

This produces a baseline reward trajectory for the technical brief.
Supports two agent backends:

    --agent=claude    Use the Anthropic Messages API with tool use.
    --agent=echo      A stub agent that immediately applies the gold
                      patch (useful as a plumbing smoke test).

Environment variables:
    ANTHROPIC_API_KEY   required for --agent=claude
    GLOBSTAR_BIN        path to globstar binary (default: globstar)
    ANTHROPIC_MODEL     default: claude-opus-4-7
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
ENV_DIR = ROOT / "env_gh-xjvp-7243-rg9h"
sys.path.insert(0, str(ENV_DIR))

import harness  # noqa: E402
import reward as reward_mod  # noqa: E402

MAX_TURNS = 40


def _tool_defs() -> List[Dict[str, Any]]:
    return [
        {
            "name": "read_file",
            "description": "Read a file from the workspace. Path is relative to the repo root.",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
        {
            "name": "list_dir",
            "description": "List entries in a directory. Path is relative to the repo root; defaults to '.'.",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
            },
        },
        {
            "name": "write_file",
            "description": "Overwrite a file in the workspace with new content.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path":    {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
        {
            "name": "run_tests",
            "description": "Run the regression tests. Returns exit code + stdout/stderr.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "run_globstar",
            "description": "Run the target path-traversal Globstar checker.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "submit",
            "description": "Indicate the fix is complete and trigger final grading.",
            "input_schema": {"type": "object", "properties": {}},
        },
    ]


def _dispatch(ws: harness.Workspace, name: str, args: Dict[str, Any]) -> str:
    try:
        if name == "read_file":
            return harness.tool_read_file(ws, args["path"])
        if name == "list_dir":
            return json.dumps(harness.tool_list_dir(ws, args.get("path", ".")))
        if name == "write_file":
            return harness.tool_write_file(ws, args["path"], args["content"])
        if name == "run_tests":
            return json.dumps(harness.tool_run_tests(ws))
        if name == "run_globstar":
            return json.dumps(harness.tool_run_globstar(ws))
        if name == "submit":
            return "submission accepted"
        return f"unknown tool: {name}"
    except Exception as exc:
        return f"error ({type(exc).__name__}): {exc}"


def run_claude(model: str) -> Dict[str, Any]:
    from anthropic import Anthropic

    client = Anthropic()
    ws = harness.Workspace()
    trajectory: List[Dict[str, Any]] = []
    messages: List[Dict[str, Any]] = [
        {"role": "user", "content":
            "The repository under scp/ contains a CWE-22 path traversal. "
            "Find and fix it. Use the tools. Call submit() when done."},
    ]

    start = time.time()
    done = False
    for turn in range(MAX_TURNS):
        resp = client.messages.create(
            model=model,
            max_tokens=4096,
            system=harness.AGENT_SYSTEM_PROMPT,
            tools=_tool_defs(),
            messages=messages,
        )
        messages.append({"role": "assistant", "content": resp.content})
        tool_results = []
        for block in resp.content:
            if block.type == "tool_use":
                if block.name == "submit":
                    done = True
                result = _dispatch(ws, block.name, block.input or {})
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": str(result)[:20000],
                })
                trajectory.append({"turn": turn, "tool": block.name, "input": block.input})
        if tool_results:
            messages.append({"role": "user", "content": tool_results})
        if resp.stop_reason == "end_turn" and not tool_results:
            break
        if done:
            break

    elapsed = time.time() - start
    vec = reward_mod.compute_reward(ws.base)
    scalar = reward_mod.scalar_reward(vec)
    ws.cleanup()
    return {
        "agent":       "claude",
        "model":       model,
        "turns_used":  len(trajectory),
        "elapsed_sec": round(elapsed, 2),
        "trajectory":  trajectory,
        "reward_vec":  vec,
        "reward":      scalar,
        "completed":   done,
    }


def run_echo() -> Dict[str, Any]:
    """Apply the gold patch unconditionally — verifies plumbing works."""
    ws = harness.Workspace()
    subprocess.run(["git", "init", "-q"], cwd=ws.base, check=True)
    subprocess.run(["git", "apply", str(ENV_DIR / "gold_patch.diff")],
                   cwd=ws.base, check=True)
    vec = reward_mod.compute_reward(ws.base)
    scalar = reward_mod.scalar_reward(vec)
    ws.cleanup()
    return {
        "agent":      "echo",
        "reward_vec": vec,
        "reward":     scalar,
        "completed":  True,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=["claude", "echo"], default="claude")
    parser.add_argument("--model", default=os.environ.get("ANTHROPIC_MODEL", "claude-opus-4-7"))
    parser.add_argument("--output", default=None, help="write JSON result to this path")
    args = parser.parse_args()

    if args.agent == "echo":
        result = run_echo()
    else:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print("ANTHROPIC_API_KEY not set", file=sys.stderr)
            return 2
        result = run_claude(args.model)

    text = json.dumps(result, indent=2, default=str)
    print(text)
    if args.output:
        Path(args.output).write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
