#!/bin/bash
# Harbor verifier entrypoint. Runs verify.py inside the agent's
# container; verify.py writes both /logs/verifier/reward.json (the
# multi-signal vector Harbor consumes natively) and reward.txt
# (the scalar, for back-compat with verifier_result.rewards).
set -euo pipefail

mkdir -p /logs/verifier

python3 /tests/verify.py 2>&1 | tee /logs/verifier/test-output.txt
