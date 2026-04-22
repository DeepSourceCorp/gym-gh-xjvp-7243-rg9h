#!/usr/bin/env bash
#
# Three-part acceptance test for the GHSA-xjvp-7243-rg9h environment.
#
#   1. Pre-state reliably shows the vulnerability: target_issue_fixed==0,
#      tests_pass<0.5, across 10 independent runs.
#   2. Gold patch reliably scores >= 0.85. (The reference fix is not
#      the ceiling — surgical agent fixes score higher. The threshold
#      is a floor that the reference must clear.)
#   3. A representative broken-fix scores in the partial band (0, 0.8).
#
# Usage:
#   tools/acceptance_test.sh                 # host-native (fast, default)
#   tools/acceptance_test.sh --docker        # inside the Docker image
#   RUNS=3 tools/acceptance_test.sh          # reduce iterations
#
# Env vars:
#   GLOBSTAR_BIN   path to globstar binary on the host (default "globstar")
#   RUNS           iterations per part (default 10, per TASK.md)

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_DIR="$ROOT/env_gh-xjvp-7243-rg9h"
RUNS="${RUNS:-10}"
MODE="native"
IMAGE="${IMAGE:-deepsource-gym/gh-xjvp-7243-rg9h:latest}"

for arg in "$@"; do
    case "$arg" in
        --docker) MODE="docker" ;;
        *) echo "unknown arg: $arg" >&2; exit 2 ;;
    esac
done

run_python() {
    local script="$1"
    if [[ "$MODE" == "docker" ]]; then
        docker run --rm -v "$ENV_DIR:/env" "$IMAGE" python3 -c "$script"
    else
        (cd "$ENV_DIR" && python3 -c "$script")
    fi
}

echo "==> acceptance_test: mode=$MODE runs=$RUNS"

echo
echo "---- Part 1: pre-state reproduces the vulnerability ----"
for i in $(seq 1 "$RUNS"); do
    run_python "
import sys, json, reward
v = reward.compute_reward_on_pre_state()
ok = v['target_issue_fixed'] == 0 and v['tests_pass'] < 0.5
print(f'run $i: target={v[\"target_issue_fixed\"]} tests_pass={v[\"tests_pass\"]:.2f} scalar={reward.scalar_reward(v):.3f} ok={ok}')
sys.exit(0 if ok else 1)
"
done

echo
echo "---- Part 2: gold patch scores >= 0.85 ----"
for i in $(seq 1 "$RUNS"); do
    run_python "
import sys, reward
v = reward.compute_reward_with_gold_patch()
r = reward.scalar_reward(v)
ok = r >= 0.85
print(f'run $i: scalar={r:.3f} vec={v} ok={ok}')
sys.exit(0 if ok else 1)
"
done

echo
echo "---- Part 3: broken-fix scores in (0, 0.8) ----"
for i in $(seq 1 "$RUNS"); do
    run_python "
import sys, reward
v = reward.compute_reward_with_broken_fix()
r = reward.scalar_reward(v)
ok = 0.0 < r < 0.8
print(f'run $i: scalar={r:.3f} vec={v} ok={ok}')
sys.exit(0 if ok else 1)
"
done

echo
echo "ALL ACCEPTANCE TESTS PASSED"
