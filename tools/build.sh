#!/usr/bin/env bash
# Build the GHSA-xjvp-7243-rg9h environment's Docker image.
#
# Usage:  tools/build.sh [IMAGE_TAG]
# Image tag defaults to deepsource-gym/gh-xjvp-7243-rg9h:latest.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_DIR="$ROOT/env_gh-xjvp-7243-rg9h"
IMAGE="${1:-deepsource-gym/gh-xjvp-7243-rg9h:latest}"

echo "==> building image: $IMAGE"
docker build -t "$IMAGE" -f "$ENV_DIR/Dockerfile" "$ENV_DIR"
echo "==> done: $IMAGE"
