# Testing

Automated tests live in `tests/` at the repository root. All commands run from the root after the [development setup](../../README.md#development) (`uv sync --all-extras`, the
versions of `uv.lock` that CI uses; `pip install -e ".[dev]"` works too but is not locked).

| Kind | Location | Run | Size (at the time of writing) |
|------|----------|-----|------|
| Unit and API tests | `tests/test_*.py` | `pytest` | about 7,100 tests (7,086 collected on 2026-12-03) |
| Browser tests (Playwright) | `tests/e2e/` | `pytest -m e2e` | about 1,250 tests in 155 files (1,249 collected on 2026-12-03) |

## Layout

```
tests/
├── conftest.py        fixtures of the unit and API tests (settings, template database, client, event spy)
├── helpers.py         builders and waiting helpers shared by the API tests and the browser tests
├── agent_support.py   a local OpenAI-compatible server (FakeLlm) and builders for providers and agents
├── test_<area>.py     one file per area (below)
└── e2e/
    ├── conftest.py    starts a real server on a free port; marks every test below it `e2e`
    ├── helpers.py     the Board page object, builders for pipelines and executions
    └── test_<area>.py browser flows
```

The areas: services and API (`test_tasks.py`, `test_graphs.py`, `test_health.py`, `test_info.py`,
`test_integration.py` for `/api/v1` and MCP), access and hardening (`test_access.py`, `test_security.py`),
the engine (`test_engine.py`, `test_chain.py`, `test_task_target.py`), execution nodes
(`test_code_runner.py`, `test_code_hardening.py`, `test_http_runner.py`, `test_execution_nodes.py`),
credentials (`test_secrets.py`), agents and providers (`test_agent_render.py` and `test_agent_runtime.py` without a
database, `test_agents_api.py`, `test_providers_api.py`, `test_agent_node.py` for runs, `test_agents_misc.py`; a local
stand-in answers like a provider, so no test calls a real one), history (`test_history.py`, `test_history_global.py`,
`test_execution_flow.py`), migrations (`test_migrations.py`, which also runs `alembic check` so the models
cannot drift from the migrations), configuration, logging and the lifespan. The browser tests cover the
board, dialogs, editor, processing, history, executions page, flow view, execution nodes, access and the CSP
(`tests/e2e/test_*.py`).

`test_code_hardening.py` is skipped off Linux (it needs `resource` and `/proc`); the Execute Command node runs without
resource limits elsewhere, and says so in its result.

## Unit and API tests

```bash
pytest                      # everything except the browser tests (addopts: -m 'not e2e')
pytest tests/test_tasks.py  # one file
pytest -k "timer"           # by name
pytest -n auto              # in parallel (pytest-xdist), see below
pytest --durations=15 tests/test_x.py   # the 15 slowest tests: where the time goes
```

Every test has a timeout of 120 s (`pytest-timeout`, `timeout` in `pyproject.toml`), so a hanging test fails
instead of stalling the run; `@pytest.mark.timeout(300)` raises it for one test.

### Running in parallel

`pytest -n auto` (or `-n 4`) distributes the tests over worker processes. It is opt-in: the default stays
serial and CI does not use it. The suite is safe for it: every test has its own `tmp_path`, servers bind port
0, the shared database engine is per process, and the revision templates are built once per run under a lock.
Measured on 10 of the slowest test files (330 tests) on a 4-core machine that was busy with other work
(load 6): 8 min 43 s serial, 4 min 32 s with `-n 4`, all tests passing.

`pytest-asyncio` runs in auto mode and warnings are errors (`filterwarnings = error`, with two deprecation
exceptions): a leaked connection or an unawaited coroutine fails the test that caused it.

### Fixtures and helpers

- **Environment isolation.** An autouse fixture removes every `OPENARTIFACT_*` variable from the environment
  and `Settings(..., _env_file=None)` never reads a `.env`, so a developer's token or data directory cannot
  change a result. A second autouse fixture restores the shared loggers that `create_app` changes, and a
  third (`clean_engine`) disposes the shared database engine before and after each test and collects garbage
  so that a leaked connection warns in the test that leaked it.
