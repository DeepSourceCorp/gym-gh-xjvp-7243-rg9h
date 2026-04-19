# Checker design: semantic CWE-22 path traversal for Go

This document explains the detection strategy behind
`globstar/go_path_traversal.yml`, why the checker is not trivially
gameable, and how it was tested.

## The vulnerability class we want to catch

CWE-22 path traversal, specifically the "clean-then-join-without-check"
shape that is extremely common in Go code:

```go
func resolveUnderRoot(root, userPath string) string {
    cleaned := filepath.Clean(userPath)
    return filepath.Join(root, cleaned)  // escape possible
}
```

`filepath.Clean` is a syntactic simplification, not a validation step.
It preserves leading `..` segments when no absolute reference point is
present. `filepath.Join(root, "../../etc/passwd")` then evaluates the
`..` segments **relative to root**, producing a path that escapes the
root — the precise hazard the wish `prefixed()` bug embodies.

## The semantic pattern

The checker fires on a function or method whose body:

1. Contains a call to `filepath.Clean` or `path.Clean`.
2. Contains a call to `filepath.Join` or `path.Join`.
3. Does **not** contain any of the following containment markers:
   - the identifier `Separator` (as in
     `strings.HasPrefix(joined, root + string(filepath.Separator))`, the
     canonical correct check);
   - a call to `filepath.Rel` (the alternative containment check);
   - a reference to `securejoin` or `SecureJoin` (the
     `github.com/cyphar/filepath-securejoin` library);
   - a string resembling a diagnostic message from a correct
     implementation ("path traversal detected", "outside root");
   - a call to `EvalSymlinks` (the paranoid canonicalizing check).

The positive-match markers (`Clean`, `Join`) identify functions that
participate in path resolution. The negative-match markers express the
invariant that a correct implementation must contain **some** evidence
of a containment check. Absence of all of them is the signal.

## Why this isn't a grep

Three properties make the pattern meaningfully semantic:

- It is rooted at a syntactic subtree — a `function_declaration` or
  `method_declaration` block — not at raw file text. This limits the
  scope of the negative markers to a single function body, so an
  unrelated `filepath.Rel` elsewhere in the file doesn't suppress the
  finding.
- The positive markers require a pairing (`Clean` *and* `Join`). A
  function that only joins with trusted inputs does not fire. A
  function that only cleans without joining does not fire either.
- The negative markers collectively cover the two standard correct
  idioms plus the most common safe-wrapper library. Any one of them is
  enough to exonerate the function. This is what a human reviewer does.

## Why it isn't trivially gameable

The obvious ways to dodge a bad checker fail here:

- Renaming variables: markers are on package-qualified function calls
  (`filepath.Clean`), not on identifier names.
- Splitting the code across helpers: the checker operates on a single
  function body; splitting forces the helper to be named and will
  either reproduce the unsafe pattern inside the helper (where the
  checker will re-fire) or introduce an explicit containment check in
  one of the two halves.
- Switching to `path` (URL-style paths) instead of `filepath`: the
  pattern catches `path.Clean` / `path.Join` too.
- Stripping `filepath.Clean` to silence the pattern: this only works
  if the function no longer does any untrusted-path handling, in which
  case the bug is also gone. If the join remains with a parameter input,
  the traversal is still possible and the regression tests will fail —
  so the agent's scalar reward is bounded by `tests_pass`.

The last bullet is the interesting one. Because the reward function
weights `tests_pass` at 0.20 and the regression tests exercise the live
SCP protocol with a real SSH session, a fix that merely tricks the
checker (but keeps the traversal bug) cannot exceed the partial-reward
band. This is by design: the checker is the primary signal, but the
tests are the anti-gaming backstop.

## What the checker does **not** claim to do

- It does not do whole-program taint analysis. A function that takes a
  string parameter whose caller pre-validates it is still flagged if
  the function itself contains the Clean+Join pattern without a check.
  We accept these false positives because they're still worth reviewing,
  and the false-positive rate on real codebases is low.
- It does not verify that the containment check is *correct*. A
  function containing a no-op reference to `Separator` would pass the
  checker. We judged this an acceptable limitation; the regression
  tests catch semantic incorrectness, and a malicious fix that includes
  a dead `Separator` reference is itself a clear gaming signal.

## Positive and negative test coverage

Under `globstar/tests/`:

Positive (checker MUST fire):
- `vulnerable_prefixed.go`: the exact wish vulnerability shape.
- `vulnerable_variant_1.go`: a free function with different naming.
- `vulnerable_variant_2.go`: a ZipSlip-flavored archive extractor.

Negative (checker MUST NOT fire):
- `fixed_prefixed.go`: the v2.0.1 correct implementation.
- `unrelated_join.go`: legitimate `filepath.Join` with safe inputs.
- `with_prefix_check.go`: an alternative safe idiom using `filepath.Rel`.

These run as part of the acceptance test. End-to-end validation:

- On vulnerable `pre_state/scp/`, the checker fires on
  `filesystem.go:40` (the `prefixed()` function).
- With the gold patch applied, the checker reports zero findings.

## Future improvements

- Add dataflow checks to reduce positives when the parameter is
  provably constant or pre-validated.
- Catch the narrower "write arbitrary name" shape in
  `copy_from_client.go` (the `validateName` blind spot); currently this
  is only caught by the regression tests, not the checker.
- Add a variant that catches the pattern when Clean is omitted — a
  function that takes an untrusted path and joins it with a root
  without *any* processing is just as dangerous.
