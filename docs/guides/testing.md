# Testing

Automated tests live in `tests/` at the repository root. All commands run from the root after the [development setup](../../README.md#development) (`uv sync --all-extras`, the
versions of `uv.lock` that CI uses; `pip install -e ".[dev]"` works too but is not locked).

| Kind | Location | Run | Size (at the time of writing) |
|------|----------|-----|------|
| Unit and API tests | `tests/test_*.py` | `pytest` | about 1,240 tests |
| Browser tests (Playwright) | `tests/e2e/` | `pytest -m e2e` | about 240 tests |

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
`openartifact` package, `tests/` and `cli.py` are omitted, `fail_under = 95`. CI runs the suite once under
coverage, in blocks (see [Tests in blocks](#tests-in-blocks)), and uploads `coverage.xml` as an artifact. The browser tests are not part of the coverage figure.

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
`tools/shard_tests.py`:

| Group | What | Blocks | Where it runs |
|---|---|--:|---|
| `rules` | 12 fast files about rules (node texts, manifests, translations, handbook front matter, layout of the code), 138 tests, about 35 s | 1 | job "Rule tests (fast)", part of the gate |
| `python` | every other `tests/test_*.py` and `tests/sandbox`, about 6,750 tests | 4 | jobs "Python tests, block I/N" |
| `e2e` | everything below `tests/e2e/`, 1,233 tests | 4 | jobs "Browser tests, block I/N" |

- **By duration, not by number, and by file.** The tool puts the longest file first onto the lightest block (greedy), so the
  four Python blocks come out at the same estimated time (about 1,100 s each without coverage, 1,500 to 1,900 tests).
  A file is never split, so the fixtures of a file stay together. The number of blocks is one number per group in the file
  (`"blocks"`); `tools/shard_tests.py --blocks python=5` writes it anew with another number.
- **Where the seconds come from.** Each entry says `measured` (a timed run: the tables of the
  [test time report](test-time-report.md), more runs of single files, the JUnit files of a CI run) or `estimate` (the tests
  of the file times a rate by its kind, `RATES` in the tool: logic 0.3 s, a test with the application 1.1 s, a migration step
  2.7 s on top, a browser test 2.5 s). Of the 275 Python files 35 are measured (1,055 of 4,418 s), of the 154 browser files 15.
  The CI uploads one JUnit file per block (artifact `coverage-data-python-I`, `junit-e2e-I`); `tools/shard_tests.py --junit
  junit/*.xml` takes the times from them, so the next distribution rests on real times.
- **Every test in exactly one block.** `tools/shard_tests.py --check` (job "Plan of the test blocks", first thing of every
  run) fails when a file is in two blocks or groups or a block does not exist; the job "pytest (Python 3.12)" runs
  `--verify`, which collects the test IDs (`pytest --collect-only -q`) of every block and compares them with all IDs.
  A test file that is not in the file yet (a new one) is not lost: every job gives it to the lightest block, the same one
  everywhere, and `--check` warns that it is not written down; run `tools/shard_tests.py` and commit the file. A block with
  no file at all is an error, because `pytest` without files would run everything.
- **Locally the same.** `tools/test_audit.sh --ci --shard 2/4` runs block 2 of 4 of the Python tests and of the browser tests
  (with the rule tests, as the gate does) like the CI; without `--shard` it still runs everything one after the other.
  `tools/shard_tests.py --select python 2/4` lists the files of a block.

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

## Tiers

*Draft (card #465, step 1): the ranking and the tool exist and change nothing in the CI yet; no workflow uses them.*

The tests are ranked by importance into two **tiers**, so that a pull request has to pass what keeps the application usable and
the full run (nightly) proves the rest:

| Tier | Meaning | Runs |
|---|---|---|
| `core` | without it the application is not usable or not safe (the default) | in every pull request and push, and in the full run |
| `extended` | appearance, rare paths, very slow tests, duplicates, documentation checks | only in the full run |

The full run is `core` plus `extended`: every test, as before. The 95 % coverage rule is for the full suite (a pull request
will check the changed lines only; both are step 2).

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

Rank a test `core` when its failure would make the application unusable, unsafe or untrustworthy: the start of the application,
sign-in and **everything about security** (access, secrets and masking, the sandbox, the SQL guard, host checks), creating,
saving, publishing and starting cards and pipelines, running and the results, loss of data and migrations, the functions of the
nodes and menus, the basic function of the assistant, and the public API contracts (`/api/v1`, MCP, OpenAPI).

Rank a test `extended` when its failure is annoying but not a reason to stop a merge: colours, spacing and animations, sizes and
the layout of windows on a phone, rare paths, tests that take very long, the same function tested a second time in the browser
that the API tests of the pull request already prove, and the examples of the handbook (unless a test is a contract). In the
browser, a test of a **function** (a menu opens, a card moves, a run starts) is `core`; a test of **how it looks** is `extended`.
When unsure, leave it `core`: a test can move to `extended` later, a lost regression cannot be undone.

### The tool

`tools/tier_tests.py` (standard library only, except `--verify`):

    tools/tier_tests.py                          the distribution: files, tests and seconds per tier and per area
    tools/tier_tests.py --check [--strict]       every file has one tier; a file no area names is core (--strict: an error);
                                                 a pattern without a file and a stale exception are warnings
    tools/tier_tests.py --tier core --group python    the test files of a tier, one per line
    tools/tier_tests.py --tier core --marker python   the -m expression for pytest ("not e2e and core")
    tools/tier_tests.py --plan [--blocks python=6]    the blocks of each tier and the estimated seconds of each
    tools/tier_tests.py --select core python 2/4      the files of block 2 of 4 of a tier
    tools/tier_tests.py --verify                 core + extended are exactly all test IDs, and so are the blocks of each tier

Run a tier by hand like this (a file with an exception is in both lists, the marker picks its tests):

    pytest $(tools/tier_tests.py --tier core --group python) -m "$(tools/tier_tests.py --tier core --marker python)"
    pytest $(tools/tier_tests.py --tier core --group e2e) -m "$(tools/tier_tests.py --tier core --marker e2e)"

**Together with the blocks.** The tiers come first, the blocks second: the files of a tier are spread over the blocks by time
(`--select TIER GROUP I/N`, the same greedy distribution as `tools/shard_tests.py`, with the seconds of `tests/ci_shards.json`
scaled to the tests of the tier), so the blocks of `core` are as even as the blocks of the whole. The number of blocks stays one
number per group in `tests/ci_shards.json`; `--plan --blocks python=6` shows what another number would give. The rule tests
(group `rules`) stay in the gate. The tier of a new file is `core`, its block the lightest one.

A new test file: add its name to an area (or a new area) in `tests/ci_tiers.json`; `--check --strict` names every file that no
area names.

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

### The suite is slow

The browser suite is the slow part: roughly 12 minutes on a loaded machine (a few minutes less on an idle
one), because each test drives a real browser against a real server and several wait for a timer node or a
process to finish. Work on one area with `-k` or one file, and run the whole suite once before you push. If
a test fails only in the full run, suspect leftover state from the one before it (the `api` fixture should
have cleaned it) or a wait that is a fixed delay instead of a condition.

## Quality checks

```bash
ruff check .             # lint
ruff format --check .    # formatting (ruff format . fixes it)
mypy .                   # strict type checking
```

CI runs a `static` job (JavaScript syntax, relative links in the Markdown files, the quarantine file, translations),
`lint` (Ruff lint and format check), `type-check` (mypy) and the rule tests beside each other as the gate, then the
blocks of `test` (pytest under coverage) and `e2e` (Playwright) beside each other; see the [CI/CD guide](CI-CD.md). Locally, the three commands above and `pytest`
cover the same ground except for the static checks (`python tools/check_links.py`,
`python tools/check_quarantine.py`, and the JavaScript unit tests: `node --test 'tests/js/*.test.mjs'`,
quote the glob; they take a few seconds and need no npm packages).

`tools/test_audit.sh` runs all of it in one go and reports start, end, duration and result per section (about
35 minutes; `--fast` skips coverage and runs the Python tests in parallel; `--ci` runs them as the GitHub workflow does: one after the other on two cores, the browser tests with traces of failed tests, to find what only the slow runner shows; `--shard I/N` runs block I of N of the Python and browser tests as the CI does, see [Tests in blocks](#tests-in-blocks)). See [tools/README](../../tools/README.md).

## Writing tests

- A new endpoint or rule gets a test next to the existing ones for that area (`tests/test_<area>.py`), through
  the public API (`client` fixture) rather than by calling internals.
- A schema change needs a migration and keeps `tests/test_migrations.py` green.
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
