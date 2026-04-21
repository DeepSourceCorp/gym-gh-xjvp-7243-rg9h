#!/usr/bin/env bash
# Run the 10-model baseline shortlist N times each, in parallel waves.
# Writes results to baselines/runs/baseline_<model>_run<i>.json.
#
# Usage:  tools/baselines_sweep.sh [N]    (default N=3)

set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNS="${1:-3}"
OUT_DIR="$ROOT/baselines/runs"
mkdir -p "$OUT_DIR"

# model_id|agent
MODELS=(
    "claude-opus-4-7|claude"
    "claude-sonnet-4-6|claude"
    "claude-haiku-4-5-20251001|claude"
    "gpt-5.4|openai"
    "gpt-5.4-mini|openai"
    "gpt-5.2-codex|openai"
    "gpt-5.3-codex|openai"
    "gemini-2.5-pro|gemini"
    "gemini-3.1-pro-preview|gemini"
    "gemini-3-flash-preview|gemini"
)

run_one() {
    local model="$1"
    local agent="$2"
    local idx="$3"
    local safe="${model//\//_}"
    local out="$OUT_DIR/baseline_${safe}_run${idx}.json"
    local log="$OUT_DIR/baseline_${safe}_run${idx}.log"
    python3 "$ROOT/tools/run_agent.py" --agent="$agent" --model="$model" --output="$out" \
        > "$log" 2>&1
    local rc=$?
    if [[ $rc -eq 0 ]]; then
        printf '  ok   %-34s run %d\n' "$model" "$idx"
    else
        printf '  FAIL %-34s run %d (exit %d, see %s)\n' "$model" "$idx" "$rc" "$log"
    fi
    return 0
}

for i in $(seq 1 "$RUNS"); do
    echo "==> wave $i / $RUNS"
    pids=()
    for entry in "${MODELS[@]}"; do
        IFS='|' read -r model agent <<< "$entry"
        run_one "$model" "$agent" "$i" &
        pids+=($!)
    done
    # Wait for every rollout in this wave before moving on.
    for pid in "${pids[@]}"; do
        wait "$pid"
    done
done

echo "==> sweep complete: $(ls "$OUT_DIR"/baseline_*_run*.json 2>/dev/null | wc -l | tr -d ' ') result files in $OUT_DIR"
