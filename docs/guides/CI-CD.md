# CI/CD & Release Guide

This guide documents the automated CI/CD pipeline, Docker build process, and release procedure for OpenArtifact.

## Overview

```
Developer → PR → CI (gate: static, lint, typecheck, rule tests, plan → Python blocks and browser blocks beside each other → coverage put together; docker after the gate) → main → docker smoke test
Merge to main → release-please keeps a release PR open (version + CHANGELOG.md from the commit messages)
Maintainer → merges the release PR → tag vX.Y.Z → Release (image on GHCR, GitHub Release)
```

All checks run automatically. No manual intervention is required for development builds.

The CI always runs everything (in blocks). Locally, `tools/test_changed.py` runs only the tests of the changed files for quick feedback; it is no part of
the CI and no replacement for it (see the [quick run](testing.md#quick-run)).

## CI Pipeline

### Triggers

| Event | Branch | Action |
|-------|--------|--------|
| PR to main | `main` | CI (the gate, then the Python and browser tests in blocks) and the PR image build |
| Push to main | `main` | CI + Docker build + container smoke test |
| Push to main | `main` | Release Please: opens or updates the release PR; after its merge calls the Release workflow |
| Version tag (`v0.1.0`, the `v` is required) | — | Release workflow (a tag pushed by hand) |
| Weekly (Monday), changes to `pyproject.toml` or `uv.lock` | — | Dependency audit and quarantine check |

CI and the PR build are path-filtered: they run only when the change touches one of the paths listed at the
top of `.github/workflows/ci.yml` (the backend, the Dockerfile, `deploy/`, `scripts/`, `tools/`, the
documentation and the workflows themselves). A pull request that touches only other paths (for example
`LICENSE`) is not checked; if you add a new top-level directory with code or documentation, add it to the
filters of `ci.yml` and `pr-build.yml`.

### Stages

Every job that needs the Python dependencies installs them from `uv.lock` (`astral-sh/setup-uv` with the uv
release pinned in `ci.yml`, then `uv sync --frozen --all-extras`) and runs the tools with `uv run --no-sync`,
so CI, a local `uv sync` and the image use the same versions.

1. **The gate** ("Gate (fast checks)", a few minutes at most, the slowest of the five parallel jobs) — five jobs beside each other, and the gate job that is green only when all of
   them are. The heavy jobs below `need` it, so they do not start when it is red.
   - **static** — needs no Python dependencies: JavaScript syntax check of every file under `static/js`, the
     JavaScript unit tests, the relative links of all Markdown files (`python tools/check_links.py`), the quarantine file
     (`python tools/check_quarantine.py`; `quarantine.json` is empty at the moment, so any entry added to it
     starts the 14-day clock), the translations (`python tools/check_i18n.py`) and the commit messages of a pull request.
   - **lint** — `uv lock --check` (fails when `pyproject.toml` changed without `uv lock`), then
     `ruff check .` and `ruff format --check .`
   - **type-check** — `mypy .` (strict mode); no longer waits for `lint`
   - **rules** ("Rule tests (fast)") — the 12 test files of the group `rules` in `tests/ci_shards.json` (node texts, manifests,
     translations, ...), under coverage; they run in no other block
   - **plan** ("Plan of the test blocks") — `tools/shard_tests.py --check` (every test file in exactly one block) and the
     number of blocks for the matrices of the next jobs
2. **test** — the Python tests in **blocks** (job `python-block`, "Python tests, block I/N", four by default, a matrix
   of the numbers in `tests/ci_shards.json`), each with `coverage run --data-file=coverage-data/python-I`,
   `--maxfail=10`, a Postgres service, `fail-fast: false`. The job **"pytest (Python 3.12)"** (the name the ruleset of `main`
   requires, kept) runs after all blocks and the rule tests: `tools/shard_tests.py --verify` (the test IDs of the blocks are
   exactly all test IDs), then `coverage combine` of the data files of this run (fetched with `gh run download`, which is why
   this job has `actions: read`), `coverage report` (**`fail_under = 95` on the combined result**) and `coverage xml`
   (artifact `coverage-report`). See the [testing guide](testing.md#tests-in-blocks).
3. **e2e** — the browser tests in blocks (job `e2e-block`, "Browser tests, block I/N", four by default; `pytest -m e2e` on
   the files of the block, Playwright, headless Chromium, traces of failures uploaded per block). They start beside the Python
   blocks, not after them. The job "Browser tests (Playwright)" is green when the gate and all blocks are.
4. **docker** — needs only the gate. Builds the image and runs `tools/smoke_container.sh` against it (push to main only; the job
   has read-only permissions). The smoke test starts the image **as deployed**: read-only root file system,
   tmpfs `/tmp`, `--cap-drop ALL`, `no-new-privileges`, an API token and a secret key, as the compose file does.
   It first imports every module of the application in a throw-away container, then starts the container
   `openartifact-smoke-<pid>` on a random free port of `127.0.0.1` with a tmpfs `/data`, waits up to 30 seconds
   for `/health` to answer, and checks that `/api/tasks` answers `401` without a token, `200` with the bearer
   token and `401` with a wrong one. The container is removed when the script exits.

**Abort rules and what shows red.** A block stops after 10 red tests (`--maxfail=10`); the blocks do not stop each other
(`fail-fast: false`), so one run shows all red tests; a red gate stops everything heavy. Each test job writes its
`FAILED`/`ERROR` lines into the summary of the run, and a red test is an annotation as soon as its line is printed.
The jobs that stand for a whole group ("pytest (Python 3.12)", "Browser tests (Playwright)", the gate) use `if: always()`
and fail unless every job they need succeeded, so a skipped job is never read as a pass.

**Names of the checks.** The required checks of `main` (`Ruff (lint + format)`, `JavaScript syntax + Markdown links`,
`mypy (strict)`, `pytest (Python 3.12)`, `Docker build, smoke test, sandbox boundaries`) keep their names. New: "Rule tests (fast)",
"Plan of the test blocks", "Gate (fast checks)", "Python tests, block I/N" and "Browser tests, block I/N"; the ruleset may
require "Gate (fast checks)" as well. `release.yml` calls this workflow (`uses: ./.github/workflows/ci.yml`) and gives its
`ci` job `actions: read` for the job that fetches the coverage data (a called workflow cannot have more than its caller gives, so `release-please.yml` grants it to its `release` job too).

**Changing the number of blocks** is one number in `tests/ci_shards.json` (`tools/shard_tests.py --blocks python=5`); the
matrices read it. After a CI run, `tools/shard_tests.py --junit junit/*.xml` (the JUnit artifacts of the blocks) replaces the
estimates with the real times.

### Workflow Files

| File | Purpose |
|------|---------|
| `.github/workflows/ci.yml` | Main CI pipeline (jobs `static`, `lint`, `type-check`, `rules`, `plan`, `gate`, `python-block`, `test`, `e2e-block`, `e2e`, `docker`) |
| `.github/workflows/release.yml` | Version-tagged release (tag push, or called by `release-please.yml` with the tag); refuses a tag that differs from `version.py` |
| `.github/workflows/release-please.yml` | On push to main: the release PR; after its merge calls `release.yml` |
| `.github/workflows/pr-build.yml` | PR preview build (no push, no `packages` permission) |
| `.github/workflows/audit.yml` | `pip-audit` of the locked runtime dependencies (exported from `uv.lock`, as the image installs them); weekly, on dependency changes and by hand |
| `.github/dependabot.yml` | Weekly update pull requests for uv (`uv.lock` and `pyproject.toml` at the root), the Dockerfile base images (tag and digest) and GitHub Actions |
| `.github/workflows/quarantine.yml` | Weekly: fails when quarantined code (`quarantine.json`) has been unused for 14 days, as a reminder to remove it (`tools/check_quarantine.py`, ADR-014 §3.6) |

## Docker Build

### Image Naming

| Repository | URL |
|------------|-----|
| Primary | `ghcr.io/michaoro/openartifact` (the repository name, lower-cased by the workflow) |

### Tagging Scheme

| Trigger | Tags |
|---------|------|
| Version tag `v0.1.0` | `0.1.0`, `0.1.0.<run number>`, `sha-<full commit sha>`, `latest` (there is no `0.1` tag) |
| PR build | `pr-<number>` (not published) |
| Development builds | Not published |

### Build Process

1. **Stage 1 (builder):** `python:3.12-slim` pinned by digest; `uv export --frozen` writes the runtime part of
   `uv.lock` with hashes, `pip install --require-hashes` installs exactly that, then the package itself (uv is
   mounted from the pinned `ghcr.io/astral-sh/uv` image for this step only). The package's build backend
   (`hatchling`, fetched by pip's build isolation) is not pinned; it builds the wheel and is not shipped
2. **Stage 2 (runtime):** the same `python:3.12-slim` digest, copy the installed packages, non-root user; no uv

### Image Labels

| Label | Value |
|-------|-------|
| `org.openartifact.commit` | Git commit SHA |
| `org.openartifact.version` | Semantic version |
| `org.openartifact.released` | Release tag |

## Commit messages

The release number is computed from the commit subjects (Conventional Commits), so every subject has the form
`type(scope)!: text` (the scope and the `!` are optional). The CI job `static` checks the commits of a pull
request (only those, not older history; a wrong subject fails the job): `python tools/check_commit_messages.py --range <base>..<head>`.

| Type | Effect on the version (before 1.0) | In the changelog |
|------|------------------------------------|------------------|
| `feat` | MINOR (0.1.0 → 0.2.0) | Features |
| `fix` | PATCH (0.1.0 → 0.1.1) | Bug Fixes |
| `perf` | PATCH | Performance Improvements |
| `feat!`, `fix!`, any type with `!`, or a `BREAKING CHANGE:` footer | MINOR before 1.0 (MAJOR from 1.0) | Features/Bug Fixes, with the breaking note |
| `docs`, `test`, `refactor`, `style`, `chore`, `build`, `ci`, `revert`, `merge` | none | hidden |

A breaking change is written either with `!` after the type or scope (`feat(api)!: remove the old route`) or
with a footer in the commit body:

```
feat(api): rename the token header

BREAKING CHANGE: clients must send X-Artifact-Token instead of X-Token.
```

The subjects git writes itself (`Merge pull request ...`, `Merge branch ...`, `Revert "..."`, `fixup!`) pass the check.
Merge pull requests with "Squash and merge" or "Rebase" only if the resulting subject has this form; with a merge commit the
subjects of the branch's own commits are read.

## Release Procedure

### The first release (v0.1.0), by hand, once

There is no tag yet and `.release-please-manifest.json` says `0.1.0`. The owner creates the first release by hand
(`version.py` already says 0.1.0), **before** the release-please workflow first runs on main:

```bash
git checkout main
git pull origin main
git tag -a v0.1.0 -m "Release 0.1.0"
git push origin v0.1.0
```

The tag starts `release.yml` (image `0.1.0` on GHCR, GitHub Release). When release-please runs the first time it
finds `v0.1.0` for the manifest version 0.1.0 and considers only the commits after that tag: it opens a release PR
for the next version (for example 0.2.0 when a `feat` is among them, or 0.1.1 for fixes only). Without the tag it would
find no starting point and list the whole history in the first changelog.

### Every later release: merge the release PR

1. Merge work into main as usual, with commit subjects as described in "Commit messages".
2. release-please keeps one pull request, "chore(main): release X.Y.Z", up to date. It changes
   `openartifact/version.py` (the line with the `x-release-please-version` marker), `.release-please-manifest.json`,
   `version.txt` (written by the strategy, not read by anything) and `CHANGELOG.md`.
3. The owner reads the proposed number and changelog and merges that pull request. This is the only manual step.
4. On that push, release-please creates the tag `vX.Y.Z` and the GitHub Release, and `release-please.yml` calls
   `release.yml` with the tag: the full CI and audit run, the image goes to GHCR, the release notes are added.

A tag created with the default `GITHUB_TOKEN` does not start other workflows; that is why `release.yml` is called
directly (`workflow_call`) instead of waiting for the tag push, and why no personal access token is needed. A tag
pushed by hand still starts `release.yml` as before.

To force a particular number, add a commit to main with the footer `Release-As: 0.3.0`.

### Manual release (fallback)

#### 1. Determine the Next Version

Follow [Semantic Versioning](https://semver.org/):

- **MAJOR** — Incompatible API changes
- **MINOR** — New features (backward compatible)
- **PATCH** — Bug fixes

The version is written in one place, `openartifact/version.py`; the package build, `/health`,
`/api/info`, Swagger and the sidebar read it. Change that file in the release commit and keep
`.release-please-manifest.json` equal to it.

For OpenArtifact (pre-1.0), use `0.MINOR.PATCH` for breaking changes as MINOR.

#### 2. Create a Release Tag

```bash
# Ensure main is up to date
git checkout main
git pull origin main

# Create and push a version tag
git tag -a v0.1.0 -m "Release 0.1.0"
git push origin v0.1.0
```

#### 3. CI/CD Workflow Execution

The release workflow runs on a tag push (or when called by release-please):

1. Starts on tags matching `v<major>.<minor>.<patch>` and first checks that the tag (without the `v`) equals
   the version in `openartifact/version.py`; if not, the workflow fails before anything is
   built or published. Set the version there, commit it, then tag that commit.
2. Builds the Docker image
3. Pushes to GHCR with appropriate tags
4. Creates a GitHub Release with auto-generated notes

### Verify the Published Image

```bash
# Pull the image
docker pull ghcr.io/michaoro/openartifact:0.1.0

# Run it
docker run -d \
  --name openartifact \
  -p 2909:2909 \
  -v openartifact-data:/data \
  -e OPENARTIFACT_API_TOKEN="$(openssl rand -hex 32)" \
  -e OPENARTIFACT_SECRET_KEY="$(openssl rand -hex 32)" \
  ghcr.io/michaoro/openartifact:0.1.0

# Check health (the answer carries the version; /api/info needs the token)
curl http://localhost:2909/health
```

This `docker run` is the shortest way to try an image. For anything that stays running use the compose file
(`deploy/docker-compose.yml`), which is the hardened reference: read-only root file system, tmpfs `/tmp`
(Execute Command nodes need a writable `/tmp`), `cap_drop: ALL`, `no-new-privileges`, process and memory limits. Do not
rebuild those flags by hand; see the [operations guide](operations.md).

### Upgrade Instructions

Back up first ([operations guide](operations.md#backup)), then pull the new image. The compose file names
the image `ghcr.io/michaoro/openartifact:${OPENARTIFACT_TAG:-latest}`; set `OPENARTIFACT_TAG` in `deploy/.env` to
pin a version.

```bash
docker compose -f deploy/docker-compose.yml pull
docker compose -f deploy/docker-compose.yml up -d
```

The `/data` volume preserves all persistent data; migrations run when the container starts.

## Required Repository Settings

The following GitHub repository settings must be configured for CI/CD to work:

### Workflow Permissions

**Settings → Actions → General → Workflow permissions:**
- Set to **"Read and write permissions"** (required for GHCR publishing)
- Tick **"Allow GitHub Actions to create and approve pull requests"** (required for the release PR of release-please)

### Package Registry Access

**Settings → Packages:**
- Ensure `packages: write` is granted to Actions (configured in workflow YAML)

### Branch Protection (Recommended)

**Settings → Branches → Add rule for `main`:**
- Require pull request reviews (minimum 1)
- Require status checks to pass (CI)
- Require branches to be up to date before merging

## Troubleshooting

### CI Build Fails — Docker

- Ensure `.dockerignore` excludes `.venv/` and large directories
- Check that `Dockerfile` paths match the repository structure

### CI Fails — Static Checks

- Links: run `python tools/check_links.py` from the repository root; it names the file and the broken
  relative link or anchor.
- Quarantine: `python tools/check_quarantine.py` names the entry that is stale or overdue; remove the code
  and the entry (see [CONTRIBUTING](../../.github/CONTRIBUTING.md)).
- Commit messages: the job names the subjects that do not match `type(scope)!: text`; reword them
  (`git rebase -i`, then force-push the branch) or see "Commit messages" above.
- JavaScript: the job reports the file and line of the syntax error (`node --check <file>` reproduces it).

### CI Fails — Python Tests

- Run locally: `uv sync --all-extras`, then `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest` (from the repository root)
- `uv lock --check` fails: run `uv lock` and commit `uv.lock` with the `pyproject.toml` change
- Check async test setup (pytest-asyncio)

### Docker Build Fails — Dependencies

- The build installs `uv.lock` with `--frozen`: a stale lock is caught by `uv lock --check` in CI; run `uv lock`
- Check that the Python version is 3.12 (`requires-python`)

### Release Fails — GHCR Permissions

- Verify "Read and write permissions" is set in Settings → Actions
- Ensure `GITHUB_TOKEN` has `packages: write` access
- Repository must have "Packages" permission enabled

### Release Fails — Tag and Version Differ

- The workflow compares the tag with `openartifact/version.py`. Delete the tag
  (`git push --delete origin vX.Y.Z`, `git tag -d vX.Y.Z`), fix the version in a commit, tag again.

### Smoke Test Fails

- The script prints the last 40 lines of the container's log when a check fails; the container
  (`openartifact-smoke-<pid>`) is removed on exit, so `docker logs` afterwards finds nothing
- A module that fails to import (a missing runtime dependency) fails the first step
- Migration must succeed before the server starts
- The host port is chosen at random, so a port in use is not the cause
- The container runs read-only with a tmpfs `/tmp`: a change that writes elsewhere than `/data` and `/tmp` fails here first
