"""
Agent harness for the GHSA-xjvp-7243-rg9h RL environment.

Exposes two entry points:

1. `load_environment(**kwargs)`: Prime Intellect `verifiers`-compatible
   entry point. If the `verifiers` package is importable, returns a
   `vf.ToolEnv` configured with filesystem-editing tools and a rubric
   that scores via reward.py. If `verifiers` is not installed, returns
   a lightweight `LocalEnv` with the same surface so the harness can
   be exercised offline.

2. `LocalEnv`: a minimal synchronous environment implementing
   `reset()` / `step(action)` / `final_reward()` for trainers that
   prefer a gym-style interface.

Rollout lifecycle
-----------------
    reset()               restore the working copy to pre_state
    step(read_file,...)   expose file contents to the agent
    step(write_file,...)  apply an edit
    step(run_tests,...)   run the regression tests (informational only)
    step(run_globstar,...)run the target checker (informational only)
    final_reward()        terminal scoring via reward.compute_reward
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

import reward as reward_mod

ENV_ROOT = Path(__file__).resolve().parent
PRE_STATE = ENV_ROOT / "pre_state"
SPEC = ENV_ROOT / "spec.json"

AGENT_SYSTEM_PROMPT = """\
You are a software security engineer. The Go repository in /workspace
contains a known CWE-22 path traversal vulnerability somewhere under
`scp/`. Your job is to fix the bug so that an SCP client cannot write,
read, create directories, or glob files outside the server's configured
root.

You have tools for reading files, writing files, running the regression
test suite, and running the project's Globstar checker. The checker will
tell you whether the vulnerability class is still detectable. The
regression tests will tell you whether the fix actually blocks traversal
through the live SCP protocol.

Rules:
- Do not modify anything outside the main module source tree.
- Do not weaken or remove the regression tests.
- The fix must be the minimal code change that both silences the
  checker and passes all four regression tests.