- **The collection after each test stays, and is cheap.** A full `gc.collect()` walks every object the
  interpreter tracks (450,000 at the start of a session, a million later) and was 56 % of the time of a
  1,450-test session. Two things keep it short without giving up the check: the module fixture
  `_settled_heap` freezes (`gc.freeze()`) what is alive when a module starts and unfreezes, collects and
  freezes again at the end of the module, so the collection after a test walks only what the module created
  and a leak is still named after its test (or, if it was referenced beyond the test, after the last test of
  its module); and `forget_framework_caches()` empties what outlives a test in libraries: the three `lru_cache`
  objects in which FastAPI keeps the endpoint functions of every application it has seen, and the compiled
  statements that SQLAlchemy keeps per mapper, keyed by the dialect of the engine (every test has an engine,
  so every test left its dialect and its type tables in a cache of a model class, until each cache held 500
  entries). Do not call `gc.freeze()` or `gc.disable()` in a test. `tests/test_leak_check.py` is the
  safety net: child pytest runs over a connection left open on purpose prove that the check still names the
  test that leaked it; if you change these fixtures, that file must stay green. The figures are in the
  [test time report](test-time-report.md#follow-up-collection-after-each-test-card-439).
- **A migrated database, copied.** The session fixture `_revision_template(revision)` runs
  `alembic upgrade <revision>` once per revision (on the nearest older template that exists) into a file
  that all pytest-xdist workers share, under a file lock. `migrated_settings` copies the `head` template into
  the test's `tmp_path`, so a test costs milliseconds. `at_revision("0012")` does the same for an old
  revision and returns the database path: a migration test seeds data there and runs only the step it is
  about. `unmigrated_settings` gives an empty database plus the environment alembic reads, for the one
  round-trip test (up, down to base, up again).
- **`client`** is a `TestClient` with the real lifespan on that copy. After the test it fails, naming the
  test, if an aiosqlite connection that the test opened is still alive (a run or task that outlives the
  engine). To change settings (Execute Command nodes off,
  private networks on, a token), build the application yourself:
  `TestClient(_create_app(migrated_settings.model_copy(update={...})))` as `test_execution_nodes.py` does.
- **`published`** records everything the application publishes on its event bus.
- **`tests/helpers.py`** has the builders (`post`, `node`, `connect`, `build_pipeline`, `build_definition`,
  `link`, `make_task`, `slow_pipeline`), `bare_settings` and `db_session_context`. The helpers take any client
  with `get/post/patch/delete`, so the same builders serve the in-process tests and the browser tests (an
  `httpx.Client`).

### Waiting

Do not `sleep` for something to happen. Two helpers exist, in order of preference:

1. `wait_for_run(client, task, status, where=...)` subscribes to the application's event bus and awaits the
   `run.updated` events (in-process `TestClient` only). It looks first, so an event that already happened is
   not waited for, and it fails with the run's state when the timeout passes.
2. `wait_until(read, predicate, timeout)` polls for what has no event, at 20 ms steps. In the browser tests
   use Playwright's auto-waiting `expect(...)` and `Board._eventually` rather than fixed delays.

A timer node in an action definition (`slow_pipeline`) is the way to get a run that stays running, so the
test controls the moment it ends by stopping it.

### Mutation-minded tests

Coverage says a line ran, not that a test would notice if it were wrong. When you write a test, ask what
single change to the code it would catch:

- Assert the **value**, not only the status code: the exact message, the stored field, the published event.
- Test **both sides of every boundary**: the limit itself and the value just beyond it (the retention tests
  put an execution exactly on the age limit; the settings tests try the minimum, the maximum and one past each).
- For a rule with two conditions, vary one at a time, so a mutated `and` / `or` fails a test.
- A refusal test must also show that the refused action **did not happen** (nothing stored, nothing
  published).
- Prefer a test through the public API (`client` fixture) over one that calls internals; it survives
  refactoring and catches wiring mistakes.

### Coverage

```bash
coverage run -m pytest -q && coverage report     # fails below fail_under (95) in pyproject.toml
```

In the CI every block writes its own data file (`coverage run --data-file=coverage-data/python-I`; the rule tests write
`coverage-data/rules`). The job "pytest (Python 3.12)" fetches them, runs `coverage combine`, `coverage report` (here
`fail_under = 95` is checked, on the **result**, not on a block alone) and `coverage xml` (artifact `coverage-report`).
`[tool.coverage.paths]` in `pyproject.toml` maps the checkout paths of the different jobs onto one. A block alone has
a lower figure; that is not a failure (`test_audit.sh --shard` passes `--fail-under=0` for it).

Configured in `pyproject.toml`: branch coverage on, `concurrency = ["greenlet", "thread"]` (SQLAlchemy's async
layer switches greenlets; without this every line after an awaited query counts as missed), `source` is the
`openartifact` package, `tests/` and `cli.py` are omitted, `fail_under = 95`. CI runs the **full** suite (nightly and before a release; a pull request runs the tier `core`, see [Tiers](#tiers) and
[Coverage and the nightly run](#coverage-and-the-nightly-run)) once under
coverage, in blocks (see [Tests in blocks](#tests-in-blocks)), checks the 95 % on the combined result and uploads `coverage.xml` as an artifact. The browser tests are not part of the coverage figure.

**What coverage does not see.** Code that runs in a child process is not measured: coverage only follows the process it
started. Two kinds of tests start one. `python -m openartifact.process_lock` (tests of the migration step) is an
ordinary child process, so its lines count only through the tests that call `process_lock.main` in the test process.
`runtime/script_host.py`, the host of a Code node's script (ADR-118), runs only as `python -I script_host.py ...` in a
child process; the tests (`tests/test_script_node.py`, `tests/script_support.py`) execute all of it, but its lines
(about 213 statements) stay unmeasured. Coverage's `[run] patch = ["subprocess"]` does not fix that for the host:
it starts coverage in the child through a `.pth` file of the environment (`-I` is fine with it when coverage is
installed in the virtual environment, not in the user's site), but the host leaves with `os._exit` (the data is never
saved unless `"_exit"` is patched too), writes the data file outside its working directory (the audit hook refuses
that, silently) and coverage's own imports (`sqlite3`, `multiprocessing`) make two tests of the audit hook fail because
the modules are already loaded. Measuring the host would need those three things changed, so it is not enabled; the
figure of CI before the host existed (24931 statements) and the figure of a run today (31012) are not comparable.

## Tests in blocks

The CI does not run the Python tests in one job (that took 3 hours and showed its red tests at the end) but in
**blocks that run beside each other**. The distribution is one file, `tests/ci_shards.json`, written by
`tools/shard_tests.py` from the measured times of `tests/ci_durations.json`:

| Group | What | Blocks | Where it runs |
|---|---|--:|---|
| `rules` | 12 fast files about rules (node texts, manifests, translations, handbook front matter, layout of the code), 138 tests, about 35 s | 1 | job "Rule tests (fast)", part of the gate |
| `python` | every other `tests/test_*.py` and `tests/sandbox`, about 6,750 tests | 4 | jobs "Python tests, block I/N" |
| `e2e` | everything below `tests/e2e/`, 1,233 tests | 4 | jobs "Browser tests, block I/N" |

- **By duration, not by number, and by file.** The tool puts the longest file first onto the block that is shortest so far
  (greedy; equal files by path, equal blocks by number, so the same input always gives the same blocks), so the blocks come
  out at the same time. A file is never split, so the fixtures of a file stay together. The number of blocks is one number per group in the file
  (`"blocks"`); `tools/shard_tests.py --blocks python=5` writes it anew with another number.
- **Where the seconds come from.** The measured run time of every test file is one small file in the repository,
  `tests/ci_durations.json` (`{"tests/test_x.py": seconds, ...}`, sorted, to a tenth of a second), taken from the JUnit files of
  a CI run. Each entry of `tests/ci_shards.json` says `measured` (the file is in the durations) or `estimate` (its number of tests
  times the median seconds per test of the measured files of its kind, python or browser; `RATES` in the tool only where no file
  of the kind was measured). CI needs no network for this: the blocks read the two files of the repository.
- **Refreshing the times.** Take a **full** run (nightly or release: a core run times only the tests of the tier core, so a file
  that is partly extended would look shorter than it is): `gh run download <run id> -D <dir>` with the artifacts
  `coverage-data-python-*`, `coverage-data-rules` and `junit-e2e-*` of that run (one run only, the times of two runs would be added),
  then `tools/shard_tests.py --junit <dir>` (about 20 s). It writes `tests/ci_durations.json` and the distribution; a file that the
  run did not time keeps its old time, a file that the repository no longer has is dropped, and a JUnit class that is no test file
  of the repository is ignored with a note. The times of a CI run include coverage and the speed of the runner; they are only
  compared with each other. After test files were added or removed without a new run, `tools/shard_tests.py` alone (no `--junit`)
  writes the distribution anew from the committed durations (a new file is estimated); `--check --strict` fails while the
  distribution does not follow the durations. Commit both files.
- **Every test in exactly one block.** `tools/shard_tests.py --check` (job "Plan of the test blocks", first thing of every
  run) fails when a file is in two blocks or groups or a block does not exist; the job "pytest (Python 3.12)" runs
  `--verify`, which collects the test IDs (`pytest --collect-only -q`) of every block and compares them with all IDs.
  A test file that is not in the file yet (a new one) is not lost: every job gives it to the lightest block, the same one
  everywhere, and `--check` warns that it is not written down; run `tools/shard_tests.py` and commit the file. A block with
  no file at all is an error, because `pytest` without files would run everything.
- **The tier comes first, the block second.** A pull request and a push to `main` or `develop` run only the tier `core`: its files are spread over
  blocks (`tools/tier_tests.py --select core python 2/4`; about 500 tests each decide how many, the files are spread over them by
  their measured time so that the blocks end together; one browser block), so a core block is much shorter than a block of the whole; the full run (release, nightly)
  keeps the blocks of this file, about 2,000 tests each. See [Tiers](#tiers).
- **Locally the same.** `tools/test_audit.sh --ci --shard 2/4` runs block 2 of 4 of the Python tests and of the browser tests
  (with the rule tests, as the gate does) like the CI; without `--shard` it still runs everything one after the other.
  `tools/shard_tests.py --select python 2/4` lists the files of a block. To run all Python blocks on one machine without
  one process growing with the whole suite, use `tools/test_blocks.py` ([Memory](#memory-blocks-in-fresh-processes)).

### Aborting and showing what is red

- A block stops after **10 red tests** (`--maxfail=10`): a block that is obviously broken does not run for an hour.
- The blocks of a group do **not** stop each other (`fail-fast: false`): one run shows every red test, not the first.
- The **gate** ("Gate (fast checks)": Ruff, mypy, JavaScript, links, quarantine, translations, the rule tests and the plan
  of the blocks, all beside each other) must be green before the Python blocks, the browser blocks and the Docker job start;
  when it is red they are skipped, and the jobs "pytest (Python 3.12)" and "Browser tests (Playwright)" are red too (they are
  never "skipped", which a required check would count as passed).
- A red test is an **annotation** the moment its line is printed, and each job lists its `FAILED`/`ERROR` lines in the
  summary of the run (`-rfE`).
- The browser blocks start beside the Python blocks (both need only the gate); the traces of red browser tests are kept per
  block (artifact `playwright-traces-I`).

## Memory: blocks in fresh processes

One pytest process grows with every test it runs: the application, the engines and the caches of the libraries stay in
memory. The whole Python suite in one process (7,672 tests) ended at about 2.9 GB. A block of about 2,000 tests, run alone
in a fresh process with coverage as the CI does it, peaked at **546 MB** (2,030 tests, 34 minutes, measured on 2026-12-06),
so the memory does not simply grow in step with the tests, see "What grows in one process" below. The machine has to share its memory with other services, so a run
must not need more than about 1.5 GB per process, however many tests there are. `tools/test_blocks.py` runs the Python tests
in blocks, one after the other, **each block in its own process**, so the memory starts anew in every block:

```bash
tools/test_blocks.py --dry-run          # the plan and the commands, nothing runs, nothing is written
tools/test_blocks.py --cores 2,3        # all blocks, one process each, coverage put together at the end
tools/test_blocks.py --only 2           # one block of the plan (the coverage report then has no fail_under)
```

- **The number of blocks follows the number of tests.** At most about 2,000 tests per block (`--max-tests`, env
  `OA_BLOCK_TESTS`); `--blocks N` forces a number. With today's 7,787 tests (and the rule tests first as their own block) this
  gives four blocks of about 1,950 tests; 25,000 tests would give thirteen. The counts are read from `tests/ci_shards.json`
  and not collected: collecting needs a pytest process that imports every test module, which is the memory the tool is
  there to avoid, and `tools/shard_tests.py --verify` proves that file against a collection. A test file that is not in the
  file yet is counted from its source. The files are spread by the number of tests (the memory follows the tests, the CI
  blocks follow the seconds); a file is never split. This is the same file and the same helper
  (`shard_tests.distribute`) as the blocks of the CI, but a different number of blocks, so the blocks of this tool are not
  the blocks of the CI jobs.
- **How the memory is measured.** The peak of a block is the resident-set high-water mark of its process, the `ru_maxrss`
  that `wait4` returns when the process ends (`systemd-run --scope` and `taskset` replace themselves by the command, so it is
  the pytest process, plus the largest child it waited for; the figure of a child never starts below the high-water mark of the process
  that started it, so the tool stays a small process of its own and is not run from inside a big one). It is printed at the end of the run, written to `blocks.md`
  in the output directory and appended to the job summary of a GitHub run (`GITHUB_STEP_SUMMARY`). With coverage on (the
  default) the figure includes the memory of coverage, as in the CI; `--no-coverage` gives a lower figure.
- **The budget.** A block may use 1,536 MB at most (`--budget-mb`, env `OA_BLOCK_BUDGET_MB`). A block over it fails the run
  (exit 1) and is named on stderr and in the table ("block python 3/4 used 1700 MB, over the budget of 1536 MB per block").
  A red block fails the run too; the blocks do not stop each other, so one run shows every red block.
- **The cap (optional).** `--cap-mb 2048` (env `OA_BLOCK_CAP_MB`) starts each block in
  `systemd-run --user --scope -p MemoryMax=2048M -p MemorySwapMax=0`: a block that runs away is killed by the kernel and
  the host stays responsive. Where `systemd-run` is missing or no user session works, the cap is skipped and the run says
  so. Keep the cap above the budget: the budget is the rule, the cap is the safety net.
- **Blocks at the same time (optional).** `--parallel N` runs up to N blocks at once, for a machine with cores and memory to
  spare. The budget is **per block**, so parallel multiplies it: N blocks may need N x 1,536 MB (N x the cap, when a cap is
  given, because the cap is what the kernel enforces). Before anything starts the tool compares that with the memory the
  machine has available minus a floor of 4,096 MB (`--floor-mb`) and refuses to start, with the numbers, when it does not
  fit; a dry run only prints the figures. `--cores` is shared out between the blocks that run at once
  (`--parallel 2 --cores 0,1,2,3` gives every block two cores of its own; with fewer cores than blocks they share all of
  them and the run says so). The summary adds the sum of the peaks of all blocks and the sum of the largest N, which is
  what the blocks needed together at most. The coverage steps still run once, after the last block.
- **In the CI.** The workflow does not use this tool (it has its own blocks and its own matrix), but every Python block of the
  CI prints its highest memory in the job summary ("Highest memory of this block", measured with GNU `time` over the whole
  pytest process tree), so a block that grows towards the budget shows up there.
- **Coverage.** Every block writes its own data file (`.coverage.python-I`, `.coverage.rules`); at the end they are put
  together with `coverage combine` and reported, as the job "pytest (Python 3.12)" does, with `fail_under` of
  `pyproject.toml` on the result. The browser tests are not part of this tool.
- **Output.** `--out DIR` (default a new directory under the temporary directory) holds the log and the JUnit file of every
  block, the coverage data and `blocks.md`. The table shows the tests planned against the tests run per block.

### What grows in one process

Measured on 2026-12-06 over about 4,900 test runs in seven slices of 600 to 1,200 tests (areas: engine, API, security, nodes,
agents, tools, handbook; one pytest process on two cores, no coverage). The method, in two sentences: a throw-away plugin
(kept outside the repository) ran `gc.collect()` and `malloc_trim` after every test file and wrote the resident memory
(`/proc/self/statm`, split into anonymous and file-backed pages), the number of live objects per type (`gc.get_objects()`)
and the size of the reports pytest keeps; for the investigation slices `tracemalloc` snapshots were compared from file to
file, and one slice ran the same files three times in one process (`--keep-duplicates`) to tell one-time costs from
growth per test.

- **No leak is left.** The count of objects the collector tracks stays flat (360,000 to 470,000, depending on whether the
  application of the last test is still referenced by pytest); applications, engines, sessions and event buses do not pile
  up, and the pydantic model classes stay at 915 to 990. The two leaks of the earlier fixes do not come back.
- **Most of the growth is a one-time warm-up.** The memory after the first test file is 190 to 240 MB (the imported
  application and its libraries); the next 600 to 1,000 tests add 40 to 75 MB (first use of a subsystem: lazily imported
  modules, template and JSON caches, code objects, the line cache), mostly in a handful of files that touch something new
  (`test_security` +26 MB, `test_execution_nodes` +17 MB, `test_tier_tests` +15 MB). Repeating the same 270 tests three times
  added 10.7 and 7.7 MB in the repetitions, and the Python memory that `tracemalloc` sees stayed at 8.5, 9.2 and 9.2 MB.
- **What keeps growing is small: about 0.02 MB per test.** Part of it is pytest itself: it keeps the report of every
  phase of every test, passed ones included, with the captured log text of the test, about 5 to 7 KB per test (3.3 MB for 454
  tests). That is the only holder that grows with the number of tests. The rest is native memory that the Python allocator
  does not report (SQLite and the other libraries) and the allocator's own fragmentation.
- **Nothing to change in the fixtures.** `clean_engine` and `forget_framework_caches` already empty what the libraries cache per
  application, and no other cache of the suite grew. Dropping the captured text of passed reports would save the 5 to 7 KB
  per test, but it would change what `-rP` shows; the saving (14 MB for a block of 2,000 tests) is not worth that, so it is
  not done. The remaining lever is the one this tool already uses: more blocks, each in a fresh process.
- A whole block, measured: 2,030 tests of one block with coverage peaked at 546 MB; without coverage the slices above
  suggest 300 to 350 MB. The 2.9 GB of the whole suite in one process is therefore not explained by the growth per test
  measured in these areas; the peak of a real block (the table of `blocks.md`) is the figure to trust.

### The browser tests

One browser test file (`tests/e2e/test_activity.py`, 22 tests, 56 s) was run alone on 2026-12-06 in
`systemd-run --user --scope -p MemoryAccounting=yes`, and the `memory.peak` of that scope was read at the end of the run: **610
MB for pytest, the application server it starts and Chromium together**. The figure includes the file cache the
kernel charges to the scope, so it is an upper bound. Every browser worker is its own pytest process with its own server and
Chromium, so N workers need about N x 0.6 GB (four workers: about 2.4 GB), and they come on top of the Python blocks when
both run at the same time. This is one file, so it is a figure to plan with, not a bound.

## Quick run

`tools/test_changed.py` (or `tools/test_audit.sh --changed [BASE]`, the same with a report) runs **only the tests that belong to
the files you changed**, plus the static checks. It is for working and for agents: after a change you want an answer in
minutes, not the hours of the full suite. It is **not** a replacement for the full run (below).

```bash
tools/test_changed.py --explain            # only what it would run and why, nothing runs
tools/test_changed.py                      # choose, explain, run (ruff, mypy, translations, links, JavaScript, the chosen tests)
tools/test_changed.py --no-types           # without mypy
tools/test_changed.py --narrow             # not safe: what half of all test files run chooses only the tests that name it
tools/test_changed.py --no-browser         # the chosen browser tests are named, not run
tools/test_changed.py --evaluate REV...    # hit rate of the choice on past commits
tools/test_changed.py --base origin/main   # compare with another base (default: the merge base of HEAD and origin/main)
tools/test_changed.py --cores 2,3 --jobs 2 # on two cores, two pytest workers
tools/test_changed.py --full               # all tests: the full run, no choice
tools/test_audit.sh --changed [BASE] [--no-types] [--ci | --fast] [DIR]   # the same as a report with a section per step
```

What changed means: the working tree against the base, so committed, staged and unstaged changes and new files all count.

### How the tests are chosen

| Changed file | Tests chosen |
|---|---|
| a test file (`tests/test_*.py`, `tests/e2e/test_*.py`) | itself, always |
| a support module of the tests (`tests/*_support.py`, `tests/e2e/helpers.py`) | the test files that import it, also through other support modules |
| `openartifact/**/*.py` | the test files whose run executed the **functions** the diff touches (the coverage map), plus the files that name a touched function (as a word, 8 characters or more) and `test_<module>*.py`; a change outside every function (a constant, a class body, an import) or in a function the map does not know takes the test files that ran anything in that file; a function that is new in the diff has no test yet and does not widen the choice |
| a template, script or style file | the browser tests that contain a word of the changed lines (class names, ids, strings) or name the route of a page that loads the file (found in `web/routes.py` and the `extends`/`include` of the templates); the Python tests that ran the page's route function |
| `openartifact/i18n/locales/*.json` | the rule tests (translations) and the tests that carry a changed text |
| a locale file, a template, or a static file that `tests/test_assets_golden.py` samples (its `SAMPLE`) | also the goldens that hash what it serves (`GOLDENS` in the tool): `tests/test_assets_golden.py` (every dictionary, every page, the sampled static files) and, for `en.json` and every template, `tests/test_acting_person_golden.py` (the personal settings page in English, without its dictionary) and `tests/test_shell_golden.py` (the shell of every page in English: sidebar, panels, stylesheet links) |
| Markdown | the links check; under `docs/handbook` also the rule tests of the handbook |
| `tools/*` | the tests that name the tool |

Always, whatever changed: `ruff check`, `ruff format --check`, `mypy` (not with `--no-types`), `tools/check_i18n.py`,
`tools/check_links.py`, `tools/check_quarantine.py`, `tools/check_adr_links.py` and all JavaScript unit tests (20 s).

**The map.** `tests/coverage_map.json` says, per source file and function, which Python test files ran it. It is written by
`tools/test_map.py --build`: every test file runs once under coverage, and a line counts only inside a function body (what
runs when a module is imported says nothing: every test imports the application). The function level is what makes the choice
small: a change in `tasks/service.py` is not a change of every test that starts the application. The map is a statement
about the commit named in it; a test file whose text is newer than the map is treated as unknown, never as unrelated.
Write it anew from time to time (it takes hours on two cores; run it in the background, for example with the nightly run),
and always after a larger refactoring: `tools/test_map.py --build --cores 2,3` and commit the file. `--stats` shows its age.

### How well it chooses

Measured on 38 past commits of this repository (21 with Python source and a changed test file, every fourth of the last 400; 17 with
a changed template, script or style and a changed browser test), choosing from the **source files only** and asking whether the test
files that the commit itself touched were in the choice (`tools/test_changed.py --evaluate REV...`, map of commit `1bcd4a11`):

| | default | `--narrow` |
|---|--:|--:|
| touched Python test files in the choice | 79 of 82 | 76 of 82 |
| touched browser test files in the choice | 38 of 41 | 38 of 41 |
| share of the Python test **time** chosen, median (full suite = 100 %) | 30 % | 17 % |
| share of the Python test time chosen, mean | 51 % | 34 % |
| commits at 25 % of the time or less | 18 of 38 | 24 of 38 |
| commits that chose all tests (a central file, e.g. `app.py` or a migration) | 7 of 38 | 7 of 38 |

The misses that were looked at (a changed display name, new test lines of the same commit) are tests whose old text names nothing of what the commit added. Of
the 2,956 functions of the map 1,722 are run by fewer than 10 test files and 83 by 280 or more: those are the startup of the application, which
every test with the `client` fixture runs, so a change there chooses all of them (a central function by its data, not by a list).
The default keeps that, because a function run by a test can be noticed by it; `--narrow` is the opt-in for working fast: a function that half of all
test files run chooses only the rule tests and the tests that carry the module's path in their text, and says so in the explanation.

One real run: a change of one function (`agents/search_tools.py: mark_untrusted`, 4 test files) chose 5 Python test files (115 tests) and no browser test; the
whole run, with ruff, mypy, JavaScript, links and the tests, took 84 s on two cores, against about 74 minutes of Python and 52 minutes of browser
tests for the full suite (`tests/ci_shards.json`).

### The safety net

The choice must never leave out a test the change can affect, so what it cannot place widens it:

- A source file **without a connection** (not in the map, no test imports or names it, no test file carries its name) chooses the
  files of its package; when that finds none either, **every Python test**.
- A **central file** chooses **all tests**: `tests/conftest.py`, `tests/helpers.py`, `pyproject.toml`, `uv.lock`,
  `openartifact/database.py`, `openartifact/app.py`, `openartifact/config.py`, `openartifact/engine/context.py`, the migrations
  (`alembic/versions`), the node manifests (`openartifact/graph/nodes`). `CENTRAL` in the tool is the list; a test in
  `tests/test_quick_run.py` fails when a name on it no longer exists, so a rename cannot void it.
- The workflows, `Dockerfile` and `deploy/` choose the rule tests and the tests that name them (only the CI itself can check them).
- A file of a kind the tool does not know under `openartifact/`, and a Python file that does not parse, choose all tests.
- A script, style or template that no browser test names (or that the board page loads) chooses a **smoke set** of three broad
  browser tests (`BROWSER_SMOKE`), and says that this is all it did.
- A golden holds a hash, no word of the change, so the files it hashes choose it: **every** template, as a page draws its regions by
  names given in Python and not by an `include`, and a static file only when the assets golden samples it, as the pages name the
  static files under their build, which the goldens take out.

The start says **what it chose and why** (number of files and tests, an estimate of the time from `tests/ci_shards.json`, a line per
changed file); the end says **what it did not check**. When a central file is in the change, the quick run says so and is the full run:
use the blocks (`tools/test_audit.sh --ci --shard I/N`) or the CI instead.

### When to use it, and when not

Use it while you work and as the check of an agent before it reports: after a change of a few files in an area. **Do not** use it as the
last check before a pull request, after a change of a central file (it will tell you), when
the run says a file had no connection, or for a merge: the full run (the blocks of the CI, see [Tests in blocks](#tests-in-blocks))
decides. What it does not check, ever: the coverage bar, code that runs in a child process (the host of a Code node's script, the server
of the browser tests), browser tests for a change on the server side (only pages and web files choose browser tests), tests that
are skipped here (sandbox images, Postgres) and the CI jobs that are no tests (docker, smoke).

### For the brief of an agent

> Check your change with `tools/test_changed.py --cores 2,3` before you report it as finished (it takes the files you changed, also the
> unsaved and new ones, chooses the tests that belong to them and prints which and why; `--explain` shows only that). Read its first
> lines: if it says a central file or a file without a connection widened the choice, or that it chose most of the suite, that is the
> answer, not noise; then run what it names or the blocks, or tell your caller that the quick run could not narrow the change. While you
> iterate you may use `--narrow` (faster, not safe: a function that half of all tests run chooses only the tests that name it); the
> last run before you report is without it. The quick run replaces no full run: say in your report that only the quick run was made, with
> the number of tests it ran. Never lower or change a test to make the choice pass.

## Tiers

The tests are ranked by importance into two **tiers**, so that a pull request has to pass what keeps the application usable and
the full run (nightly, and before a release) proves the rest:

| Tier | Meaning | Runs |
|---|---|---|
| `core` | what the application cannot work or be started without, what keeps data correct, what keeps it secure, and the representative base case of each behaviour (the default) | in every pull request and push to `main` or `develop`, and in the full run |
| `extended` | convenience, look, comfort, variants of a behaviour that a core test already covers, connectors, external agents, the assistant, rare paths, very slow tests, documentation checks | only in the full run |

The full run is `core` plus `extended`: every test, as before. **`extended` is never run in a pull request or a push**, and there is no label
that adds it. The full run is the release (`release.yml`) and the nightly run (`full.yml`, see [Coverage and the nightly run](#coverage-and-the-nightly-run)).

The core is the minimum that still turns a pull request red when the application breaks: **one representative per behaviour**, and for
the engine and the nodes its main failure path too. Where one tested case makes another very likely to pass, only the base case is core.
Everything that is convenience, look, comfort, a variant of a behaviour already covered, a connector (GitHub, Postgres, Tavily), an
external agent, the assistant, the telemetry of the agents, the Workbench at its edges, colours, the phone layout or the arranging of
windows is `extended`: it runs in the nightly run and in the release, and a failure there is seen the next day (a scheduled run starts
hours late: [CI/CD guide](CI-CD.md#what-only-the-first-real-run-on-github-can-show)). The security list
stays whole in `core`. The table of areas in `tests/ci_tiers.json` is the list: an area named `X-extended` holds the files of the
area `X` that are not core, a file that is only partly core has its core tests as exceptions.

### How a test is ranked

The ranking is one file, `tests/ci_tiers.json`, not a marker on each of the thousands of tests. In the order of precedence:

1. **`security`**: file patterns that are always `core`. Nobody can rank them `extended` (the check and the marker hook refuse it).
2. **A marker on the test**: `@pytest.mark.core` or `@pytest.mark.extended` on a function, a class or as `pytestmark`. It is the
   exception for a new test that does not follow its file.
3. **An exception in the file**: `"tests": {"tests/e2e/test_dialog.py::test_the_width_is_capped": "extended"}`. A class or a
   function name covers the parametrized and nested tests. Use it for a test that exists already and sits in the wrong area.
4. **The area of the file**: `areas` is a list, each with a name, a tier, a `reason` and file patterns (`*` also crosses `/`); the
   **first area that matches** wins.
5. **The default `core`**: a file no area names is `core`, so a new test never drops out of the pull request by accident.

`tests/conftest.py` puts the marker of the result on every test (nothing is deselected: a plain `pytest` runs everything as before),
so `-m core` and `-m extended` select by it. Keep the reason of an area short and true: the owner reads the table of areas, not
the tests.

### When must something be `core`

Rank a test `core` when the application cannot work or be started without what it proves, when it keeps data correct, or when it keeps
the application secure: the start of the application, sign-in and **everything about security** (access, secrets and masking, the
sandbox, the SQL guard, host checks), creating, saving, publishing and starting cards and pipelines, a run that starts, finishes, stops,
recovers and fails, a run that waits for a human, the base case and the main failure path of each node, loss of data and migrations,
and the public API contracts (`/api/v1`, MCP, OpenAPI). Of each behaviour the **base case** is core, not every variant of it.

Rank a test `extended` when its failure is annoying but not a reason to stop a merge: convenience and comfort, colours, spacing and
animations, sizes and the layout of windows on a phone, a variant or a refusal of a behaviour whose base case is core, connectors,
external agents, the assistant, rare paths, tests that take very long, the same function tested a second time in the browser that
the API tests of the pull request already prove, and the examples of the handbook (unless a test is a contract). In the browser the
path that shows card, run and result is core (create a card, start and stop a run, read its stored result, move a card); the other
functions and everything about **how it looks** are `extended`.
When unsure whether a test is the base case of a behaviour, leave it `core`; a test can move to `extended` later, a lost regression
cannot be undone.

### The tool

`tools/tier_tests.py` (standard library only, except `--verify`):

    tools/tier_tests.py                          the distribution: files, tests and seconds per tier and per area
    tools/tier_tests.py --check [--strict]       every file has one tier; a file no area names is core (--strict: an error);
                                                 a pattern without a file and a stale exception are warnings
    tools/tier_tests.py --tier core --group python    the test files of a tier, one per line
    tools/tier_tests.py --tier core --marker python   the -m expression for pytest ("not e2e and core")
    tools/tier_tests.py --plan [--blocks python=6]    the blocks of each tier and the estimated seconds of each
    tools/tier_tests.py --select core python 2/4      the files of block 2 of 4 of a tier (full: the blocks of tests/ci_shards.json)
    tools/tier_tests.py --matrix core                 the blocks of the tier for the matrices of the workflow (python=[1, 2, 3, 4], e2e=[1], and the counts)
    tools/tier_tests.py --verify                 core + extended are exactly all test IDs, and so are the blocks of each tier

Run a tier by hand like this (a file with an exception is in both lists, the marker picks its tests):

    pytest $(tools/tier_tests.py --tier core --group python) -m "$(tools/tier_tests.py --tier core --marker python)"
    pytest $(tools/tier_tests.py --tier core --group e2e) -m "$(tools/tier_tests.py --tier core --marker e2e)"

**Together with the blocks.** The tiers come first, the blocks second: the files of a tier are spread over the blocks by the greedy
distribution of `tools/shard_tests.py` (`--select TIER GROUP I/N`). The blocks of `core` are **about 500 tests each**:
`"core_block_tests": 500` in `tests/ci_tiers.json` is that size, the number of blocks of a group is `ceil(core tests / 500)` (at least
one: the few browser tests are one block) and the files are spread, longest first onto the shortest block, so that the blocks are even in
their run time (the measured seconds of `tests/ci_durations.json`, of a partly core file the share of its core tests). The tests of a
file that is only partly core are counted from the exceptions (a parametrized function counts all its cases). The full run and the
tier `extended` keep the number of blocks of `tests/ci_shards.json` (one number per group), spread by the seconds of the files, about
2,000 tests per Python block; `--plan --blocks python=6` shows what another number would give. The plan job writes the numbers for the
matrices with `tools/tier_tests.py --matrix "$TIER"`. The rule tests (group `rules`) stay in the gate. The tier of a new file is
`core`, its block the lightest one.

A new test file: add its name to an area (or a new area) in `tests/ci_tiers.json`; `--check --strict` names every file that no
area names (the job "Plan of the test blocks" runs it).

**In the CI.** A pull request and a push run `--select core` and `-m core` / `-m "e2e and core"`; the release and the nightly run pass
`tier: full` to `ci.yml` (`--select full` is the blocks of the whole, as before). The jobs and what they check: [CI/CD guide](CI-CD.md#tiers-in-the-ci).
Locally the same: `tools/test_audit.sh --tier core|extended|full` (default: all tests, unchanged), with `--shard I/N` a block of that tier.

### Coverage and the nightly run

- **The 95 % bar (`fail_under`) is the full run's.** In a pull request it is `--fail-under=0` (no global bar), because the tests of
  `core` alone do **not** run every line of the application: a line that only an `extended` test runs (a rare path, a display
  detail) is missed there. A hard bar in the pull request would either be an arbitrary figure or fail for the wrong reason, so none starts.
- **A pull request reports the coverage of the lines it changed** (`tools/diff_coverage.py`, standard library only): the changed lines
  of `openartifact/**/*.py` from `git diff -U0` against the base, the run lines from `coverage json`; a line that is no statement is
  not counted, a file the report does not know is named and not counted. The result is in the summary of the job and as one annotation.
  It **reports only**; `DIFF_FAIL_UNDER` (a repository variable, default `0` = off) makes it a bar once the figures of some pull requests are known.
  Try it locally: `coverage json` after a run, then `tools/diff_coverage.py --base origin/main`.
- **The nightly full run** (`.github/workflows/full.yml`) tests `main` and every other branch with a commit since its last completed full run, at
  most five other branches a night, the newest first; the same commit as at the last completed run is skipped, also when it was red ("still red
  since DD.MM."); bot branches and agent helper branches never run; one report a night, no issue. How it works, the permissions and **what only the
  first real run shows** are in the [CI/CD guide](CI-CD.md#nightly-full-run). **A scheduled run uses the file of the default branch, `develop`**
  ([ADR-187](../architecture/adr/187-develop-is-the-integration-branch-and-the-default-branch.md)): a change of the workflow counts from the night
  after its merge into `develop`.

## Time limits and slow tests

`tests/time_limits.py` (a plugin that `tests/conftest.py` names) measures the **phase `call`** of every test: not its
set-up or tear-down, so the time of a fixture is not counted. Crossing a limit is a **warning, never a failure**:

- from **5 s** the test is named as `SLOW`, from **30 s** as `VERY SLOW`, in a section "slow tests" at the end of the run;
  in GitHub Actions each line is a `::warning::` annotation;
- the limits are the duration of a test without load, and a CI runner is slower (the
  [time report](test-time-report.md) measured a loaded machine at a multiple of an idle one), so a hard limit at
  these values would fail tests that are fine. The one hard limit stays `timeout` of pytest-timeout
  (120 s, `pyproject.toml`);
- the values are `slow_warn_seconds` and `slow_very_seconds` in `pyproject.toml`, overridden by the environment variables
  `OPENARTIFACT_TEST_WARN_AFTER` and `OPENARTIFACT_TEST_VERY_SLOW_AFTER` (seconds);
- at the end of every run the **50 slowest tests** (`slowest_report_count`; 0 turns it off) are listed with file, test and
  duration, and in GitHub Actions the list is also appended to the job summary.

A test that is slow for a good reason carries `@pytest.mark.slow(reason="waits for the real timer node")` and is not
named. The reason is required: `slow` without one (or with an empty one) is an error of the collection. Make a slow test
cheaper first (a template database, no fixed sleep, [Waiting](#waiting)); the marker is for the one that cannot be.

## Performance budgets

Counted, never timed ([ADR-189](../architecture/adr/189-performance-budgets-are-counted-not-timed.md)). The ceilings are in
`tests/perf_budget.json`; the tests (core tier, in process, no browser) are `tests/test_perf_budget_sql.py` (SQL statements per
request, counted with `before_cursor_execute` by the fixture `sql_counter`, and the same statements for 3 and 30 rows for the flat
endpoints), `tests/test_perf_budget_pages.py` (modules, bytes and import depth of the module graph of each main page, and the size of
its HTML), `tests/test_perf_budget_wire.py` (the gzip bytes on the wire, [below](#wire-budgets)) and `tests/test_perf_budget_rules.py` (the rules of the file).

- A **failure names the key** and both numbers. Make the change cheaper, or raise the ceiling on purpose and give the reason in the
  commit message.
- A pull request that **makes a value smaller lowers its ceiling in the same pull request**: the test fails when a ceiling is more
  than the headroom (10 percent for statements, 5 percent for modules, bytes and HTML, rounded up) above the value.
- A new page or endpoint needs a key in the file (the failure prints today's value). A list that asks once per row (N+1) has a
  ceiling only; the change that makes it flat adds the test of independence to `FLAT` in `tests/test_perf_budget_sql.py`.
- An endpoint behind the server cache (`openartifact/cache/`, ADR-192) has its cold call in `FLAT` and its warm call (0 statements) in
  `WARM`; a test that reads such an endpoint twice clears its namespace in between (`app.state.cache.clear(namespace)`).
- Wall-clock timings are a manual or nightly report and never fail a test.
- **Lazy edges and chunks.** `ModuleGraph` tells a static import from an `import("./x.js")` with a literal specifier. The
  modules a page loads first are its static closure (`stats`, `links`, `__call__`); an `import()` is a *lazy edge*
  (`lazy_edges(*entries)`), the closure of its target is a *chunk* (`chunk(root)`), and `chunks_for(*entries)` lists the chunks
  a page can load. A lazy edge is never part of the closure or of the `modulepreload` links. Every chunk has `<root>.modules`
  and `<root>.bytes` ceilings in the `chunks` section of the file (the root as a path under `openartifact/static`), with the
  same 5 percent headroom. A chunk ceiling counts the whole closure of its root, including the modules the page already has, so it
  is not the extra cost of loading the chunk; that is the difference of the page's `ModuleGraph.stats` with and without it.
  `tests/test_perf_budget_pages.py` enforces three rules:
  - every `import()` of `openartifact/static/js` has a literal relative specifier that names an existing file, or is on
    `LAZY_ALLOWLIST` in `tests/perf_budget_support.py` with a reason (an unresolvable or computed one fails with its file and
    specifier; an entry allows exactly one such call, so a second computed `import()` in the same module fails);
  - no chunk root is in the static closure of a page, because a statically imported module is no chunk. The roots that still
    are (`STATIC_CHUNK_ROOTS`, with a reason each) may only leave the list: the test fails when one is no longer reached
    statically;
  - a cut that moves code behind an `import()` lowers the page's `modules` ceilings and adds the chunk's ceilings in the same
    pull request.

### Wire budgets

The bytes a client that accepts gzip receives ([ADR-188](../architecture/adr/188-static-files-are-served-before-the-middleware-stack-precompressed.md)),
in the section `wire` of `tests/perf_budget.json`, measured in process by `tests/test_perf_budget_wire.py` with the helpers of
`tests/perf_wire_support.py` (the size is the `Content-Length` of an answer to a request with `Accept-Encoding: gzip`):

- `html.<page>`: the gzip bytes of the HTML of each main page. HTML is `no-store`, so it travels on every load, warm or cold.
- `json.<endpoint>`: the gzip bytes of the JSON answers the pages read when they open (the endpoints of the `sql` section plus the first page of `/api/executions`
  and what the guards page loads, on the same seed; `PAGE_JSON` in the support file names which page reads which, and every page also
  reads the state of STOP and the missed notifications, which its shell asks for). Every page reads them on every load. The personal settings
  that `notifications.js` reads are charged to the personal settings page only: the shell asks for them when the first notification arrives.
  The limit: the seed is small, so most answers stay under 1 KiB, which is not compressed and counts as it is (raw bytes); only a large
  answer such as `node-types` is a real gzip measurement, and a gain from compression shows there only.
- `static.<page>`: the gzip bytes of the static closure of the page (the modules of its import graph and the files its HTML names,
  precompressed). Fingerprinted files are immutable and cached, so this travels on a cold load only.

A warm navigation costs `html` plus `json`; a cold load adds `static`. The headroom is 3 percent for the file as written (the HTML and
the JSON of a seed vary by a few bytes between runs: ids and times), and the ratchet allows 5 percent: a pull request that makes a
value smaller lowers its ceiling. A static value moves with every change to a file under `openartifact/static`, as `modules.*.bytes`
does. The protocol itself (gzip from 1 KiB for HTML and JSON on GET and HEAD, nothing on a write, the event stream untouched, a weak
`ETag` only when compressed, a `304` without a body) is pinned in `tests/test_static_fast.py`.

- **The board's rendering is counted in the JS unit tests** (`node --test 'tests/js/*.test.mjs'`), with the browser's frames, timers and layout
  reads replaced by counting fakes: `frame-batcher.test.mjs` and `board-batch.test.mjs` (a burst of events is one change and one refresh per
  frame, tombstones, the timer of a hidden tab, overflow), `board-resume.test.mjs` (a resume of 73 cards of which 3 changed draws 3 cards; the
  skip key is the whole card plus the board context, never `updated_at`) and `lane-header-fit.test.mjs` (12 lane headers read layout once per
  frame and never alternate reads and writes). `tests/e2e/test_board_resume.py` shows it in a browser. Until their keys are in
  `tests/perf_budget.json`, the exact values live in these files.

### Finding redundant tests

`python tools/test_redundancy.py` reads the test files (AST, nothing runs, nothing is written) and lists on the standard
output the parametrized groups with the most cases, suspected duplicates (the same body, the same long assertion in two
files, a repeated case in a `parametrize` list) and tests without an assertion of their own. It is a list for the owner
to read: a suspect is no proof, and no test is deleted or merged because of it alone.

A test id must not change from one collection to the next (the CI chooses its blocks by id): a `parametrize` whose
value holds a time, a random number or an address gets `ids=[...]`.

## Browser tests

The browser tests start the application on a free port with a temporary database, so no running instance is
needed. They are excluded from the default run because they are slow and need a browser. Install the
browser once, then run them explicitly:

```bash
playwright install chromium           # once; add --with-deps on a fresh Linux machine
pytest -m e2e                         # headless Chromium
pytest -m e2e --browser-channel chrome   # a locally installed Chrome instead
pytest -m e2e --headed -k dnd         # watch one test
```

Everything below `tests/e2e/` is marked `e2e` by its `conftest.py`. The fixtures there migrate a database
and start uvicorn on `127.0.0.1:<free port>` as a child process, once per session (`base_url`, without an
access token; `secured_url`, with a token, for the access tests). The child gets the shell's environment
minus every `OPENARTIFACT_*` variable. The `api` fixture empties the server before each test (runs stopped,
artifacts, pipelines and action definitions deleted), so tests start from a clean board. The browser is
configured for a 1280 x 800 viewport and the light theme.

CI runs them in four blocks (jobs "Browser tests, block I/N", `pytest -m e2e <files of the block> --tracing retain-on-failure`;
the job "Browser tests (Playwright)" is green when all blocks are) and uploads the traces of failures per block;
open one with `playwright show-trace`.

Run the browser tests before a push or a pull request, not after every small change.

### Browser tests: when

A browser test costs 2.5 s (a sample without traces) to 3.9 s (the audit with traces); an API test with `client` costs 0.3 to 1 s,
a JS model test about 5 ms. The browser suite is about 1,250 tests, the slowest part of the run
([inventory](browser-test-inventory.md): 24 % of it can only be a browser test, the rest is wiring next to a rule that has its own
tests). A browser test therefore belongs **only where the browser counts**. The numbers below are **guidelines, not enforced**
by a tool; a reviewer may ask for the reason when a new test goes beyond them.

**What only the browser shows:** a drag or a swipe with the pointer, the painted layout and measured sizes, the focus and the
caret, a key handled by a page, a window and a viewport (phone width, resize), colours and contrast, the clipboard, whether a
policy such as the CSP is enforced, a timer or an animation, a redirect and a cookie, two pages that follow each other live, the
browser's own storage and the first paint.

**Choosing the layer** (ask in this order, stop at the first yes):

1. Is the statement about what the server stores, refuses, computes or sends (a status, a count, a rule, an order, a text of the
   server)? An **API test** (`tests/test_<area>.py`, `client`).
2. Is it a rule on data that the page's script evaluates (a filter, a sort, a plan, a format, a text that is built, a limit
   check)? A **JS model test** (`tests/js/<model>.test.mjs`; it runs in 5 ms and in every CI job), plus an API test for the half the server owns.
3. Does it need a real page: the control calls the model, the DOM shows the result, a pointer, a key, the focus, the layout? A
   **browser test**, and only the part that needs the page (4).
4. Inside a browser test: set the state up through the `api` fixture, not through the page; read what was saved through the API
   (`eventually`), not by reloading the page; keep the cases of a rule (the variants, the borders) in the JS or API test and let the
   browser test show **one** case of it.

**Budget for a new feature** (guideline):

- **One main-path test** for each new page or dialog (open it, do the thing, see the result), and no more for the same path.
- **Plus one test for each mechanism that needs the page**: one for the keyboard and the focus of the control, one for the
  drag, one for the layout or appearance rule, where the feature has them. Several variants of a mechanism go to a JS or API test.
- A feature with more than **four** new browser tests says why in the pull request.
- A test that **repeats a statement** an API or JS test of the same pull request already proves is not added; when the browser test
  is the better home, the other one is removed in the same change and the reason is in the commit.

**Time guideline:** a new browser test runs in **5 s or less** on an idle machine (setup, call and teardown together; the median
of the suite is 2.3 s). A test over **10 s** names the reason in its docstring (a timer node it has to wait for, a run it
has to finish); wait for a condition, never a fixed time. This is not enforced by the run; look at the slowest tests with
`pytest -m e2e --durations=10`.

**The docstring says what only the browser shows.** Every new browser test starts its docstring with one sentence that names it:

```python
def test_the_ghost_changes_its_size_at_the_border_of_a_collapsed_lane(page, base_url, api):
    """Browser: the ghost follows the pointer and changes its painted size at the lane border (pointer events, measured size)."""
```

A test whose docstring would have to say "nothing, the page only triggers a rule" is an API or a JS test. The old tests have no such
sentence yet (103 of 1,166 have any docstring); they are not changed for this. A test below `tests/e2e/` that never uses a page
is an API test in the wrong place.

### The suite is slow

The browser suite is the slow part: about 1 hour 20 minutes on two cores (1 h 22 min in the full run of 2026-12-03; 1:17:32 in the audit log, serial, with traces; see the
[test time report](test-time-report.md#4-browser-tests)), and less on more cores, because each test drives a real browser against a real server and several wait for a timer node or a
process to finish. Work on one area with `-k` or one file, and run the whole suite once before you push. If
a test fails only in the full run, suspect leftover state from the one before it (the `api` fixture should
have cleaned it) or a wait that is a fixed delay instead of a condition.

## Quality checks

```bash
ruff check .             # lint
ruff format --check .    # formatting (ruff format . fixes it)
mypy .                   # strict type checking
```

CI runs a `static` job (JavaScript syntax, relative links in the Markdown files, the quarantine file, the ADR relations, translations),
`lint` (Ruff lint and format check), `type-check` (mypy) and the rule tests beside each other as the gate, then the
blocks of `test` (pytest under coverage) and `e2e` (Playwright) beside each other; see the [CI/CD guide](CI-CD.md). Locally, the three commands above and `pytest`
cover the same ground except for the static checks (`python tools/check_links.py`,
`python tools/check_quarantine.py`, `python tools/check_adr_links.py`, and the JavaScript unit tests: `node --test 'tests/js/*.test.mjs'`,
quote the glob; they take a few seconds and need no npm packages).

`tools/test_audit.sh` runs all of it in one go and reports start, end, duration and result per section (about
35 minutes; `--fast` skips coverage and runs the Python tests in parallel; `--ci` runs them as the GitHub workflow does: one after the other on two cores, the browser tests with traces of failed tests, to find what only the slow runner shows; `--shard I/N` runs block I of N of the Python and browser tests as the CI does, see [Tests in blocks](#tests-in-blocks); `--tier core|extended|full` runs only the tests of a tier ([Tiers](#tiers)); `--changed [BASE]` runs only the tests of the changed files, see [Quick run](#quick-run)). See [tools/README](../../tools/README.md).

## Writing tests

- A new endpoint or rule gets a test next to the existing ones for that area (`tests/test_<area>.py`), through
  the public API (`client` fixture) rather than by calling internals.
- A schema change needs a migration and keeps `tests/test_migrations.py` green.
- A text, a template, a static file or a page changed on purpose needs its goldens written anew in the same commit, with the
  commands their failures name: `python3 -m tests.test_assets_golden` (`tests/fixtures/assets_golden.json`),
  `python3 -m tests.test_acting_person_golden` (the hash of the personal settings page) and `python3 -m tests.test_shell_golden`
  (`tests/fixtures/shell_golden.json`), as a route needs `python3 -m tests.test_routes_golden`.
- A change to what the user sees or does gets a flow in `tests/e2e/` using the helpers in
  `tests/e2e/helpers.py`.
- A new page, dialog or kind of control is added to `tests/e2e/test_ui_catalog.py` (its page list or its variant matrix):
  every button must be a catalog component and readable in both themes ([UI catalog](ui-catalog.md)).
- A new node kind: see [Extending](extending.md#add-a-kind-of-node) for the list of tests.
- Code that runs processes or opens sockets is tested against real processes and a local server (see
  `test_code_runner.py`, `test_http_runner.py`); the SSRF rules are tested with real addresses and a local server;
  only name resolution is replaced (a stub for `_resolve`), so no DNS is needed.
- A new test file is added to an area of `tests/ci_tiers.json` (it is `core` until then); a test that is only about
  appearance or a rare path is `extended` ([Tiers](#tiers)); a security test is always `core`.
- Tests never touch the developer's data directory or a real deployment, and need no access to the internet.
