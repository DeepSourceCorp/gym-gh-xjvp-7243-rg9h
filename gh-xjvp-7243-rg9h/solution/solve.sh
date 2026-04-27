#!/bin/bash
# Oracle solution: apply the upstream v2.0.1 reference fix.
# Harbor uploads the entire solution/ directory to /solution at run time,
# so /solution/gold_patch.diff is available alongside this script.
set -euo pipefail

cd /app
git apply /solution/gold_patch.diff

echo "applied gold patch ($(wc -l < /solution/gold_patch.diff) lines)"
git diff --stat HEAD
