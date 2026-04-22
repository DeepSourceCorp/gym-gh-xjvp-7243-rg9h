#!/usr/bin/env bash
#
# Run marvin-go (DeepSource's Go analyzer) on a Go repository and emit a
# JSON benchmark summary to stdout. Raw analyzer output is written to
# <output-dir>/{issues.out,run.log,deps.log}.
#
# Usage:
#   bench.sh <repo-path> [--no-tests] [--output-dir DIR] [--tag TAG]...
#
# Env:
#   MARVIN_BIN  path to marvin-standalone (default: alongside this script)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MARVIN_BIN="${MARVIN_BIN:-$SCRIPT_DIR/marvin-standalone}"

die()   { echo "error: $*" >&2; exit 1; }
usage() { sed -n '2,/^$/p' "$0" | sed 's/^# \?//' >&2; exit 2; }

[[ $# -ge 1 ]] || usage
REPO="$1"; shift

TEST_FLAG="--test=true"
OUT_DIR=""
TAG_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-tests)   TEST_FLAG="--test=false"; shift ;;
        --output-dir) OUT_DIR="$2"; shift 2 ;;
        --tag)        TAG_ARGS+=(--tag "$2"); shift 2 ;;
        -h|--help)    usage ;;
        *) die "unknown arg: $1" ;;
    esac
done
OUT_DIR="${OUT_DIR:-$(mktemp -d -t marvin-run.XXXXXX)}"
mkdir -p "$OUT_DIR"

[[ -x "$MARVIN_BIN" ]] || die "marvin binary not found or not executable: $MARVIN_BIN"
[[ -f "$REPO/go.mod" ]] || die "no go.mod in: $REPO"

REPO_ABS="$(cd "$REPO" && pwd)"

# Resolve deps outside the timed window so network time doesn't pollute the measurement.
(cd "$REPO_ABS" && go mod download) >"$OUT_DIR/deps.log" 2>&1 \
    || die "go mod download failed (see $OUT_DIR/deps.log)"

now() { perl -MTime::HiRes=time -e 'printf "%.6f\n", time'; }

T0=$(now)
set +e
(cd "$REPO_ABS" && "$MARVIN_BIN" --pkg ./... $TEST_FLAG "${TAG_ARGS[@]}") \
    >"$OUT_DIR/issues.out" 2>"$OUT_DIR/run.log"
EXIT=$?
set -e
T1=$(now)

WALL=$(perl -e "printf '%.3f', $T1 - $T0")
ISSUES=$(grep -oE 'Issues found: [0-9]+' "$OUT_DIR/run.log" | tail -n 1 | awk '{print $3}' || true)
ISSUES="${ISSUES:-0}"

# Per-linter timings land on stdout (fmt.Printf in run/runner.go), e.g.:
#   "Linter gosec took 1.704696625s and detected 27 issues"
LINTERS=$(grep -oE 'Linter [A-Za-z_-]+ took [^ ]+ and detected [0-9]+ issues' "$OUT_DIR/issues.out" \
    | awk '{ printf "    {\"name\":\"%s\",\"duration\":\"%s\",\"issues\":%s}\n", $2, $4, $7 }' \
    | paste -sd, - || true)

cat <<EOF
{
  "repo": "$REPO_ABS",
  "output_dir": "$OUT_DIR",
  "exit_code": $EXIT,
  "wall_seconds": $WALL,
  "issues": $ISSUES,
  "linters": [
$LINTERS
  ]
}
EOF
