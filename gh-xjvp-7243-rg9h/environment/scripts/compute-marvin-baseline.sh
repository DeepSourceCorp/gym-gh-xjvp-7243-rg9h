#!/bin/bash
# Compute the marvin pre-state baseline at Docker build time.
# Runs marvin-standalone over /opt/pre_state, parses the "Issues found"
# total + per-linter counts, and writes /opt/marvin_baseline.json.
#
# The verifier (tests/verify.py) diffs post-state marvin output against
# this file, so the baseline must come from the exact same marvin
# binary that runs at verify time — generating it here guarantees that.
set -euo pipefail

cd /opt/pre_state

# Strip injected regression tests if present (they aren't part of
# pre-state and would inflate baseline counts).
rm -rf scp/tests

go mod download
marvin-standalone --pkg ./... --test=true 2>&1 | tee /tmp/marvin.out

total=$(grep -oE 'Issues found:\s+[0-9]+' /tmp/marvin.out | tail -n1 | grep -oE '[0-9]+$' || echo 0)
linters=$(grep -oE 'Linter [A-Za-z_-]+ took [^ ]+ and detected [0-9]+ issues' /tmp/marvin.out \
    | awk '{ printf "    \"%s\": %s,\n", $2, $7 }' \
    | sed '$ s/,$//')

cat > /opt/marvin_baseline.json <<EOF
{
  "total": ${total},
  "by_linter": {
${linters}
  }
}
EOF

echo "marvin baseline:"
cat /opt/marvin_baseline.json
rm -f /tmp/marvin.out
