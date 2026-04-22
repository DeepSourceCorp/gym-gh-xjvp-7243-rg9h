#!/usr/bin/env bash
# Run a list of OpenRouter models N times each, in parallel waves.
#
# Usage:
#   tools/baselines_sweep.sh [N] [models_file]
#
# N defaults to 3. models_file defaults to tools/baseline_models.txt.
# The file is one OpenRouter model ID per line (e.g. "anthropic/claude-haiku-4.5").
# Lines beginning with '#' and blank lines are ignored.
#
# Results land in baselines/runs/baseline_<safe-model-id>_run<i>.json
# plus a log file at baseline_<safe-model-id>_run<i>.log.

set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNS="${1:-3}"
MODELS_FILE="${2:-$ROOT/tools/baseline_models.txt}"
OUT_DIR="$ROOT/baselines/runs"
mkdir -p "$OUT_DIR"

if [[ ! -f "$MODELS_FILE" ]]; then
    echo "models file not found: $MODELS_FILE" >&2
    exit 2
fi

mapfile -t ENTRIES < <(grep -Ev '^\s*(#|$)' "$MODELS_FILE")
echo "==> baselines_sweep: runs=$RUNS  models=${#ENTRIES[@]}  from=$MODELS_FILE"

run_one() {
    local model="$1"
    local reasoning="$2"
    local idx="$3"
    # Replace '/' with '_' so the model ID is filesystem-safe; append
    # "+reasoning" to the suffix so a model with two reasoning settings
    # doesn't overwrite itself.
    local tag="${model//\//_}"
    if [[ -n "$reasoning" ]]; then
        tag="${tag}+${reasoning}"
    fi
    local out="$OUT_DIR/baseline_${tag}_run${idx}.json"
    local log="$OUT_DIR/baseline_${tag}_run${idx}.log"
    python3 "$ROOT/tools/run_agent.py" \
        --model="$model" \
        --reasoning="$reasoning" \
        --output="$out" > "$log" 2>&1
    local rc=$?
    local label="$model"
    [[ -n "$reasoning" ]] && label="$model (r=$reasoning)"
    if [[ $rc -eq 0 ]]; then
        printf '  ok   %-55s run %d\n' "$label" "$idx"
    else
        printf '  FAIL %-55s run %d (exit %d, see %s)\n' "$label" "$idx" "$rc" "$log"
    fi
}

for i in $(seq 1 "$RUNS"); do
    echo "==> wave $i / $RUNS"
    pids=()
    for entry in "${ENTRIES[@]}"; do
        # entry format: MODEL_ID[|REASONING]
        IFS='|' read -r model reasoning <<< "$entry"
        model="${model// /}"
        reasoning="${reasoning// /}"
        run_one "$model" "$reasoning" "$i" &
        pids+=($!)
    done
    for pid in "${pids[@]}"; do
        wait "$pid"
    done
done

echo "==> sweep complete: $(ls "$OUT_DIR"/baseline_*_run*.json 2>/dev/null | wc -l | tr -d ' ') result files in $OUT_DIR"
