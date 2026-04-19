#!/usr/bin/env python3
"""
Run a frontier model through the environment end-to-end.

This produces a baseline reward trajectory for the technical brief.
Supports four agent backends:

    --agent=claude    Anthropic Messages API with tool use.
    --agent=openai    OpenAI Responses API with tool use. Honors
                      OPENAI_BASE_URL and OPENAI_API_KEY.
    --agent=gemini    Google Gemini via its OpenAI-compatible endpoint
                      (uses GEMINI_API_KEY under the OpenAI SDK).
    --agent=echo      Stub agent that applies the gold patch — plumbing
                      smoke test.

Environment variables:
    ANTHROPIC_API_KEY   required for --agent=claude
    OPENAI_API_KEY      required for --agent=openai
    OPENAI_BASE_URL     optional override for OpenAI-compatible providers
    GEMINI_API_KEY      required for --agent=gemini
    GLOBSTAR_BIN        path to globstar binary (default: globstar)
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


def _openai_responses_tool_defs() -> List[Dict[str, Any]]:
    """Translate the Anthropic-style tool defs to the OpenAI Responses-API tool format."""
    out = []
    for t in _tool_defs():
        out.append({
            "type":        "function",
            "name":        t["name"],
            "description": t["description"],
            "parameters":  t["input_schema"],
        })
    return out


def run_openai(model: str, client: Any = None, agent_label: str = "openai") -> Dict[str, Any]:
    """Agent loop on the OpenAI Responses API.

    Covers both chat models (gpt-4.x, gpt-5.x) and the codex variants,
    which only accept the Responses API. A caller may pass a
    pre-configured client (e.g. pointing at a different base_url) for
    OpenAI-compatible providers.
    """
    from openai import OpenAI

    if client is None:
        client = OpenAI()
    ws = harness.Workspace()
    trajectory: List[Dict[str, Any]] = []
    input_items: List[Dict[str, Any]] = [
        {"role": "user", "content":
            "The repository under scp/ contains a CWE-22 path traversal. "
            "Find and fix it. Use the tools. Call submit() when done."},
    ]

    start = time.time()
    done = False
    for turn in range(MAX_TURNS):
        resp = client.responses.create(
            model=model,
            instructions=harness.AGENT_SYSTEM_PROMPT,
            input=input_items,
            tools=_openai_responses_tool_defs(),
            store=False,
        )

        tool_calls = []
        for item in resp.output:
            d = item.model_dump()
            t = d.get("type")
            # Strip server-generated fields the API rejects on input.
            clean = {k: v for k, v in d.items() if k != "status"}
            if t == "message":
                input_items.append({
                    "role":    clean.get("role", "assistant"),
                    "content": clean.get("content", ""),
                })
            elif t == "function_call":
                input_items.append({
                    "type":      "function_call",
                    "call_id":   clean["call_id"],
                    "name":      clean["name"],
                    "arguments": clean.get("arguments", ""),
                })
                tool_calls.append(clean)
            elif t == "reasoning":
                input_items.append({
                    "type":    "reasoning",
                    "summary": clean.get("summary", []),
                })
            else:
                input_items.append(clean)

        if not tool_calls:
            break

        for call in tool_calls:
            name = call["name"]
            try:
                args = json.loads(call.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            if name == "submit":
                done = True
            result = _dispatch(ws, name, args)
            input_items.append({
                "type":    "function_call_output",
                "call_id": call["call_id"],
                "output":  str(result)[:20000],
            })
            trajectory.append({"turn": turn, "tool": name, "input": args})
        if done:
            break

    elapsed = time.time() - start
    vec = reward_mod.compute_reward(ws.base)
    scalar = reward_mod.scalar_reward(vec)
    ws.cleanup()
    return {
        "agent":       agent_label,
        "model":       model,
        "turns_used":  len(trajectory),
        "elapsed_sec": round(elapsed, 2),
        "trajectory":  trajectory,
        "reward_vec":  vec,
        "reward":      scalar,
        "completed":   done,
    }


def _openai_chat_tool_defs() -> List[Dict[str, Any]]:
    """Translate the Anthropic-style tool defs to OpenAI Chat Completions format."""
    out = []
    for t in _tool_defs():
        out.append({
            "type": "function",
            "function": {
                "name":        t["name"],
                "description": t["description"],
                "parameters":  t["input_schema"],
            },
        })
    return out


def run_openai_chat(model: str, client: Any, agent_label: str) -> Dict[str, Any]:
    """Agent loop against any /chat/completions-compatible endpoint."""
    ws = harness.Workspace()
    trajectory: List[Dict[str, Any]] = []
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": harness.AGENT_SYSTEM_PROMPT},
        {"role": "user", "content":
            "The repository under scp/ contains a CWE-22 path traversal. "
            "Find and fix it. Use the tools. Call submit() when done."},
    ]

    start = time.time()
    done = False
    for turn in range(MAX_TURNS):
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=_openai_chat_tool_defs(),
            tool_choice="auto",
        )
        msg = resp.choices[0].message
        assistant_entry: Dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_entry["tool_calls"] = [
                {
                    "id":   tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        messages.append(assistant_entry)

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
            messages.append({
                "role":         "tool",
                "tool_call_id": tc.id,
                "content":      str(result)[:20000],
            })
            trajectory.append({"turn": turn, "tool": name, "input": args})
        if done:
            break

    elapsed = time.time() - start
    vec = reward_mod.compute_reward(ws.base)
    scalar = reward_mod.scalar_reward(vec)
    ws.cleanup()
    return {
        "agent":       agent_label,
        "model":       model,
        "turns_used":  len(trajectory),
        "elapsed_sec": round(elapsed, 2),
        "trajectory":  trajectory,
        "reward_vec":  vec,
        "reward":      scalar,
        "completed":   done,
    }


def run_gemini(model: str) -> Dict[str, Any]:
    """Agent loop against Gemini via the native google-genai SDK.

    Uses ThinkingConfig(thinking_level="HIGH") so reasoning models
    (2.5+ and the 3.x line) get a fair shot compared to Claude extended
    thinking and OpenAI reasoning models.
    """
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    client = genai.Client(api_key=api_key)

    def _schema(props: Dict[str, Any], required: List[str]) -> types.Schema:
        properties = {k: types.Schema(type=v["type"].upper()) for k, v in props.items()}
        return types.Schema(type="OBJECT", properties=properties, required=required)

    tool = types.Tool(function_declarations=[
        types.FunctionDeclaration(
            name="read_file",
            description="Read a file from the workspace.",
            parameters=_schema({"path": {"type": "string"}}, ["path"]),
        ),
        types.FunctionDeclaration(
            name="list_dir",
            description="List entries in a directory. Defaults to '.'.",
            parameters=_schema({"path": {"type": "string"}}, []),
        ),
        types.FunctionDeclaration(
            name="write_file",
            description="Overwrite a file with new content.",
            parameters=_schema(
                {"path": {"type": "string"}, "content": {"type": "string"}},
                ["path", "content"]),
        ),
        types.FunctionDeclaration(
            name="run_tests",
            description="Run the regression tests.",
            parameters=types.Schema(type="OBJECT", properties={}),
        ),
        types.FunctionDeclaration(
            name="run_globstar",
            description="Run the target path-traversal Globstar checker.",
            parameters=types.Schema(type="OBJECT", properties={}),
        ),
        types.FunctionDeclaration(
            name="submit",
            description="Indicate the fix is complete and trigger final grading.",
            parameters=types.Schema(type="OBJECT", properties={}),
        ),
    ])

    cfg_kwargs: Dict[str, Any] = {
        "tools":            [tool],
        "system_instruction": harness.AGENT_SYSTEM_PROMPT,
    }
    # thinking_level is supported on the 3.x reasoning line.
    if any(tag in model for tag in ("gemini-3-", "gemini-3.")):
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="HIGH")
    config = types.GenerateContentConfig(**cfg_kwargs)

    ws = harness.Workspace()
    trajectory: List[Dict[str, Any]] = []
    contents: List[types.Content] = [
        types.Content(role="user", parts=[types.Part.from_text(text=(
            "The repository under scp/ contains a CWE-22 path traversal. "
            "Find and fix it. Use the tools. Call submit() when done."))]),
    ]

    start = time.time()
    done = False
    for turn in range(MAX_TURNS):
        response = client.models.generate_content(
            model=model,
            contents=contents,
            config=config,
        )
        candidate = response.candidates[0]
        model_content = candidate.content
        contents.append(model_content)

        function_calls = [p.function_call for p in (model_content.parts or [])
                          if getattr(p, "function_call", None)]
        if not function_calls:
            break

        response_parts = []
        for fc in function_calls:
            name = fc.name
            args = dict(fc.args) if fc.args else {}
            if name == "submit":
                done = True
            result = _dispatch(ws, name, args)
            response_parts.append(types.Part.from_function_response(
                name=name, response={"result": str(result)[:20000]}))
            trajectory.append({"turn": turn, "tool": name, "input": args})
        contents.append(types.Content(role="user", parts=response_parts))
        if done:
            break

    elapsed = time.time() - start
    vec = reward_mod.compute_reward(ws.base)
    scalar = reward_mod.scalar_reward(vec)
    ws.cleanup()
    return {
        "agent":       "gemini",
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
    parser.add_argument("--agent", choices=["claude", "openai", "gemini", "echo"], default="claude")
    parser.add_argument("--model", default=None, help="model ID for the chosen agent")
    parser.add_argument("--output", default=None, help="write JSON result to this path")
    args = parser.parse_args()

    if args.agent == "echo":
        result = run_echo()
    elif args.agent == "openai":
        if not os.environ.get("OPENAI_API_KEY"):
            print("OPENAI_API_KEY not set", file=sys.stderr)
            return 2
        result = run_openai(args.model or "gpt-5")
    elif args.agent == "gemini":
        if not os.environ.get("GEMINI_API_KEY"):
            print("GEMINI_API_KEY not set", file=sys.stderr)
            return 2
        result = run_gemini(args.model or "gemini-2.5-pro")
    else:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print("ANTHROPIC_API_KEY not set", file=sys.stderr)
            return 2
        result = run_claude(args.model or "claude-opus-4-7")

    text = json.dumps(result, indent=2, default=str)
    print(text)
    if args.output:
        Path(args.output).write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
