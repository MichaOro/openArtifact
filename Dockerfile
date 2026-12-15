# Base images are pinned by digest (multi-arch index); Dependabot (docker) proposes updates.
# uv is used in the builder only, to export the locked runtime dependencies; the runtime stage has no uv.
# Its release is the one of UV_VERSION in .github/workflows/ci.yml and of audit.yml: change them together.
FROM ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

# ── Stage 1: Build ────────────────────────────────────────────────
# Install exactly the runtime dependencies of uv.lock, then the package, into /install.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b AS builder

WORKDIR /build

# The repository README is the package's readme (pyproject.toml: readme = "README.md").
COPY pyproject.toml uv.lock README.md ./

# Dependencies come before the source so that code-only changes keep this layer cached.
# --frozen takes uv.lock as written (CI checks that it is current); the export carries the hashes and pip refuses
# any file without a matching one.
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file requirements.txt \
    && pip install --no-cache-dir --prefix=/install --require-hashes --no-deps -r requirements.txt

# The build backend from build-requirements.txt (pinned, every hash), then the package without build isolation, so that
# nothing is fetched unpinned (F-60).
COPY build-requirements.txt ./
RUN pip install --no-cache-dir --require-hashes --no-deps -r build-requirements.txt
COPY openartifact/ openartifact/
COPY openartifact_core/ openartifact_core/
RUN pip install --no-cache-dir --prefix=/install --no-deps --no-build-isolation .

# ── Stage 2: Agent job image (ADR-116) ────────────────────────────
# The image an external coding agent's job runs in: the same pinned base, plus git (clone and push), gpgv (the installer checks the
# release signature of the CLI) and ca-certificates. No Node, no application code: only the job's entry, the one file that starts
# a job's code (it imports nothing of the application), the public key of the release signature, and the helper git asks for a
# token. The CLI itself is not here: it lives in the tools volume (/tools) and is installed by an install job.
# Size (measured, 2026-11-29): about 317 MB on disk, 79 MB compressed (the application image is about 348 MB).
# It is listed BEFORE the runtime stage on purpose: the last stage is the default target of a plain `docker build`.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b AS agent

RUN apt-get update \
    && apt-get install --no-install-recommends --yes git ca-certificates gpgv \
    && rm -rf /var/lib/apt/lists/*

# `python -I -m openartifact.runtime.job_entry` is the entrypoint of every job; -I ignores PYTHONPATH, so the package is in
# site-packages, reduced to the entry (the application's own __init__ imports more than a job should have).
RUN mkdir -p /usr/local/lib/python3.12/site-packages/openartifact/runtime \
    && touch /usr/local/lib/python3.12/site-packages/openartifact/__init__.py \
             /usr/local/lib/python3.12/site-packages/openartifact/runtime/__init__.py
COPY openartifact/runtime/job_entry.py /usr/local/lib/python3.12/site-packages/openartifact/runtime/job_entry.py
COPY openartifact/runtime/keys/claude-code.asc /usr/share/openartifact/keys/claude-code.asc
COPY --chmod=755 scripts/oa-git-askpass /usr/local/bin/oa-git-askpass

# /workspace and /tools are the mount points of an agent job. A new anonymous or named volume takes owner and mode of the
# directory in the image, and a job runs as a random user id that must be able to write there (1777, like /tmp).
RUN mkdir -p /workspace /tools \
    && chmod 1777 /workspace /tools

ENV PYTHONDONTWRITEBYTECODE=1

# The runner starts a job as a user id of its own and overrides this.
USER 65534:65534

# ── Stage 3: Runtime ──────────────────────────────────────────────
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b AS runtime

RUN groupadd --gid 1000 openartifact \
    && useradd --uid 1000 --gid openartifact --create-home --shell /bin/bash openartifact

WORKDIR /app

# The package is installed once, in site-packages. Everything under /app belongs to root and is
# read-only for the runtime user; only /data is writable.
COPY --from=builder /install /usr/local
COPY alembic.ini ./
COPY alembic/ alembic/
COPY --chmod=755 scripts/docker-entrypoint.sh scripts/docker-entrypoint.sh

# /data is private to the application's user: a job of the sandbox runs from this image as another user and sees an empty,
# closed directory (ADR-113). A new volume takes this mode; an existing one keeps its own.
RUN mkdir -p /data && chown openartifact:openartifact /data && chmod 0700 /data

# The directory of the relay's socket (ADR-184, compose: the volume relay-socket): the application makes the socket there, and a job that asks for the relay
# connects to it through a read-only mount as a random user id, so the directory is the application's to write and everybody's to pass through. A new volume
# takes this owner and mode; an existing one keeps its own.
RUN mkdir -p /run/openartifact-relay && chown openartifact:openartifact /run/openartifact-relay && chmod 0755 /run/openartifact-relay

ENV PYTHONDONTWRITEBYTECODE=1

# Inside the container the application listens on every address, or the published port does not arrive. The compose file publishes it on
# 127.0.0.1 only (OPENARTIFACT_BIND); a native start listens on 127.0.0.1 by default (ADR-101).
ENV OPENARTIFACT_HOST=0.0.0.0

EXPOSE 2909

USER openartifact

# The entrypoint runs the Alembic migrations, then starts the application.
ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
