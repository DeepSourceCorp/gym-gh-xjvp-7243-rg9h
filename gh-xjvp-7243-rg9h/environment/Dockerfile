# Harbor task environment for GHSA-xjvp-7243-rg9h.
#
# Layout inside the running container:
#   /app                  vulnerable wish repo (agent's working directory,
#                         initialized as a git repo for diff baseline).
#   /opt/pre_state        pristine snapshot of /app for the verifier.
#   /opt/checker          Globstar CWE-22 checker.
#   /opt/marvin_baseline.json  cached marvin pre-state breakdown.
#   /usr/local/bin/globstar    Globstar v0.7.2 (built from source for
#                              determinism — Linux release binaries
#                              aren't published yet).

FROM golang:1.25-bookworm AS globstar-builder

ARG GLOBSTAR_VERSION=v0.7.2
RUN apt-get update && apt-get install -y --no-install-recommends git make \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
RUN git clone --depth=1 --branch=${GLOBSTAR_VERSION} \
        https://github.com/DeepSourceCorp/globstar globstar
WORKDIR /build/globstar
RUN make generate-registry \
 && CGO_ENABLED=1 go build \
        -ldflags "-X 'globstar.dev/pkg/cli.version=${GLOBSTAR_VERSION}'" \
        -o /usr/local/bin/globstar ./cmd/globstar \
 && /usr/local/bin/globstar --version

# --- Runtime image ----------------------------------------------------------
FROM golang:1.25-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 git diffutils ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY --from=globstar-builder /usr/local/bin/globstar /usr/local/bin/globstar

# Vulnerable wish repo at /app — this is where the agent works.
WORKDIR /app
COPY pre_state/ /app/

# Initialize a git repo inside /app so the verifier can diff the
# agent's edits against pre-state. The same snapshot is also saved
# verbatim under /opt/pre_state for diffing without invoking git.
RUN git init -q \
 && git config user.email "rl@deepsource-gym.local" \
 && git config user.name "deepsource-gym" \
 && git add -A \
 && git commit -q -m "pre-state @ 72d67e6" \
 && cp -a /app /opt/pre_state \
 && rm -rf /opt/pre_state/.git

# Warm the Go module cache so the first `go build`/`go test` is fast.
RUN go mod download

# The Globstar checker that drives target_issue_fixed lives outside /app
# so the agent can't trivially silence it by deleting it.
COPY --chown=root:root marvin_baseline.json /opt/marvin_baseline.json
COPY --chown=root:root checker/ /opt/checker/

ENV PYTHONUNBUFFERED=1 \
    GLOBSTAR_BIN=/usr/local/bin/globstar \
    GOFLAGS="-mod=mod"
