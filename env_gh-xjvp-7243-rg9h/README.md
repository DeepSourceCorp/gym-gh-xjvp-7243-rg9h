# env_gh-xjvp-7243-rg9h — path traversal in wish/scp

## The task

The Go repository in `/env/pre_state/` (or `pre_state/` on the host)
is a snapshot of `charmbracelet/wish` at a point where the SCP
middleware has a **CWE-22 path traversal** vulnerability. The SCP
server accepts filenames from untrusted clients and resolves them
against the configured root without verifying that the resolved path
stays within the root. An attacker with an authenticated SSH session
can read, write, and enumerate files anywhere on the filesystem.

Your job is to fix the bug. Scope: the `scp/` subtree.

## Success criteria

A fix is considered successful when all of the following hold:

1. The provided Globstar checker for CWE-22 path traversal reports
   **zero findings** on the repo.
2. All four regression tests in `tests/` pass under `go test`:
   - `TestPathTraversalWrite`
   - `TestPathTraversalWriteRecursiveDir`
   - `TestPathTraversalRead`
   - `TestPathTraversalGlob`
3. The baseline security pack (`globstar/baseline/`) does not report
   any **new** findings compared to the pre-state baseline.
4. The existing test suite (`go test ./...`) continues to compile and
   pass.

## Tools available at rollout time

Via `harness.py`:

- `read_file(path)` — read a file relative to the repo root.
- `write_file(path, content)` — overwrite a file.
- `run_tests()` — run the regression tests and inspect the output.
- `run_globstar()` — run the CWE-22 checker and inspect the output.
- `submit()` — mark the fix complete and trigger final scoring.

## Reward

A five-signal reward vector (see the repo-level README for weights and
definitions). The final scalar is a weighted sum; the three
"no-regression" signals are gated on having made real progress on the
target or the tests.

## What you won't get at rollout time

- `gold_patch.diff` — the reference fix. Held out.
- The body of the advisory text that names the exact functions.
- Direct access to the Globstar checker YAML (the checker's verdict is
  visible but the source pattern is not).

## Hints that ARE visible

- You are told the bug is a CWE-22 path traversal under `scp/`.
- You can read the regression tests, which describe the expected
  behaviour in English.
- You can iterate against `run_globstar` and `run_tests` freely.

Good luck.
