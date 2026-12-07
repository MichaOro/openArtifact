# tools

Development tooling, standard library only.

- `check_quarantine.py` — checks `quarantine.json` (unused code that waits 14 days before it is
  removed; an empty `entries` list passes); run weekly by `.github/workflows/quarantine.yml`. The rule for contributors is in
  [CONTRIBUTING](../.github/CONTRIBUTING.md#unused-code-quarantine).

- `check_adr_links.py` — checks the ADRs in `docs/architecture/adr`: a relation (`Amends`, `Amended by`, `Supersedes`, `Superseded by`)
  that stands on one side only, a relation to an ADR that does not exist, a status other than Proposed, Accepted, Superseded or Deprecated,
  and an `Update` section whose heading has no valid date; reads only; run by the `static` job in `.github/workflows/ci.yml` (so also by
  the nightly full run). A relation that cannot be decided from the files is named with its reason in `UNCHECKED` in the tool.
  `python tools/check_adr_links.py [--dir DIR]`.

- `check_links.py` — checks the relative links and `#anchors` of every tracked Markdown file (GitHub's
  heading slugs; code blocks and external URLs are skipped); run by the `static` job in
  `.github/workflows/ci.yml`. `python tools/check_links.py [files...]`.
- `slot_reference.py` — writes the slot reference `docs/reference/slots.md` from the registration of distribution 0
  (`Registry.describe(adaptation=True)`: every slot with its owner, whether it is arrangeable, its description and the built-in
  contributions with order and adapt level); `--check` compares the file with the registration and exits with 1 when it differs.
  `tests/test_slot_reference.py` runs the same comparison. `python tools/slot_reference.py [--check]`.
- `node_reference.py` — writes the reference of a node kind (settings table, ports, result) into the handbook pages from the
  node registry the application builds from its manifests; a page marks a region with `<!-- node-reference: KIND -->` ...
  `<!-- /node-reference -->` (a part after the kind, such as `github settings-conditional`, places one part of a long block under its own heading); `--check` names the page and kind that differs (or an unknown kind, or a block with a heading
  line; the words a page does not use are left to `tests/test_handbook_pages.py`); `--print KIND` prints one block; `--list` the kinds. `tests/test_node_reference.py` runs the same comparison.
  `python tools/node_reference.py [--check | --print KIND | --list]`.
- `smoke_compose.sh IMAGE` — starts `deploy/docker-compose.yml` as shipped (the application and the runner with the Docker
  socket) with the image, a throw-away token and key, runs an Execute Command node with a secret through the API and checks the
  sandbox's boundaries (`smoke_compose_job.py`); refuses to run when `deploy/.env` exists, removes all it made. Used by CI.
- `smoke_container.sh IMAGE` — starts a built image the way `deploy/docker-compose.yml` runs it (read-only root,
  tmpfs `/tmp`, no capabilities, `no-new-privileges`, a throw-away token and key on a random local port), imports
  every module, waits for `/health` and expects 401 on `/api/tasks` without and 200 with the token. Run by the
  `docker` job in CI; needs only Docker and curl.
- `shard_tests.py` — the distribution of the test files over the blocks of the CI (`tests/ci_shards.json`): writes it from the measured
  run time of every file (`tests/ci_durations.json`, refreshed with `--junit <dir of the JUnit files of a CI run>`), `--check` proves every test file is in exactly one block, `--select GROUP I/N` lists the files of a block, `--verify`
  compares the test IDs of the blocks with all of them. See the [testing guide](../docs/guides/testing.md#tests-in-blocks).
- `test_blocks.py [--dry-run] [--max-tests N] [--blocks N] [--only I] [--budget-mb N] [--cap-mb N] [--cores 2,3] [--out DIR]` — runs the
  Python tests in as many blocks as their number needs (about 2,000 each), one after the other, every block in a fresh process
  (the memory of a pytest process grows with the tests it ran), prints the peak memory of each block, fails when one is over
  the budget (default 1,536 MB), optionally caps each block with `systemd-run --scope`, and puts the coverage together at the
  end. `--dry-run` only prints the plan and the commands. See [memory: blocks in fresh processes](../docs/guides/testing.md#memory-blocks-in-fresh-processes).
- `test_redundancy.py [--top N] [--min-statements N] [--tests DIR]` — a list only (card #443): the parametrized groups with the most cases, suspected
  duplicates (same body, same long assertion in two files, repeated case) and tests without an assertion, read from the source; changes nothing.
  See [time limits and slow tests](../docs/guides/testing.md#time-limits-and-slow-tests).
- `test_changed.py [--base REF] [--explain | --full] [--no-types] [--narrow] [--no-browser] [--cores 2,3]` — the quick run (card #440): from the files changed against
  a base (committed, staged, unstaged, new) it chooses the Python, browser and JavaScript tests that belong to them (the functions touched,
  looked up in `tests/coverage_map.json`; imports, names, pages of web files), says at the start what it chose and why, runs them with ruff,
  mypy, translations, links and quarantine, and says at the end what it did not check. A central file or a file without connection widens
  the choice up to all tests (`--narrow` is the opt-in that does not do this for functions that most tests run). `--evaluate REV...` measures the choice on past commits. See the
  [quick run](../docs/guides/testing.md#quick-run); it replaces no full run.
- `test_map.py --build [--cores 2,3]` — writes `tests/coverage_map.json` (which test file runs which function of the source): each Python
  test file once under coverage, line level reduced to functions, imports not counted. Takes hours; resumable (`--work DIR`).
  `--assemble` writes the file from an earlier run, `--stats` shows its age and size.
- `tier_tests.py` — the ranking of the tests by importance (`tests/ci_tiers.json`): `core` (every pull request and push, the default) and
  `extended` (the full run only: nightly and release). `--check [--strict]` proves every test file has one tier (the job "Plan of the test
  blocks" runs it); the distribution, `--tier T` (the files), `--marker G` (the `-m` expression), `--select T GROUP I/N` (block I of N of a tier;
  `full` is the blocks of the whole), `--matrix T` (the blocks of a tier for the matrices of the workflow: core has about 500 tests in each), `--plan` (the blocks of a tier) and `--verify` (core + extended are exactly all test IDs). The CI selects its
  files and markers with it. See [Tiers](../docs/guides/testing.md#tiers).
- `diff_coverage.py --base REF [--coverage coverage.json] [--fail-under N]` — the coverage of the lines a change added or changed (`git diff -U0` against the
  report of `coverage json`): a summary, one annotation, by default only a report (`--fail-under 0`). A pull request has no global coverage bar; see
  [Coverage and the nightly run](../docs/guides/testing.md#coverage-and-the-nightly-run).
- `nightly_plan.py plan | report` — which branches the nightly full run (`.github/workflows/full.yml`) tests and the report of the night: `main` plus the other
  branches with a commit since their last completed full run (no bot or agent branches, at most 5, newest first), read from the history of the workflow
  with `gh api` (GET only). See [Nightly full run](../docs/guides/CI-CD.md#nightly-full-run).
- `ci_trigger.py` — used by `ci.yml`: a push to a branch with an open pull request does not run the CI twice (any failure means "run").
- `test_audit.sh [--fast | --ci] [--tier core|extended|full] [--shard I/N | --changed [BASE] [--no-types]] [DIR]` — runs every check and test section in turn (ruff, mypy, links, i18n, quarantine,
  JavaScript, Python under coverage, browser tests) and writes a report with start, end, duration and exit code per
  section, plus one log per section, to DIR (default: a new temporary directory; nothing goes into the repository).
  `--fast` runs the Python tests in parallel without coverage. `--ci` runs Python and browser tests one after the other on two cores (`taskset`), the browser tests with `--tracing retain-on-failure` (traces in DIR/traces), as the workflow does. `--tier core|extended|full` runs only the tests of a tier (no global coverage bar for a part; default: all tests, unchanged). `--shard I/N` runs block I of N of the Python and browser tests (and the rule tests of the gate) as the CI does. `--changed [BASE]` is the quick run as a report: the choice of `test_changed.py` at the top of `audit.md`, the chosen tests only, what was not checked at the end. Exit code 1 if any section failed.

An entry's `usage` is a regular expression that matches calls, not the definition. The script reads
the tracked `.py`, `.js`, `.html`, `.css`, `.toml`, `.yml` and `.sh` files (`git ls-files`; a file walk
outside a git checkout). Test files count as usage unless the entry lists them in `ignore`, an optional
array of path globs (for example `"tests/*"`) that are not searched for that entry, so code
that only tests call can be quarantined. An entry whose `symbol` no longer occurs in its `file` is
reported as stale.

    python tools/check_quarantine.py [--today YYYY-MM-DD]
