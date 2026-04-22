#!/usr/bin/env python3
"""
Run a frontier model through the GHSA-xjvp-7243-rg9h environment.

The agent loop uses the OpenAI Chat Completions API pointed at
OpenRouter (https://openrouter.ai), which fans out to every major
provider — Anthropic, OpenAI, Google, DeepSeek, Mistral, Meta — behind
one SDK and one API key. Model IDs follow OpenRouter's `provider/slug`
convention (e.g. `anthropic/claude-haiku-4.5`, `openai/gpt-5.4`,
`google/gemini-2.5-pro`).

Usage
-----
    tools/run_agent.py --model anthropic/claude-haiku-4.5
    tools/run_agent.py --model openai/gpt-5.4 --output result.json
    tools/run_agent.py --agent echo            # smoke-test plumbing

Environment
-----------
    OPENROUTER_API_KEY   required unless --agent=echo
    OPENROUTER_BASE_URL  optional (default https://openrouter.ai/api/v1)
    GLOBSTAR_BIN         path to globstar binary (default: globstar)
    SENTINEL_API_KEY     optional — enables Sentinel-backed no_new_issues
                         and code_quality_delta signals. See reward.py.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
ENV_DIR = ROOT / "env_gh-xjvp-7243-rg9h"
sys.path.insert(0, str(ENV_DIR))

import harness           # noqa: E402
import reward as reward_mod  # noqa: E402

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
MAX_TURNS = 40


# -----------------------------------------------------------------------------
# Tool definitions (shared across all providers, in OpenAI Chat format)
# -----------------------------------------------------------------------------

def _tool_defs() -> List[Dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a file from the workspace. Path is relative to repo root.",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_dir",
                "description": "List entries in a directory. Path relative to repo root; defaults to '.'.",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "write_file",
                "description": "Overwrite a file in the workspace with new content.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path":    {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_tests",
                "description": "Run the regression tests. Returns stdout/stderr/exit code.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_globstar",
                "description": "Run the target CWE-22 Globstar checker.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "submit",
                "description": "Indicate the fix is complete and trigger final grading.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]


def _dispatch(ws: harness.Workspace, name: str, args: Dict[str, Any]) -> str:
    """Run a tool call. Returns the stringified tool result."""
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


# -----------------------------------------------------------------------------
# Agent loop
# -----------------------------------------------------------------------------

def run_router(model: str, reasoning_effort: str = "", live: bool = False) -> Dict[str, Any]:
    """Single-path agent loop against any OpenAI-Chat-compatible endpoint.

    `reasoning_effort` is passed through OpenRouter's unified `reasoning`
    parameter (OpenRouter normalizes effort="high" into the appropriate
    per-provider knob: Anthropic extended thinking, Gemini thinking_level,
    OpenAI reasoning_effort). Empty string = no reasoning override.

    `live=True` streams each tool call to stderr as it happens and
    prints a formatted reward vector at the end — useful for demos and
    live narration.
    """
    from openai import OpenAI

    api_key  = os.environ["OPENROUTER_API_KEY"]
    base_url = os.environ.get("OPENROUTER_BASE_URL", DEFAULT_BASE_URL)
    client = OpenAI(api_key=api_key, base_url=base_url)

    extra_body: Dict[str, Any] = {}
    if reasoning_effort:
        extra_body["reasoning"] = {"effort": reasoning_effort}

    ws = harness.Workspace()
    trajectory: List[Dict[str, Any]] = []
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": harness.AGENT_SYSTEM_PROMPT},
        {"role": "user", "content":
            "The repository under scp/ contains a CWE-22 path traversal. "
            "Find and fix it. Use the tools. Call submit() when done."},
    ]

    if live:
        _live_header(model, reasoning_effort)

    start = time.time()
    done = False
    for turn in range(MAX_TURNS):
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=_tool_defs(),
            tool_choice="auto",
            extra_body=extra_body or None,
        )
        msg = resp.choices[0].message
        assistant: Dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant["tool_calls"] = [
                {
                    "id":   tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name,
                                 "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        messages.append(assistant)

        if not msg.tool_calls:
            break

        for tc in msg.tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            if name == "submit":
                done = True
            result = _dispatch(ws, name, args)
            if live:
                _live_tool_call(time.time() - start, name, args, result)
            messages.append({
                "role":         "tool",
                "tool_call_id": tc.id,
                "content":      str(result)[:20000],
            })
            trajectory.append({"turn": turn, "tool": name, "input": args})
        if done:
            break

    elapsed = time.time() - start
    if live:
        print(f"  [{elapsed:6.1f}s] scoring…  (globstar + go test + marvin + diff)",
              file=sys.stderr, flush=True)
    vec = reward_mod.compute_reward(ws.base)
    scalar = reward_mod.scalar_reward(vec)
    ws.cleanup()
    if live:
        _live_reward(time.time() - start, vec, scalar, len(trajectory))
    return {
        "model":        model,
        "reasoning":    reasoning_effort or None,
        "turns_used":   len(trajectory),
        "elapsed_sec":  round(elapsed, 2),
        "trajectory":   trajectory,
        "reward_vec":   vec,
        "reward":       scalar,
        "completed":    done,
    }


# -----------------------------------------------------------------------------
# Pretty-printing for --live / demo mode
# -----------------------------------------------------------------------------

def _live_header(model: str, reasoning: str) -> None:
    r = f"  reasoning={reasoning}" if reasoning else ""
    print(f"\n▶ rolling out  model={model}{r}", file=sys.stderr, flush=True)
    print(f"  task: CWE-22 path traversal in charmbracelet/wish (scp/)\n",
          file=sys.stderr, flush=True)


def _live_tool_call(t: float, name: str, args: Dict[str, Any], result: str) -> None:
    # Render the tool invocation compactly; keep the result summary very short.
    if name == "read_file" or name == "list_dir":
        hint = args.get("path", "")
    elif name == "write_file":
        hint = f"{args.get('path','')}  ({len(args.get('content','')):,} bytes)"
    elif name == "submit":
        hint = ""
    else:
        hint = ""

    # Compact result hint — pull finding count / pass count out of tool JSON.
    rtext = str(result)
    summary = ""
    if name == "run_globstar":
        summary = "checker fired" if "ERR" in rtext else "checker clean"
    elif name == "run_tests":
        summary = "tests ran"
        if "FAIL" in rtext:
            summary = "tests FAILED"
        elif "--- PASS" in rtext or "\"Action\": \"pass\"" in rtext or '"Action":"pass"' in rtext:
            summary = "tests passed"

    line = f"  [{t:6.1f}s] {name:<14}{hint}"
    if summary:
        line += f"    → {summary}"
    print(line, file=sys.stderr, flush=True)


def _live_reward(t: float, vec: Dict[str, Any], scalar: float, turns: int) -> None:
    weights = reward_mod.WEIGHTS
    labels = {
        "target_issue_fixed": "target_issue_fixed",
        "no_new_issues":      "no_new_issues     ",
        "tests_pass":         "tests_pass        ",
        "code_quality_delta": "code_quality_delta",
        "minimal_diff":       "minimal_diff      ",
    }
    print(f"\n  [{t:6.1f}s] done.  {turns} tool calls.\n", file=sys.stderr, flush=True)
    print("  Reward vector:", file=sys.stderr, flush=True)
    for k in ["target_issue_fixed", "no_new_issues", "tests_pass",
              "code_quality_delta", "minimal_diff"]:
        v = float(vec[k])
        w = weights.get(k, 0.0)
        bar = "█" * int(round(v * 20)) + "░" * (20 - int(round(v * 20)))
        print(f"    {labels[k]}  {bar}  {v:.2f}   (weight {w:.2f})",
              file=sys.stderr, flush=True)
    print(f"\n  Scalar reward: {scalar:.3f}\n", file=sys.stderr, flush=True)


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
        "model":      "echo:gold_patch",
        "reward_vec": vec,
        "reward":     scalar,
        "completed":  True,
    }


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=["router", "echo"], default="router")
    parser.add_argument("--model",
                        default="anthropic/claude-haiku-4.5",
                        help="OpenRouter model ID (provider/slug)")
    parser.add_argument("--reasoning", default="",
                        choices=["", "minimal", "low", "medium", "high"],
                        help="pass through OpenRouter's unified reasoning.effort")
    parser.add_argument("--output", default=None, help="write JSON result to this path")
    parser.add_argument("--live", action="store_true",
                        help="stream tool calls to stderr as they happen + "
                             "print a formatted reward vector at the end; "
                             "suitable for demos / live narration")
    parser.add_argument("--quiet", action="store_true",
                        help="skip the final JSON dump to stdout (useful with --live)")
    args = parser.parse_args()

    if args.agent == "echo":
        result = run_echo()
    else:
        if not os.environ.get("OPENROUTER_API_KEY"):
            print("OPENROUTER_API_KEY not set", file=sys.stderr)
            return 2
        result = run_router(args.model, reasoning_effort=args.reasoning, live=args.live)

    text = json.dumps(result, indent=2, default=str)
    if not args.quiet:
        print(text)
    if args.output:
        Path(args.output).write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
