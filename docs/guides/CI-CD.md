# CI/CD & Release Guide

This guide documents the automated CI/CD pipeline, Docker build process, and release procedure for OpenArtifact.

## Overview

```
Developer → PR (or push to main or develop) → CI, tier core (gate: static, lint, typecheck, rule tests, plan → the core tests in Python blocks and browser blocks beside each other → coverage of the changed lines; docker after the gate)
Every night → Full run (full.yml): main and each branch with a new commit → CI with tier full (core + extended, 95 % coverage bar) → one report
Merge to main → release-please keeps a release PR open (version + CHANGELOG.md from the commit messages)
Maintainer → merges the release PR → tag vX.Y.Z → Release (image on GHCR, GitHub Release)
```

All checks run automatically. No manual intervention is required for development builds.

A pull request and a push to `main` or `develop` run the **tier `core`** (the tests that keep the application usable and safe); the tests ranked `extended`
(appearance, rare paths, slow tests) run in the **full run**: every night (`full.yml`) and before every release (`release.yml`). See
[Tiers in the CI](#tiers-in-the-ci) and [Nightly full run](#nightly-full-run). Locally, `tools/test_changed.py` runs only the tests of the
changed files for quick feedback; it is no part of the CI and no replacement for it (see the [quick run](testing.md#quick-run)).

## CI Pipeline

### Triggers

| Event | Branch | Action |
|-------|--------|--------|
| PR to `main` or `develop` | `main`, `develop` | CI, tier `core` (the gate, then the core tests in Python and browser blocks), and the PR image build |
| Push to `main` or `develop` | `main`, `develop` | CI, tier `core` (each commit of them keeps its result) |
| Push to any other branch | — | nothing: the branch is tested by its pull request and by the nightly full run |
| Every night, 22:17 UTC (23:17 in Germany in winter) | `main` and the branches with a new commit | `full.yml`: CI with tier `full` per branch, one report |
| Run by hand (`workflow_dispatch` of `full.yml`) | a branch or commit of your choice | the same full run for that one ref, whatever the history says |
| Release (tag, or called by `release-please.yml`) | the tagged commit on `main` | CI with tier `full`, then the image |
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
     starts the 14-day clock), the relations, statuses and update dates of the ADRs (`python tools/check_adr_links.py`), the translations (`python tools/check_i18n.py`) and the commit messages of a pull request.
   - **lint** — `uv lock --check` (fails when `pyproject.toml` changed without `uv lock`), then
     `ruff check .` and `ruff format --check .`
   - **type-check** — `mypy .` (strict mode); no longer waits for `lint`
   - **rules** ("Rule tests (fast)") — the 12 test files of the group `rules` in `tests/ci_shards.json` (node texts, manifests,
     translations, ...), under coverage; they run in no other block
   - **plan** ("Plan of the test blocks") — `tools/shard_tests.py --check` (every test file in exactly one block) and the
     number of blocks for the matrices of the next jobs
2. **test** — the Python tests of the tier in **blocks** (job `python-block`, "Python tests, block I/N", a matrix of the numbers that the
   plan job writes with `tools/tier_tests.py --matrix "$TIER"`: the full run has the blocks of `tests/ci_shards.json` (four, about 2,000 tests
   each), the tier `core` as many blocks as it takes for about 500 tests each (`core_block_tests` in `tests/ci_tiers.json`); the files of the tier are
   spread over the blocks by their measured run time, `tools/tier_tests.py --select`), each with `coverage run --data-file=coverage-data/python-I`,
   `--maxfail=10`, a Postgres service, `fail-fast: false`. The job **"pytest (Python 3.12)"** (the name the ruleset of `main`
   requires, kept) runs after all blocks and the rule tests: `tools/tier_tests.py --verify` (core + extended are exactly all test IDs and
   the blocks of each tier are exactly the tier; in the full run `tools/shard_tests.py --verify`, the blocks of the whole), then
   `coverage combine` of the data files of this run (fetched with `gh run download`, which is why this job has `actions: read`).
   **Full run:** `coverage report` with **`fail_under = 95` on the combined result**. **Core (pull request, push):** no global bar
   (`--fail-under=0`) and the coverage of the changed lines instead ([Coverage](#coverage-in-a-pull-request-and-in-the-full-run)).
   The artifact `coverage-report` holds `coverage.xml` and `total.txt`. See the [testing guide](testing.md#tests-in-blocks).
3. **e2e** — the browser tests of the tier in blocks (job `e2e-block`, "Browser tests, block I/N", four in the full run, one in the core run; `pytest -m "e2e and core"` (full: `-m e2e`) on
   the files of the block, Playwright, headless Chromium, traces of failures uploaded per block). They start beside the Python
   blocks, not after them. The job "Browser tests (Playwright)" is green when the gate and all blocks are.
4. **docker** — needs only the gate. Builds the image and runs `tools/smoke_container.sh` against it (the job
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

**Before the gate: "Does this run have to run?"** (job `trigger`, `tools/ci_trigger.py`). `ci.yml` starts on a push only for `main` and `develop`; any other branch is tested by its pull request and by the nightly run. The job is a safety net for a push that has an open pull request: on a push, it asks GitHub (the public
list of open pull requests of the branch, with the token of the run and, when that is refused, without it) whether the branch has an open
pull request; if so, the whole push run is skipped, because the pull request run tests the same commit and is the one the ruleset
requires. Whatever goes wrong (no network, a limit of the API) means "run". A pull request run and a call from another workflow never
step aside, and neither does a push to `main` or `develop`: each of their commits keeps its own result, also while the pull request of
`develop` into `main` is open (a newer push cancels the runs of a pull request). The **concurrency group** (`ci-<event>-<branch>`; one per run for a full run) cancels a run that a newer push of the same branch
or pull request makes stale; the runs of `main` and `develop` are not cancelled (each of their commits keeps its result), and a full run is never cancelled by another.

**Names of the checks.** The required checks of `main` (`Ruff (lint + format)`, `JavaScript syntax + Markdown links`,
`mypy (strict)`, `pytest (Python 3.12)`, `Docker build, smoke test, sandbox boundaries`) keep their names. New: "Rule tests (fast)",
"Plan of the test blocks", "Gate (fast checks)", "Python tests, block I/N" and "Browser tests, block I/N"; the ruleset may
require "Gate (fast checks)" as well. `release.yml` calls this workflow (`uses: ./.github/workflows/ci.yml`) and gives its
`ci` job `actions: read` for the job that fetches the coverage data (a called workflow cannot have more than its caller gives, so `release-please.yml` grants it to its `release` job too).

**Changing the number of blocks** is one number in `tests/ci_shards.json` (`tools/shard_tests.py --blocks python=5`); the
matrices read it. **Refreshing the times:** the blocks are made by the measured run time of each test file, kept in
`tests/ci_durations.json`. After a full run (nightly or release) download its JUnit artifacts (`coverage-data-python-*`,
`coverage-data-rules`, `junit-e2e-*`; names in `ci.yml`) with `gh run download <run id> -D <dir>` and run
`tools/shard_tests.py --junit <dir>`; it writes the durations and the distribution (`tests/ci_shards.json`), and both are committed.
After test files were added or removed, `tools/shard_tests.py` without `--junit` writes the distribution anew from the committed
durations. The CI itself reads only the two files and needs no network. Nothing renews the durations by itself yet.

### Workflow Files

| File | Purpose |
|------|---------|
| `.github/workflows/ci.yml` | Main CI pipeline (jobs `trigger`, `static`, `lint`, `type-check`, `rules`, `plan`, `gate`, `python-block`, `test`, `e2e-block`, `e2e`, `docker`); tier `core` by default, `full` when called (inputs `tier`, `ref`, `suffix`) |
| `.github/workflows/full.yml` | The nightly full run: `plan` (which branches), `run` (ci.yml with tier `full` per branch), `report`; `schedule` and `workflow_dispatch`; read-only |
| `.github/workflows/prune-branches.yml` | After a push to `main`, or by hand (`dry_run`, default true): deletes a branch only when its content is in `main` (`tools/prune_merged_branches.py`, rules in [ADR-187](../architecture/adr/187-develop-is-the-integration-branch-and-the-default-branch.md)); the repository setting that deletes the head branch on merge stays off |
| `.github/workflows/release.yml` | Version-tagged release (tag push, or called by `release-please.yml` with the tag); runs ci.yml with tier `full` first; refuses a tag that differs from `version.py`; builds and scans the image, signs its digest, then publishes the release |
| `.github/workflows/release-please.yml` | On push to main: the release PR and the entry of the new version in the page of releases; after its merge calls `release.yml` |
| `.github/workflows/pr-build.yml` | PR preview build (no push, no `packages` permission) |
| `.github/workflows/audit.yml` | `pip-audit` of the locked runtime dependencies (exported from `uv.lock`, as the image installs them); weekly, on dependency changes and by hand |
| `.github/workflows/codeql.yml` | Code scanning with CodeQL (workflows, JavaScript, Python) for every pull request, every push to `main` or `develop` and weekly; `.github/codeql/codeql-config.yml` leaves out `tests/` and `docs/` |
| `.github/dependabot.yml` | Weekly update pull requests for uv (`uv.lock` and `pyproject.toml` at the root), the Dockerfile base images (tag and digest) and GitHub Actions |
| `.github/workflows/quarantine.yml` | Weekly: fails when quarantined code (`quarantine.json`) has been unused for 14 days, as a reminder to remove it (`tools/check_quarantine.py`, ADR-014 §3.6) |

### Tiers in the CI

`tests/ci_tiers.json` ranks every test file (and, as exceptions, single tests) as `core` or `extended`
([testing guide, Tiers](testing.md#tiers)). The CI chooses by the **tier** `TIER` (`core` unless a caller passes `tier: full`):

| Run | Tier | What runs | Coverage bar |
|---|---|---|---|
| pull request, push | `core` | the gate, the rule tests, the core tests (`-m core` / `-m "e2e and core"`), docker | none; the changed lines are reported |
| nightly (`full.yml`), release (`release.yml`) | `full` | the same jobs with all tests (core + extended) | `fail_under = 95` on the combined result |

**`extended` never runs in a pull request or a push**: the jobs select their files with `tools/tier_tests.py --select core ...` and
pytest with the marker of the tier; there is no label or switch that adds it (the owner's decision). The sandbox tests of the
`docker` job use the marker too. The plan job fails the run when a test file has no tier (`tier_tests.py --check --strict`) or no block.
The full run keeps the blocks of `tests/ci_shards.json` for all files together (more blocks are one number there,
`tools/shard_tests.py --blocks python=6`). The core run has its own number of blocks, one per about 500 tests; the plan job derives it from
the ranking (`tools/tier_tests.py --matrix core`), so adding a core test needs no second list to keep. The files are spread over the blocks
by their measured run time, so the blocks end at about the same time.

**Permissions.** `ci.yml` asks for nothing new: `contents: read` for the workflow and `actions: read` for the one job that downloads the
coverage data of its own run (as before; the caller must grant it: `release.yml` and `release-please.yml` already do, `full.yml` does).
The `trigger` job needs no extra permission (it asks the public API; with the token of the run when that works, without it otherwise).

### Coverage in a pull request and in the full run

The **95 %** (`fail_under` in `pyproject.toml`) is the bar of the **full run**: every test, nightly and before a release. A pull request
runs the core tests only, and **`core` alone does not run every line of the application**: lines that only an `extended` test runs (a rare path, a
display detail) are missed there, so a global bar below 95 % would be arbitrary and one at 95 % would fail for the wrong reason. So a pull request has
**no global bar** (`--fail-under=0`) and instead reports the coverage of **the lines it changed** (`tools/diff_coverage.py`): the changed lines
come from `git diff -U0` against the base, the run lines from `coverage json`; only a line the report holds as a statement counts. The result
is in the summary of the job "pytest (Python 3.12)" (share, the lines no test ran) and as one annotation.

It **only reports at the start**: `DIFF_FAIL_UNDER` (a repository variable: Settings, Secrets and variables, Actions, Variables; default `0` = off)
turns it into a bar without a commit; while it is `0` the step is `continue-on-error`. Set it only after you have looked at the figures of some
pull requests: a line that an extended test runs shows as missed in a pull request and is covered by the nightly run.

### Nightly full run

`.github/workflows/full.yml`, `on: schedule` (**22:17 UTC**, one cron expression; 23:17 in Germany in winter, 00:17 in summer, because schedules know only UTC) and `workflow_dispatch` (input `ref`: one branch or commit,
whatever the history says). **GitHub starts a scheduled run only from the file on the default branch, `develop`
([ADR-187](../architecture/adr/187-develop-is-the-integration-branch-and-the-default-branch.md)): a night runs the workflow and `tools/nightly_plan.py`
as they are on `develop`**, and a change of them counts from the night after its merge into `develop`. `full.yml` calls `ci.yml` by its path,
which GitHub reads from the same commit: **every branch, `main` included, is tested by the jobs of the `ci.yml` of `develop`**, each job on the
files of the branch's own commit. A change of `ci.yml` that needs a file a branch does not have yet (a new tool, a new list) turns that branch
red in the nightly run, `main` until the next release; such a change has to work with the files of `main` too. GitHub also disables scheduled
workflows of a repository with no activity for 60 days.

1. **`plan`** (`tools/nightly_plan.py plan`, a pure function of the branches and the history, tested in `tests/test_nightly_plan.py`)
   - the branches are the remote branches of a full checkout; the history is the jobs of the earlier runs of `full.yml`, read with `gh api`
     (GET only: the list of runs, the jobs of each of the last 30; the token has `actions: read`);
   - **a `gh` call that fails is tried again** (three attempts, 5 s and then 10 s apart), and every failure is printed with what gh wrote to its
     standard error (GitHub's answer), in the log and the summary of the step. What still cannot be read does not stop the plan; it is taken for
     the safe side and named in the plan and in the report ("History not read"): **a run whose jobs cannot be read does not count**, as a cancelled
     run does not (the branches it tested run again), and **without the list of the runs there is no history** (every branch runs, up to the limit).
     Until 2026-12-18 one failed call ended the plan with a traceback that hid GitHub's answer, and no branch was tested that night (run `50201602926`);
   - **`main`** runs when its commit is not the commit of its last **completed** full run (or it has none); **every other branch** the same way, **not**
     the branches of bots (`dependabot/**`, `release-please--*`) and **not** helper branches of agents (`worktree-agent-*`);
   - **at most 5 other branches a night** (repository variable `NIGHTLY_MAX_BRANCHES`), **the newest commit first**; `main` is never cut; the rest is named
     in the report ("2 branches over the limit of 5") and waits for another night;
   - **the same commit as at the last completed full run: skipped, also when that run was red** (the report says "still red since DD.MM.", the date of the
     first run of that commit); **a cancelled or unfinished run does not count**: the branch runs again;
   - the matrix has one entry per chosen branch (name, commit, an artifact suffix); with no entry the `run` job is skipped and the report says so.
2. **`run`**: for each branch one call of `ci.yml` (`uses: ./.github/workflows/ci.yml`, `tier: full`, the commit of the branch as `ref`, the suffix for the
   artifacts), two branches at a time (`max-parallel: 2`; a free plan allows 20 concurrent jobs). The nested jobs are named
   `Full run <branch> @ <commit> / <job>`; **the planner reads exactly this name the next night**, so do not rename the job `run` in `full.yml` without
   changing `JOB_NAME` in `tools/nightly_plan.py` (a test compares them). The 95 % bar is checked per branch on its combined data. The workflow
   reuses `ci.yml` as it is: there is one place for the jobs. A branch that is older than this change lacks `tools/tier_tests.py` and
   `tests/ci_tiers.json` and goes red in its first job until it is rebased onto `main`.
3. **`report`**: one summary a night (also with a red branch) and the artifact `nightly-report` (`report.md`, `plan.json`, 90 days): a line per
   branch with **commit, result, duration, number of red tests, total coverage**, the names of the red tests, what was skipped and why, what is over
   the limit and what was left out as a bot or agent branch. **No issue is opened and nothing is written** (permissions: `contents: read`,
   `actions: read`, in the workflow and in every job; no secret is used).

How it fits the daily work: a push to a branch starts nothing; the pull request shows whether the core is green, and the nightly full run reports
the state of the branches (and every defect in an extended test) the next day (a scheduled run starts hours late, see below). A branch that was red stays quiet until it gets a new commit. A release always runs the full tier first.

### Caches

A run that tests a passed `ref` (the nightly full run, which tests branches) **restores caches and writes none**. In `ci.yml` the
`save-cache` of every `astral-sh/setup-uv` step and the `cache-to` of the two Docker builds are bound to `inputs.ref == ''`: with a
`ref` the uv cache and the layer cache are read, never saved. A pull request, a push to `main` or `develop` and the release pass no `ref` and save
their caches as before. The image that is published is built **without any cache**: the step that pushes it in `release.yml` has neither
`cache-from` nor `cache-to`, so it is built from the tagged commit only. The reason: a scheduled run writes into the cache of the default
branch, and a later run on `main` (a release) restores from it. Code of a branch must not be able to leave anything behind that a release
reads. `pr-build.yml` keeps its layer cache; it runs for pull requests only, and its entries belong to the pull request.

### Code scanning

`codeql.yml` runs CodeQL for three languages, one job each: the workflows (`actions`), the JavaScript (`javascript-typescript`) and the
Python (`python`). It runs for every pull request, for every push to `main` or `develop` and once a week, because a new query can find something in
code that did not change. The queries are the default ones.

The configuration (`.github/codeql/codeql-config.yml`) leaves out `tests/` and `docs/`. Security tests contain the patterns the analysis
looks for (a host name compared as text, a header written by hand, a socket bound for a test), and a finding there says nothing about the
application. The application, the core, the tools and the workflows are analysed.

**A new finding** is handled in one of two ways, never left open:

1. **Fix it**, with a test where one is possible. Do this also when the finding cannot be exploited today but the safety depends on the
   caller: the check moves to the place the finding names.
2. **Dismiss it with a reason** in the code scanning view of GitHub (`false positive`, `used in tests` or `won't fix`, each with a
   comment that says why). A finding is dismissed after it was read, not in bulk.

The bar is not lowered to get a green check: no query is switched off in the configuration, and no path of the application is left out.

### What only the first real run on GitHub can show

These cannot be checked on a machine; look at them at the first scheduled run and the first run by hand (after the merge into `main`):

- **The matrix over reusable workflows:** `strategy.matrix` on a job with `uses:` (supported), that `name:` with `matrix` values is the prefix of
  the nested job names (`Full run main @ 0123456789ab / pytest (Python 3.12)`), and that the jobs API returns them in this form. If the names differ,
  the history reads nothing and **every branch runs every night** (the safe side); fix `JOB_NAME`.
- **The history by `gh api`:** the answers of `actions/workflows/full.yml/runs` and `actions/runs/<id>/jobs` (fields `status`, `conclusion`, `started_at`,
  `completed_at`), and that 30 runs with 100 or more jobs each stay inside the rate limit of the token.
- **The permissions of the cascade:** `full.yml` grants `contents: read` and `actions: read` to the job that calls `ci.yml`; `ci.yml` asks for no more. A
  mismatch is reported by GitHub as an invalid workflow at the start of the run.
- **The artifacts of several calls in one run:** the names carry the suffix of the branch; `gh run download --pattern "coverage-data-*<suffix>"`
  picks the data of one branch only.
- **The concurrency group** of a called workflow (`ci-full-<run id>-<commit>`), that `cancel-in-progress` cancels only stale pull request and push runs, and the behaviour of a push plus a pull request for the same commit (the job `trigger`).
- **Cron and time zone:** `schedule` is always UTC and starts late under load, by hours rather than minutes: from 2026-12-05 to 2026-12-18
  every scheduled run of `full.yml` started between 3 and 18 hours after 22:17 UTC (runs `47474471674` to `50201602926`), so the report of a
  night can come in the afternoon of the next day. A run by hand (`workflow_dispatch`) starts at once.
- **The caches of a run with a `ref`:** that the post step of `Set up uv` logs `save-cache is false. Skipping save cache step.` and the Docker steps export no layer cache in the nightly run, and that a pull request and a push to `main` still save (the cache list of the repository shows the new entries).
- **Code scanning:** that the three jobs `Analyze (<language>)` upload their results (GitHub refuses them while the default setup is on, see the repository settings below), that the check `CodeQL` reports on a pull request, and that findings in `tests/` and `docs/` are closed by GitHub once these paths are no longer analysed.
- **Scan and signature of the image:** the first release shows the table in the job summary of `Release`, a signature next to the image
  (`cosign tree ghcr.io/michaoro/openartifact:<version>`), and that the `cosign verify` command above accepts it. The identity in the
  certificate is the workflow file `release.yml` with the ref that GitHub puts into the token of a called workflow; if the pattern
  does not match, read the identity from `cosign verify` with `--certificate-identity-regexp '.*'` and correct the guide.
- **`DIFF_FAIL_UNDER`:** `vars` in the workflow `env`, and the annotation of the diff coverage in the summary.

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

### Scan and signature of the image

After the push, the job `Release` scans the image **by its digest** with Trivy (`aquasecurity/trivy-action`, pinned to a commit like
every action): critical findings, and high ones for which a fix exists (`ignore-unfixed`); a finding that cannot be fixed does not
count. The table is in the job summary. A known exception is a line in `.trivyignore` at the repository root (CVE id, a comment with
the reason, an expiry date `exp:YYYY-MM-DD`; the header of the file says how). The job `Sign the image` then signs the same digest with
`cosign` keyless: no key is stored anywhere, the signature is bound to the identity token that GitHub gives that job, and the
certificate names `release.yml`. Only that job has `id-token: write`. The job `Publish the release` runs after both.

The image is pushed before it is scanned, so the tags exist on GHCR while the scan runs; once the scan is blocking, what it holds back is the release page, not the tags.
Both steps are set to `continue-on-error` for the first release (a scanner or signing problem must not stop a release that nobody
could test it with); after one clean release the flag is removed and a finding or a failed signature stops the release.

Verify a signature before you run an image (needs [cosign](https://docs.sigstore.dev/cosign/installation/) 2.x or later; use the digest
or the tag of the release):

```bash
cosign verify ghcr.io/michaoro/openartifact:0.1.0 \
  --certificate-identity-regexp '^https://github\.com/MichaOro/openArtifact/\.github/workflows/release\.yml@.+$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Verification fails for an image that was not signed by `release.yml` of this repository. A tag can move, so for a deployment pin the
version (`OPENARTIFACT_TAG=0.1.0` in `deploy/.env`, see [deploy/README.md](../../deploy/README.md)) and check the digest that `cosign verify` prints.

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

## Rules for a pull request

- **One topic per pull request.** A pull request that mixes an owner change, defect fixes and a hardening cannot be read as a whole;
  split it, and let each part stand on its own commits. A refactoring that changes no behaviour goes in a pull request of its own.
- **An independent review before the merge** for every change under `openartifact/engine/`, `.github/` or `deploy/`: the
  engine decides what runs and when, the workflows hold the publishing rights and the deployment files decide what is exposed.
  The review comes from a person other than the author or, for a project with one maintainer, from an automatic review
  (`/code-review`) that is documented in the pull request: its result and what was done about each point stands in the description or in
  a comment. A review that was not run is not replaced by the green checks.
- **The CodeQL result is read before the merge.** The check `CodeQL` and the three `Analyze (...)` jobs are green or each finding is
  fixed or dismissed with a reason (see "Code scanning"); the bar is never lowered to get a green check.
- **A pull request into `main` is merged only after a green full run of its head commit.** A pull request runs the tier `core` only; the
  tests of the tier `extended` run in the full run. So the pull request from `develop` into `main`
  ([ADR-187](../architecture/adr/187-develop-is-the-integration-branch-and-the-default-branch.md)) waits for a full run (tier `full`: core
  and extended) of its head commit, started by hand with `gh workflow run full.yml -f ref=<head branch>`; it is merged only when that run
  is green, and its description names that run.
- **Values that a person controls** (a tag, a branch name, the title of a pull request, an input) never stand in a `run` script as
  `${{ ... }}`. They go through `env:` and are read as a quoted variable; `tests/test_workflows_tiers.py` fails otherwise.
- **One `uv` release** in the `Dockerfile` (the image that ships), `UV_VERSION` of `ci.yml` and the `version` of `setup-uv` in `audit.yml`.
  A Dependabot update of the image fails `tests/test_workflows_tiers.py` until the other two places follow.

These are rules of the project, not settings of the repository; which checks the ruleset of `main` requires is listed under
"Required Repository Settings".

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
   `openartifact/version.py`, `examples/notes-distribution/pyproject.toml` and `docs/handbook/index.md` (in each the line with the
   `x-release-please-version` marker: the version, the version the example distribution requires and the `handbook_version` of the
   cover page of the handbook), `.release-please-manifest.json`,
   `version.txt` (written by the strategy, not read by anything) and `CHANGELOG.md`. A step of `release-please.yml` then adds the
   entry of the new version to the page of releases (`docs/handbook/releases.md`, read by the assistant with `check_updates`) with
   `tools/releases_page.py`: it turns the sections of the changelog into the lists of the page (Features: New, Bug Fixes: Changed,
   fixes with the scope `security`: Security, Performance Improvements: Performance, breaking changes: Update notes) and commits it to
   the release pull request. It adds only the entries the page lacks, so a hand-written entry stays; run it by hand with `--check` to
   see what is missing. `tests/test_releases_page_tool.py` (tier `core`) fails when a version of the changelog has no entry. A push with
   the default token starts no workflow: the checks of the pull request do not run again on that one commit by themselves.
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
`.release-please-manifest.json` equal to it. The example distribution requires that version
(`examples/notes-distribution/pyproject.toml`); the release pull request writes it there too.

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
4. Scans the pushed image and signs its digest (see [Scan and signature of the image](#scan-and-signature-of-the-image))
5. Creates a GitHub Release with auto-generated notes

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

### Code Scanning

**Settings → Code security → Code scanning → CodeQL analysis:**
- The **default setup is off**. The analysis is `codeql.yml` (an advanced setup), because the default setup cannot leave paths out.
  Both cannot be on at the same time: with the default setup on, GitHub refuses the results the workflow uploads.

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
- ADRs: `python tools/check_adr_links.py` names the ADR file and the fault: a relation written on one side only (add the line on the
  other ADR), an ADR that does not exist, an unknown status or an update section without a valid date.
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
