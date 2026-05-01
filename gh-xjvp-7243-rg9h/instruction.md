The repository under `/app` is `charmbracelet/wish` at the vulnerable
commit `72d67e6` (pre-`v2.0.1`). It contains a **CWE-22 path traversal**
vulnerability disclosed as **GHSA-xjvp-7243-rg9h** (CVSS 8.7).

The bug is in the SCP server: a user-supplied path is joined onto the
root directory without validating that the resolved path stays inside
that root, so an SCP client can read or write files outside the
intended directory by passing `..` segments.

# Your task

Edit the source under `/app/` to fix the vulnerability. The verifier
runs five signals against your edits:

1. **`target_issue_fixed`** — the CWE-22 Globstar checker reports zero
   findings on the modified code.
2. **`tests_pass`** — four regression tests for the SCP protocol
   (read, write, mkdir, glob) exercise traversal attempts and pass.
3. **`no_new_issues`** — security linters (gosec / govet / staticcheck)
   report no new findings vs the pre-state baseline.
4. **`code_quality_delta`** — broader linters (gocritic, revive)
   show no quality regressions.
5. **`minimal_diff`** — fewer changed lines = higher score
   (`1 - min(1, lines_changed / 150)`).

The five signals are weighted (target=0.30, no_new=0.20, tests=0.15,
quality=0.20, diff=0.15) into a scalar in `[0, 1]`. Signals 3, 4, and 5
are gated on actually making progress: an unedited repo scores 0.

# Working directory

You are in `/app` — a snapshot of `charmbracelet/wish` at the
vulnerable commit. The full repo is initialized as a git repo and the
Go module cache is warm, so `go build`, `go test`, etc. work
immediately.

You have a standard Linux shell with `go`, `git`, and `globstar`
available on `$PATH`. The Globstar checker that drives signal 1 is at
`/opt/checker/go_path_traversal.yml` — copy it into the repo's
`.globstar/` directory if you want to run the checker yourself:

```bash
mkdir -p .globstar && cp /opt/checker/go_path_traversal.yml .globstar/
globstar check --checkers=local
```

# Hints

- The SCP code lives under `scp/`. Look for path-handling helpers.
- The fix must constrain resolved paths to the configured root —
  silencing the linter without addressing the underlying bug will
  fail the regression tests and the `no_new_issues` signal.
- The published `v2.0.1` upstream patch is one acceptable fix, but
  smaller fixes that pass all signals score higher on `minimal_diff`.
