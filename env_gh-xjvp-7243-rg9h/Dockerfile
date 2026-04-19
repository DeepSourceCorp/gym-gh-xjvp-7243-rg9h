# Reproducible build for the GHSA-xjvp-7243-rg9h RL environment.
#
# Builds:
#   - Go toolchain (matching the wish repo's go.mod)
#   - Globstar v0.7.2 built from source (the goreleaser workflow isn't
#     attaching Linux binaries to the release yet, so we compile from
#     the tagged commit for determinism)
#   - Python 3 for the reward orchestrator
#
# Runtime layout inside /env:
#   /env/pre_state        vulnerable wish repo snapshot
#   /env/globstar         target + baseline checkers (canonical copies)
#   /env/tests            regression tests (copied into scp/tests/ by reward.py)
#   /env/gold_patch.diff  reference fix, held out from the agent
#   /env/reward.py
#   /env/harness.py
#   /env/spec.json

FROM golang:1.25-bookworm AS globstar-builder

ARG GLOBSTAR_VERSION=v0.7.2
RUN apt-get update && apt-get install -y --no-install-recommends git make \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git clone --depth=1 --branch=${GLOBSTAR_VERSION} \
    https://github.com/DeepSourceCorp/globstar globstar
WORKDIR /build/globstar
RUN make generate-registry
RUN CGO_ENABLED=1 go build \
        -ldflags "-X 'globstar.dev/pkg/cli.version=${GLOBSTAR_VERSION}'" \
        -o /usr/local/bin/globstar ./cmd/globstar \
    && globstar --version

# --- Runtime image ----------------------------------------------------------
FROM golang:1.25-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pip git diffutils \
    && rm -rf /var/lib/apt/lists/*

COPY --from=globstar-builder /usr/local/bin/globstar /usr/local/bin/globstar

WORKDIR /env
COPY pre_state/      /env/pre_state/
COPY globstar/       /env/globstar/
COPY tests/          /env/tests/
COPY gold_patch.diff /env/gold_patch.diff
COPY reward.py       /env/reward.py
COPY harness.py      /env/harness.py
COPY spec.json       /env/spec.json
COPY README.md       /env/README.md

# Warm the Go module cache so rollouts start fast.
WORKDIR /env/pre_state
RUN go mod download

WORKDIR /env
ENV PYTHONUNBUFFERED=1 \
    GLOBSTAR_BIN=/usr/local/bin/globstar

CMD ["python3", "/env/harness.py"]