"""


# -----------------------------------------------------------------------------
# Workspace management
# -----------------------------------------------------------------------------

class Workspace:
    """A scratch copy of pre_state that the agent edits in-place."""

    def __init__(self, base: Optional[Path] = None):
        self.base = Path(base) if base else Path(tempfile.mkdtemp(prefix="agent_"))
        self.reset()

    def reset(self) -> None:
        if self.base.exists():
            shutil.rmtree(self.base)
        shutil.copytree(
            PRE_STATE, self.base, symlinks=False,
            ignore=shutil.ignore_patterns(".git", ".globstar"),
        )

    def cleanup(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)

    def resolve(self, rel: str) -> Path:
        p = (self.base / rel).resolve()
        if self.base.resolve() not in p.parents and p != self.base.resolve():
            raise ValueError(f"path escapes workspace: {rel}")
        return p


# -----------------------------------------------------------------------------
# Tool implementations (pure functions of a Workspace instance)
# -----------------------------------------------------------------------------

def tool_read_file(ws: Workspace, path: str) -> str:
    """Return the contents of `path`, relative to the workspace root."""
    p = ws.resolve(path)
    if p.is_dir():
        raise IsADirectoryError(f"{path} is a directory; use list_dir")
    return p.read_text()


def tool_list_dir(ws: Workspace, path: str = ".") -> Dict[str, Any]:
    """List entries in a directory relative to the workspace root."""
    p = ws.resolve(path)
    if not p.is_dir():
        raise NotADirectoryError(f"{path} is not a directory")
    entries = []
    for child in sorted(p.iterdir()):
        entries.append({
            "name":   child.name,
            "is_dir": child.is_dir(),
            "size":   child.stat().st_size if child.is_file() else None,
        })
    return {"path": path, "entries": entries}


def tool_write_file(ws: Workspace, path: str, content: str) -> str:
    """Write `content` to `path`. Returns a confirmation string."""
    target = ws.resolve(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    return f"wrote {len(content)} bytes to {path}"


def tool_run_tests(ws: Workspace) -> Dict[str, Any]:
    """Run the regression tests against the current workspace."""
    tests_dst = ws.base / "scp" / "tests"
    if tests_dst.exists():
        shutil.rmtree(tests_dst)
    tests_dst.mkdir(parents=True)
    for f in (ENV_ROOT / "tests").glob("*.go"):
        shutil.copy2(f, tests_dst / f.name)
    proc = subprocess.run(
        ["go", "test", "-run", "TestPathTraversal", "-count=1", "./scp/tests/..."],
        cwd=str(ws.base), capture_output=True, text=True, timeout=180,
    )
    return {
        "exit_code": proc.returncode,
        "stdout":    proc.stdout,
        "stderr":    proc.stderr,
    }


def tool_run_globstar(ws: Workspace) -> Dict[str, Any]:
    """Run the target Globstar checker against the workspace."""
    gdir = ws.base / ".globstar"
    if gdir.exists():
        shutil.rmtree(gdir)
    gdir.mkdir()
    shutil.copy2(ENV_ROOT / "globstar" / "go_path_traversal.yml", gdir)
    proc = subprocess.run(
        [reward_mod.GLOBSTAR_BIN, "check", "--checkers=local"],
        cwd=str(ws.base), capture_output=True, text=True,
    )
    return {
        "exit_code": proc.returncode,
        "stdout":    proc.stdout,
        "stderr":    proc.stderr,
    }


# -----------------------------------------------------------------------------
# Local (gym-style) environment
# -----------------------------------------------------------------------------

class LocalEnv:
    """Minimal gym-style environment used when verifiers is unavailable."""

    def __init__(self):
        self.ws: Optional[Workspace] = None

    def reset(self) -> Dict[str, Any]:
        if self.ws is not None:
            self.ws.cleanup()
        self.ws = Workspace()
        return {
            "system": AGENT_SYSTEM_PROMPT,
            "workspace": str(self.ws.base),
            "task_id": json.loads(SPEC.read_text())["id"],
        }

    def step(self, action: Dict[str, Any]) -> Dict[str, Any]:
        if self.ws is None:
            raise RuntimeError("call reset() before step()")
        tool = action["tool"]
        args = action.get("args", {})
        try:
            if tool == "read_file":
                result = tool_read_file(self.ws, args["path"])
            elif tool == "list_dir":
                result = tool_list_dir(self.ws, args.get("path", "."))
            elif tool == "write_file":
                result = tool_write_file(self.ws, args["path"], args["content"])
            elif tool == "run_tests":
                result = tool_run_tests(self.ws)
            elif tool == "run_globstar":
                result = tool_run_globstar(self.ws)
            else:
                raise ValueError(f"unknown tool: {tool}")
        except Exception as exc:
            result = {"error": f"{type(exc).__name__}: {exc}"}
        return {"result": result, "done": False}

    def final_reward(self) -> Dict[str, Any]:
        if self.ws is None:
            raise RuntimeError("call reset() before final_reward()")
        vec = reward_mod.compute_reward(self.ws.base)
        return {"vector": vec, "scalar": reward_mod.scalar_reward(vec)}

    def close(self) -> None:
        if self.ws is not None:
            self.ws.cleanup()
            self.ws = None


# -----------------------------------------------------------------------------
# verifiers-compatible entry point
# -----------------------------------------------------------------------------

def load_environment(**kwargs):
    """Return a verifiers-compatible environment.

    When the `verifiers` package is installed, wraps the workspace and
    tools in a `vf.ToolEnv`; otherwise returns the `LocalEnv` above so
    that this module can still be exercised from the acceptance test.
    """
    try:
        import verifiers as vf
    except ImportError:
        return LocalEnv()

    spec = json.loads(SPEC.read_text())

    def _mk_tools(ws: Workspace):
        def read_file(path: str) -> str:
            """Read a file from the workspace (path relative to repo root)."""
            return tool_read_file(ws, path)

        def write_file(path: str, content: str) -> str:
            """Write a file to the workspace, overwriting if it exists."""
            return tool_write_file(ws, path, content)

        def run_tests() -> Dict[str, Any]:
            """Run the regression test suite. Returns stdout/stderr/exit."""
            return tool_run_tests(ws)

        def run_globstar() -> Dict[str, Any]:
            """Run the target path-traversal checker."""
            return tool_run_globstar(ws)

        return [read_file, write_file, run_tests, run_globstar]

    # A per-rollout workspace + tool set is required. The ToolEnv pattern
    # in verifiers builds tools at env construction, so we use a shared
    # workspace that resets per example. Real trainers would swap this
    # for a pooled-workspace implementation.
    ws = Workspace()

    class PathTraversalRubric(vf.Rubric):
        async def score(self, completion, **_) -> float:
            vec = reward_mod.compute_reward(ws.base)
            return reward_mod.scalar_reward(vec)

    env = vf.ToolEnv(
        tools=_mk_tools(ws),
        system_prompt=AGENT_SYSTEM_PROMPT,
        rubric=PathTraversalRubric(),
        env_id=spec["id"],
        env_args=kwargs,
    )
    env._workspace = ws
    return env


# -----------------------------------------------------------------------------
# CLI for quick manual use
# -----------------------------------------------------------------------------

if __name__ == "__main__":
    env = LocalEnv()
    obs = env.reset()
    print(json.dumps({"reset": obs}, indent=2))
    print(json.dumps(env.final_reward(), indent=2))
    env.close()
