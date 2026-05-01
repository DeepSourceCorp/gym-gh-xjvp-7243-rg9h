#!/usr/bin/env bash
#
# Build the marvin-standalone + staticcheck linux/arm64 binaries from
# source and stage them under gh-xjvp-7243-rg9h/environment/bin/, ready
# for harbor's docker build.
#
# Why arm64: the harbor sandbox runs as a native linux/arm64 container
# on Apple Silicon Macs (no Rosetta). On x86 hosts, override with:
#   GOARCH=amd64 tools/build-marvin.sh
#
# Prerequisites:
#   - marvin-go source checked out at ../marvin-go (a sibling of this repo)
#   - Go 1.25+ on the host
#   - Network access to the DeepSourceCorp private Go modules — i.e.
#     `git config --get url."git@github.com:".insteadOf` should resolve,
#     or your GOPRIVATE/GIT credentials are otherwise wired up.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/gh-xjvp-7243-rg9h/environment/bin"
MARVIN_SRC="${MARVIN_SRC:-$ROOT/../marvin-go}"
GOOS="${GOOS:-linux}"
GOARCH="${GOARCH:-arm64}"

[[ -d "$MARVIN_SRC" ]] || {
    echo "marvin-go source not found at $MARVIN_SRC" >&2
    echo "Set MARVIN_SRC=/path/to/marvin-go and re-run." >&2
    exit 1
}

mkdir -p "$DEST"

echo "==> building marvin-standalone for ${GOOS}/${GOARCH}"
(
    cd "$MARVIN_SRC"
    GOPRIVATE='github.com/DeepSourceCorp/*' \
    GOOS="$GOOS" GOARCH="$GOARCH" \
        go build -o "$DEST/marvin-standalone" ./cmd/standalone
)

echo "==> building staticcheck for ${GOOS}/${GOARCH}"
SC_TMP="$(mktemp -d)"
trap 'rm -rf "$SC_TMP"' EXIT
(
    cd "$SC_TMP"
    cat > go.mod <<EOF
module sc-build
go 1.25
require honnef.co/go/tools v0.6.1
EOF
    cat > main.go <<'EOF'
package main
import _ "honnef.co/go/tools/cmd/staticcheck"
func main() {}
EOF
    go mod tidy >/dev/null 2>&1
    GOOS="$GOOS" GOARCH="$GOARCH" \
        go build -o "$DEST/staticcheck" honnef.co/go/tools/cmd/staticcheck
)

chmod +x "$DEST/marvin-standalone" "$DEST/staticcheck"
echo "==> done. Binaries staged under $DEST:"
ls -la "$DEST"
