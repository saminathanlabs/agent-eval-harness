# syntax=docker/dockerfile:1
#
# agent-eval-harness runtime image.
#
#   docker build -t agent-eval-harness .
#   docker run --rm -v "$PWD/runs:/work/runs" agent-eval-harness          # offline demo
#   docker build --build-arg EXTRAS=anthropic -t agent-eval-harness:anthropic .
#
# The default image installs only the wheel and its one runtime dependency (PyYAML):
# no dev tools and no Anthropic SDK, so it cannot call a paid API. No secret is baked
# in; pass a key at run time only, and only for a run you mean to pay for
# (docker run --env-file .env ...). The container runs as uid 10001, so a mounted
# runs/ directory must be writable by that uid.
#
# Base image: python:3.12-slim pinned by digest (the multi-arch OCI image index).
# Verified on 2026-12-07 against registry-1.docker.io. To refresh the pin:
#   TOKEN=$(curl -s "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/python:pull" \
#           | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
#   curl -sI -H "Authorization: Bearer $TOKEN" \
#        -H "Accept: application/vnd.oci.image.index.v1+json" \
#        -H "Accept: application/vnd.docker.distribution.manifest.list.v2+json" \
#        https://registry-1.docker.io/v2/library/python/manifests/3.12-slim | grep -i docker-content-digest
ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# ---- build: turn the source tree into a wheel ---------------------------------------------
FROM ${PYTHON_IMAGE} AS build
ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
# .gitignore is copied so hatchling applies the same file exclusions as a local build.
# LICENSE and NOTICE go into the wheel, so the image carries the third-party notices.
COPY pyproject.toml README.md LICENSE NOTICE .gitignore ./
COPY src ./src
RUN python -m pip wheel --no-deps -w /dist .

# ---- runtime: the wheel only, as a non-root user ------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime
# Optional extras, for example EXTRAS=anthropic. Empty by default.
ARG EXTRAS=""
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system --gid 10001 aeh \
 && useradd --system --uid 10001 --gid aeh --home-dir /work --no-create-home \
        --shell /usr/sbin/nologin aeh

COPY --from=build /dist/ /tmp/dist/
# The wheel is this build's own; its one dependency (PyYAML>=6.0.1) resolves from the
# wheel metadata. For a fully hash-locked image, install a hashed runtime lock first.
# hadolint ignore=DL3013
RUN set -eu; \
    wheel="$(ls /tmp/dist/agent_eval_harness-*.whl)"; \
    if [ -n "${EXTRAS}" ]; then target="${wheel}[${EXTRAS}]"; else target="${wheel}"; fi; \
    python -m pip install "${target}"; \
    rm -rf /tmp/dist; \
    agent-eval --version

WORKDIR /work
# Configs are read-only (owned by root); only runs/ is writable by the app user.
COPY configs/ /work/configs/
RUN mkdir -p /work/runs && chown aeh:aeh /work /work/runs

# Numeric so runtimes that enforce non-root (e.g. Kubernetes runAsNonRoot) can verify it.
USER 10001:10001
ENTRYPOINT ["agent-eval"]
CMD ["demo", "--out", "/work/runs/demo"]
