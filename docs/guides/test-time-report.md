# Test time report: where the time goes

Measurement for card #438 (test strategy 1, child of epic #437). Read-only: no application code and no test was
changed. Every number comes from a run described under [Method](#method); what was not measured is listed under
[Not measured](#not-measured).

## Summary (the five numbers that matter)

1. **`gc.collect()` in the autouse fixture `clean_engine` (`tests/conftest.py`) is 56 % of the time of a 1,450-test
   session** (608 s of 1,080 s) and the cost of each call grows during a session: 0.21 s per call over the first 50
   tests, 0.59 s over the last 50 (tracked objects 455,000 to 1,004,000). The same 1,450 tests need 912 s when split into
   two sessions and 1,080 s in one (+18 %); the whole difference is teardown time.
2. **The test body (call phase) is 27 % of the time** (245 s of 907 s over 1,450 tests); setup is 25 % and teardown 48 %.
   The median test spends 0.35 s in total and 0.01 s in its call.
3. **The migrated-database template is already in place** (`_revision_template`): `alembic upgrade head` costs 3.25 s,
   the copy 3 ms. What a test that uses `client` still pays is building and starting the application: `_create_app`
   266 ms (140 routes registered by FastAPI and 57 MCP tools built, about 55 % and 42 % of it), lifespan start 99 ms, stop 14 ms.
4. **Duration distribution** (1,450 sampled tests, setup + call + teardown): 21 % are over 1 s (307), 2 are over 5 s,
   none is over 30 s. Looking at the call phase alone: 67 tests over 1 s, none over 5 s. The slowest call is 3.8 s.
5. **Coverage doubles the time**: 2.18x on a 211-test subset (112 s without, 248 s with; second pair 113 s and
   245 s). Browser tests: 3.85 s per test in the audit of 2026-12-02/03 (4,652 s for 1,209 tests, serial, two
   cores, with traces), 2.53 s per test in a 104-test sample without traces; 76 % of that is the test body, and a server
   start costs 6.3 s each.

## Method

- Commit: `fa565edd` (`feat/external-agents`), Python 3.12.3, pytest 9.2.0, pytest-timeout, pytest-xdist
  (not used), pytest-playwright. Host: 4 cores; every measured run was pinned with `taskset -c 2,3`. The live
  containers were running on the machine all the time (load average about 0.1 to 1.5 before the runs).
- Collection: 7,760 tests; 6,546 Python tests in 281 files (`pytest --co -q`), 1,214 browser tests in 153 files.
- **Sample A**: every 10th file of the 281 (sorted by path, positions 5, 15, ...): 28 files, 560 tests.
  **Sample B**: positions 10, 20, ...: 28 files, 890 tests. Together 56 files (20 %), 1,450 tests (22 %). One file of the
  sandbox directory is in A (the directory has 87 tests, all other tests are in `tests/`). Command:
  `taskset -c 2,3 python3 -m pytest <files> -p no:cacheprovider -q --durations=0 --durations-min=0`, without coverage.
  `--durations-min=0` prints every phase of every test (setup, call, teardown) separately; the tables below add them up.
- **Whole-session run** (`union`): the files of A and B in one pytest process, 1,450 tests, with a small pytest plugin kept
  outside the repository that wraps `gc.collect` with a timer and records the number of objects tracked by the collector every
  50 tests. It measures the growth shown below.
- **Fixture and application cost**: a plugin kept outside the repository timed each fixture setup (sample B run); a
  stand-alone script (also outside the repository) repeated the steps of the `client` fixture 15 times on a template database
  (copy, `Settings`, `_create_app`, lifespan enter and exit, engine dispose plus `gc.collect`) and profiled `_create_app` with
  `cProfile`; `OPENARTIFACT_DATA_DIR=<scratch> python3 -m alembic upgrade head` was timed three times.
- **Coverage**: 7 files of sample A (211 tests: lanes, history_global, retry, graph_versions, loops, external_adapter,
  file_references), run twice without and twice with `coverage run -m pytest`, alternating.
- **Browser tests**: 15 files (every 10th of the 153, 104 tests), `-m e2e`, without traces, same pinning; the existing
  audit logs (`audit-final/08-...log` and `10-...log` in the scratchpad of the audit) were read for totals.
- **Static**: parameter and duplicate counts come from the collected node IDs and from the AST of the test files.
- Not a full distribution: the complete Python suite was not run (see [Not measured](#not-measured)).

### Results of the runs

| Run | Tests | Result | Wall time | Per test |
|---|--:|---|--:|--:|
| Sample A | 560 | 552 passed, 6 skipped, 2 failed | 457.6 s | 0.82 s |
| Sample B | 890 | 889 passed, 1 skipped | 454.5 s | 0.51 s |
| Union (A + B in one session) | 1,450 | 1,441 passed, 7 skipped, 2 failed | 1,080.3 s | 0.74 s |
| Coverage subset, no coverage (2 runs) | 211 | passed | 111.9 s, 113.2 s | 0.53 s |
| Coverage subset, with coverage (2 runs) | 211 | passed | 248.2 s, 244.7 s | 1.17 s |
| Browser sample | 104 | passed | 263.0 s | 2.53 s |
| Audit 2026-12-02/03, Python, coverage, 2 cores | 6,439 passed | 3 failed, 2 errors | 17,110 s | 2.66 s |
| Audit 2026-12-02/03, browser, traces, 2 cores | 1,209 passed | 5 failed | 4,652 s | 3.85 s |

The two failures in sample A (and in the union run) are two tests of `tests/test_node_texts.py` (label length rules of
the `repeat_hint_after` setting); they fail on this commit without any change of this branch and are not touched here.

## 1. Where the time goes per phase (Python tests)

| Phase | Split sessions A + B (1,450 tests) | Share | One session (union) | Share |
|---|--:|--:|--:|--:|
| Setup | 223.1 s | 24.6 % | 218.0 s | 20.3 % |
| Call (the test itself) | 245.2 s | 27.0 % | 239.6 s | 22.3 % |
| Teardown | 438.4 s | 48.4 % | 614.9 s | 57.3 % |
| Sum | 906.7 s | | 1,072.6 s | |

Per test: median setup 0.04 s (p90 0.35 s), median call 0.01 s, median teardown 0.30 s (p90 0.45 s) in the split
sessions; median teardown 0.45 s in the union session.

Two kinds of tests (split sessions, by setup of at least 0.2 s):

| Kind | Tests | Setup s | Call s | Teardown s |
|---|--:|--:|--:|--:|
| Setup of 0.2 s or more (uses `client`, a migration, a server) | 471 | 207.7 | 207.6 | 175.7 |
| Setup under 0.2 s (logic, no application) | 980 | 15.4 | 37.7 | 262.7 |

The 980 tests without an application spend 262.7 of 315.8 s (83 %) in teardown. The pure-logic files probed alone
(`test_loops.py` and `test_effects.py`, 95 tests, 13.3 s in total) spent 11.06 s in `gc.collect` (0.116 s per call,
83 %); the file `test_lanes.py` (26 tests using `client`, 25.2 s) spent 4.89 s (0.188 s per call, 19 %).

### Growth of the cost of `gc.collect` during a session

`clean_engine` (autouse, `tests/conftest.py`) calls `gc.collect()` after every test, a full collection of every
generation. The cost depends on the number of objects the interpreter tracks, and that number grows during the session
(about 390 objects per test; the cause was not investigated).

| Tests done in the session | Mean `gc.collect()` s per test | Objects tracked by the collector |
|--:|--:|--:|
| 50 | 0.213 | 455 387 |
| 100 | 0.206 | 501 213 |
| 150 | 0.343 | 611 736 |
| 300 | 0.288 | 619 775 |
| 500 | 0.368 | 669 380 |
| 700 | 0.358 | 735 156 |
| 800 | 0.484 | 998 672 |
| 1000 | 0.562 | 974 618 |
| 1200 | 0.506 | 979 722 |
| 1400 | 0.585 | 1 036 571 |
| 1450 | 0.591 | 1 003 748 |

Mean per call over the whole union run: 0.42 s (608 s in 1,450 calls, 56 % of the 1,080 s). A straight line through the
29 measured points (one per 50 tests) gives 0.236 s plus 0.245 ms per test already run. This line is an extrapolation
beyond the measured range (1,450 tests); the 6,546-test session was not measured, so the figures of the next paragraph are
a model, not a result.

Model for a serial run of all 6,546 tests: non-collector time 0.32 s per test (union run: (1,072.6 - 608.2) / 1,450) gives
2,100 s; the collector gives about 6,800 s (mean call 1.03 s); total about 8,900 s (148 min) without coverage. The
audit log implies 17,110 s / 2.18 = 7,850 s (131 min) without coverage, so the model is the same order of magnitude and a
little too high (the growth may flatten); the sample means (0.51 to 0.82 s per test, 56 to 89 min for 6,546 tests)
are too low because they leave out the growth.

## 2. Application start, migration and fixtures per test

What the fixtures of `tests/conftest.py` do for one test that uses `client` (15 repetitions, mean per test, template
database already built):

| Step | ms | Where |
|---|--:|---|
| Copy of the head template into `tmp_path` | 0.5 | `migrated_settings` -> `at_revision("head")` (3 ms when timed alone on a 643 kB file) |
| `Settings(...)` | 2 | `settings` |
| `_create_app(settings)` | 266 | `client`; under the profiler 0.65 s of which 140 `add_api_route` calls 0.36 s and `build_mcp` (57 tools, pydantic models) 0.28 s |
| Lifespan start (`TestClient.__enter__`) | 99 | `client` |
| Lifespan stop (`TestClient.__exit__`) | 14 | `client` |
| `dispose_engine` + `gc.collect` | 143 | `clean_engine` (the collector part grows during a session, see above) |
| Sum | about 525 | |

Per fixture, summed over sample B (890 tests, plugin timer): `client` 101 uses, 331 ms each (33.5 s); a file-local `api`
fixture 71 uses, 510 ms (36.2 s); a file-local `db` fixture 291 uses, 43 ms (12.6 s); `migrated_settings` 469 uses,
7 ms (3.2 s); `postgres_admin_url` once, 5.96 s (starts a throw-away docker container); `settings` 2 ms.

Migration:

- `alembic upgrade head` on an empty database: 3.31 s, 3.25 s, 3.23 s (101 revision files), including starting Python.
- Built once per session and per revision by `_revision_template` (first test of a session: 3.65 s and 3.41 s of setup in
  A and B). Every later test copies the file. So the "migrate per test" cost that card #439 describes **is not paid any
  more**; what is left per `client` test is the construction and start of the application.
- Tests of a migration step (`test_migration_00NN_...`): 85 functions in the repository, about 2.5 s each in the call
  phase (9 sampled: 18.6 s of call, 2.07 to 2.66 s each), because `command.upgrade`/`downgrade` runs inside the test.
  Together about 3.5 min per serial run (85 x 2.5 s, extrapolated from the 9).

Number of tests per fixture use (AST of the test functions, not counting fixtures defined in test files): of 4,320
test functions, 992 take `client`, 115 `migrated_settings`, 94 `at_revision`, 19 `unmigrated_settings`, 27 `published`,
18 `settings`; 3,113 take none of these. In the sample 471 of 1,450 tests (32 %) have a setup over 0.2 s.

Browser tests (`tests/e2e/conftest.py`), sample of 104 tests:

| Item | Measure |
|---|---|
| Start of one server (`_serve`: `alembic upgrade head` as a subprocess, `uvicorn`, wait for `/health`) | 6.3 s each (`base_url` 6.33 s, `agents_url` 2 uses 12.65 s) |
| `_serve` call sites in `tests/e2e` | 12 (two in `conftest.py`, ten in test files) |
| Bound for server starts in a full browser run | 12 x 6.3 s = 76 s of 4,652 s (1.6 %) |
| `playwright` fixture, `browser`, context, page | 0.36 s once, 0.08 s once, 6 ms and 38 ms per test |
| `api` fixture (empties the server before each test: about 25 HTTP calls) | 0.275 s per test in the timed run (measured again with a larger sample in [section 4](#the-reset-of-the-api-fixture-card-469): 0.157 s, and 0.067 s after the change) |
| `signed_in` (files with a login) | 0.5 s per use |
| Phases of the 104 tests | setup 46.0 s (17.6 %), call 199.5 s (76.1 %), teardown 16.6 s (6.3 %) |
| Median test | 2.32 s; call median 1.87 s; setup median 0.20 s; teardown median 0.14 s |

The slowest setups are the first test of a file that starts a server (14.6 s: server plus login) and one test with
7.8 s (a second server).

## 3. Distribution of the durations (Python, 1,450 sampled tests, split sessions)

Time per test = setup + call + teardown.

| Threshold | Tests | Share | Time in these tests |
|---|--:|--:|--:|
| over 0.1 s | 1,443 | 99.5 % | 906.7 s |
| over 0.5 s | 498 | 34 % | 633.8 s |
| over 1 s | 307 | 21 % | 470.7 s |
| over 5 s | 2 | 0.1 % | 11.5 s |
| over 30 s | 0 | 0 % | 0 s |

Call phase only: over 0.1 s 418 tests (234.4 s), over 0.5 s 166 (165.5 s), over 1 s 67 (98.4 s), over 2 s 8 (21.5 s),
over 5 s none. In the union run (collector at its largest) 369 tests are over 1 s and one is over 5 s.
Median 0.35 s, p90 1.35 s, p99 2.82 s, maximum 6.41 s (`test_postgres_runner.py::test_rows_come_back...`, 6.01 s of it the
one-time docker Postgres start).

### The 30 most expensive files of the sample (56 files)

Totals over the split sessions; "s/test" is the mean. Mean per file 16.2 s, median 12.0 s, maximum 109.7 s.

| # | File | Tests | Total s | Setup s | Call s | Teardown s | s/test |
|--:|---|--:|--:|--:|--:|--:|--:|
| 1 | `test_sqlite_shadow.py` | 311 | 109.7 | 14.0 | 2.5 | 93.1 | 0.35 |
| 2 | `test_tasks.py` | 70 | 68.0 | 22.9 | 11.1 | 34.0 | 0.97 |
| 3 | `test_repeat.py` | 69 | 54.7 | 8.4 | 24.5 | 21.9 | 0.79 |
| 4 | `test_assistant_routes.py` | 22 | 41.0 | 19.2 | 14.5 | 7.2 | 1.86 |
| 5 | `test_handbook_examples_lazy_agent.py` | 16 | 33.4 | 5.6 | 19.0 | 8.8 | 2.09 |
| 6 | `test_postgres_runner.py` | 64 | 28.1 | 7.2 | 3.7 | 17.2 | 0.44 |
| 7 | `test_github_postgres_graph.py` | 33 | 28.1 | 10.1 | 7.9 | 10.1 | 0.85 |
| 8 | `test_assistant_tools_start.py` | 20 | 26.9 | 17.0 | 3.3 | 6.6 | 1.35 |
| 9 | `test_lanes.py` | 26 | 26.1 | 8.1 | 8.5 | 9.5 | 1.01 |
| 10 | `test_history_global.py` | 27 | 25.6 | 8.8 | 7.2 | 9.6 | 0.95 |
| 11 | `test_personal_settings.py` | 21 | 25.3 | 6.4 | 8.4 | 10.5 | 1.21 |
| 12 | `test_activity.py` | 23 | 23.3 | 9.7 | 8.6 | 5.0 | 1.01 |
| 13 | `test_execution_flow.py` | 18 | 23.0 | 5.4 | 12.2 | 5.3 | 1.28 |
| 14 | `test_workbench_admin.py` | 15 | 22.7 | 4.4 | 10.1 | 8.2 | 1.51 |
| 15 | `test_graph_versions.py` | 17 | 20.6 | 5.5 | 9.5 | 5.7 | 1.21 |
| 16 | `test_retry.py` | 24 | 20.3 | 3.0 | 6.6 | 10.6 | 0.84 |
| 17 | `test_assistant_tools_definitions.py` | 16 | 19.7 | 11.9 | 2.9 | 4.9 | 1.23 |
| 18 | `test_agent_options.py` | 13 | 16.3 | 6.1 | 7.6 | 2.7 | 1.26 |
| 19 | `test_dry_run_standalone.py` | 12 | 16.2 | 3.8 | 8.7 | 3.7 | 1.35 |
| 20 | `test_assistant_card_tools.py` | 8 | 16.0 | 7.7 | 5.9 | 2.4 | 2.00 |
| 21 | `test_board_tools.py` | 14 | 15.9 | 4.5 | 7.2 | 4.2 | 1.14 |
| 22 | `test_error_output_sync.py` | 15 | 15.7 | 5.0 | 6.0 | 4.7 | 1.05 |
| 23 | `test_ui_layout.py` | 25 | 15.3 | 2.8 | 4.0 | 8.6 | 0.61 |
| 24 | `test_run_limits.py` | 10 | 15.1 | 2.4 | 8.4 | 4.3 | 1.51 |
| 25 | `test_loops.py` | 49 | 14.3 | 0.0 | 0.0 | 14.3 | 0.29 |
| 26 | `test_on_failure.py` | 13 | 14.3 | 4.4 | 5.6 | 4.3 | 1.10 |
| 27 | `test_file_references.py` | 31 | 13.8 | 2.7 | 3.1 | 8.0 | 0.45 |
| 28 | `test_artifact_changes.py` | 14 | 12.8 | 4.7 | 4.8 | 3.3 | 0.91 |
| 29 | `test_i18n.py` | 16 | 11.3 | 1.7 | 5.1 | 4.5 | 0.71 |
| 30 | `test_runtimes_api.py` | 9 | 11.2 | 2.4 | 4.2 | 4.5 | 1.24 |

The file `test_sqlite_shadow.py` (311 tests, 110 s) spends 93 s of it in teardown. The sample has 56 of 281 files; the
other 225 were not run and may hold more expensive files (see [Not measured](#not-measured)).

### The 30 most expensive tests of the sample

| # | Test | Total s | Setup s | Call s | Teardown s |
|--:|---|--:|--:|--:|--:|
| 1 | `test_postgres_runner.py::test_rows_come_back_as_a_list_of_objects_with_json_values` | 6.41 | 6.01 | 0.07 | 0.33 |
| 2 | `test_assistant_routes.py::test_a_message_with_confirm_start_holds_a_token_for_its_run_only` | 5.09 | 0.91 | 3.81 | 0.37 |
| 3 | `test_agent_options.py::test_the_switches_are_saved_with_the_draft` | 4.41 | 3.65 | 0.58 | 0.18 |
| 4 | `test_activity.py::test_creating_an_artifact_records_who_created_it_and_in_which_lane` | 3.73 | 3.41 | 0.10 | 0.22 |
| 5 | `test_repeat.py::test_stopping_a_run_in_the_middle_of_the_loop_ends_it_and_no_later_round_st...` | 3.42 | 0.36 | 2.64 | 0.42 |
| 6 | `test_assistant_card_tools.py::test_every_board_write_call_spends_the_budget_and_the_31st_is_refused` | 3.32 | 1.01 | 2.07 | 0.24 |
| 7 | `test_run_limits.py::test_migration_0034_adds_the_settings_and_the_kind_and_goes_back` | 3.15 | 0.00 | 2.66 | 0.49 |
| 8 | `test_dry_run_standalone.py::test_migration_0068_adds_the_column_and_keeps_every_card_and_what_hangs_on_it` | 3.01 | 0.00 | 2.65 | 0.36 |
| 9 | `test_history_global.py::test_migration_0025_adds_the_indexes_and_goes_down_and_up` | 2.97 | 0.00 | 2.56 | 0.41 |
| 10 | `test_graph_versions.py::test_migration_0057_keeps_the_graphs_and_the_downgrade_drops_the_versions` | 2.97 | 0.00 | 2.56 | 0.41 |
| 11 | `test_github_postgres_graph.py::test_migration_0036_allows_the_new_kinds_and_the_downgrade_removes_them_wit...` | 2.92 | 0.00 | 2.53 | 0.39 |
| 12 | `test_assistant_card_tools.py::test_the_mcp_channel_keeps_its_limit_of_fifty_and_its_results` | 2.89 | 0.95 | 1.64 | 0.30 |
| 13 | `test_assistant_routes.py::test_delete_refuses_a_running_session_and_removes_a_finished_one` | 2.87 | 0.92 | 1.61 | 0.34 |
| 14 | `test_assistant_routes.py::test_start_and_confirm_start_are_security_events` | 2.84 | 0.92 | 1.59 | 0.33 |
| 15 | `test_assistant_routes.py::test_a_second_start_while_one_runs_is_409_and_a_message_too` | 2.83 | 0.91 | 1.59 | 0.33 |
| 16 | `test_assistant_routes.py::test_confirm_start_grants_exactly_one_start_to_a_running_session` | 2.82 | 0.92 | 1.57 | 0.33 |
| 17 | `test_workbench_admin.py::test_the_workbench_of_a_card_archived_longer_ago_than_the_days_is_cleaned_a...` | 2.52 | 0.34 | 1.64 | 0.54 |
| 18 | `test_assistant_routes.py::test_confirm_start_in_a_message_is_a_boolean_and_not_for_a_bearer` | 2.47 | 0.94 | 1.18 | 0.35 |
| 19 | `test_assistant_card_tools.py::test_a_refused_board_call_counts_and_board_and_registry_writes_share_one_bu...` | 2.42 | 0.94 | 1.18 | 0.30 |
| 20 | `test_assistant_routes.py::test_the_paths_are_not_on_v1_nor_in_the_mcp_server` | 2.41 | 0.91 | 1.24 | 0.26 |
| 21 | `test_handbook_examples_lazy_agent.py::test_the_limit_of_the_repeat_node_ends_with_the_comment_of_the_page` | 2.38 | 0.36 | 1.41 | 0.61 |
| 22 | `test_assistant_tools_start.py::test_a_refused_confirmed_message_leaves_no_token` | 2.38 | 0.95 | 1.07 | 0.36 |
| 23 | `test_handbook_examples_lazy_agent.py::test_the_prompt_the_model_receives_holds_the_card_between_the_markers` | 2.36 | 0.37 | 1.42 | 0.57 |
| 24 | `test_repeat.py::test_scenario_c_limit_without_a_connection_fails_the_node_with_limit_reache...` | 2.34 | 0.33 | 1.58 | 0.43 |
| 25 | `test_repeat.py::test_scenario_c_without_a_measure_the_loop_ends_after_five_rounds_through_l...` | 2.33 | 0.34 | 1.57 | 0.42 |
| 26 | `test_tasks.py::test_many_reorders_keep_a_consistent_order_and_resync_when_renumbered` | 2.32 | 0.34 | 1.48 | 0.50 |
| 27 | `test_handbook_examples_lazy_agent.py::test_a_lazy_round_is_caught_by_the_if_and_repeated_and_a_round_with_work_pa...` | 2.32 | 0.39 | 1.45 | 0.48 |
| 28 | `test_handbook_examples_lazy_agent.py::test_a_repeat_node_without_a_connection_at_limit_fails_with_its_own_message` | 2.30 | 0.38 | 1.38 | 0.54 |
| 29 | `test_handbook_examples_lazy_agent.py::test_with_else_led_to_the_next_round_a_run_that_cannot_be_read_counts_as_lazy` | 2.30 | 0.37 | 1.35 | 0.58 |
| 30 | `test_execution_flow.py::test_the_openapi_describes_the_flow` | 2.30 | 0.34 | 1.68 | 0.28 |

Setup values of 0.9 to 1.0 s (assistant test files) are file-local fixtures on top of `client`; 2.5 to 2.7 s of call is
the migration step (`command.upgrade`/`downgrade`). The node IDs of `test_assistant_routes.py` carry `[chromium]` (21
of its 22 tests; 42 of the 6,546 Python tests in all): pytest-playwright adds the `browser_name` parameter, probably
because the file names a fixture `browser`; they are not browser tests. Not investigated further.

## 4. Browser tests

### The audit logs

`audit-final/10-E2E_browser_tests.log` (2026-12-03, serial, two cores, `--tracing retain-on-failure`): 1,209 passed and
5 failed in 4,652.17 s (1:17:32), which is 3.85 s per test. The log is a `-v` log without per-test times, so a duration
per file cannot be read from it; the same holds for `08-Python_tests_with_coverage.log` (6,439 passed, 3 failed, 2 errors
in 17,110.70 s = 2.66 s per test). Start and end of each section are in `audit.md`: Python 23:44:54 to 04:30:34, browser
04:30:38 to 05:48:15. Counts instead:

- 1,214 browser tests in 153 files; median 6 tests per file; the five largest files: `test_executions.py` 39,
  `test_editor.py` 37, `test_dialog.py` 34, `test_ui_catalog.py` 34, `test_stage_geometry.py` 27.
- Per-test mean of the sample (without traces): 2.53 s, against 3.85 s in the audit (traces, a busy machine); the
  difference was not separated into its causes.

### Own sample (104 tests, 15 files)

| # | File | Tests | Total s | Setup s | Call s | Teardown s | s/test |
|--:|---|--:|--:|--:|--:|--:|--:|
| 1 | `test_drag_shape.py` | 16 | 40.7 | 3.6 | 34.8 | 2.3 | 2.54 |
| 2 | `test_graph_interaction.py` | 12 | 27.7 | 2.2 | 23.7 | 1.7 | 2.31 |
| 3 | `test_agent_editor_layout.py` | 4 | 22.6 | 16.3 | 5.5 | 0.8 | 5.65 |
| 4 | `test_copy_button.py` | 10 | 22.6 | 2.2 | 18.6 | 1.8 | 2.26 |
| 5 | `test_lane_collapse_reorder.py` | 8 | 22.2 | 1.7 | 19.3 | 1.2 | 2.77 |
| 6 | `test_assistant_settings.py` | 4 | 21.1 | 9.7 | 10.6 | 0.8 | 5.28 |
| 7 | `test_card_labels.py` | 7 | 20.8 | 1.4 | 18.4 | 1.0 | 2.98 |
| 8 | `test_observe_ui.py` | 9 | 19.3 | 1.9 | 16.1 | 1.3 | 2.14 |
| 9 | `test_tool_edges.py` | 8 | 14.3 | 1.4 | 11.7 | 1.1 | 1.78 |
| 10 | `test_publication_popup.py` | 9 | 14.0 | 1.6 | 11.2 | 1.3 | 1.56 |
| 11 | `test_approval.py` | 3 | 9.8 | 1.1 | 8.3 | 0.4 | 3.26 |
| 12 | `test_execution_back.py` | 5 | 9.4 | 0.9 | 7.7 | 0.7 | 1.88 |
| 13 | `test_rule_move_ui.py` | 3 | 7.1 | 0.5 | 6.1 | 0.4 | 2.36 |
| 14 | `test_management_pager.py` | 2 | 5.7 | 0.5 | 3.8 | 1.4 | 2.83 |
| 15 | `test_guards_page.py` | 4 | 5.0 | 0.8 | 3.7 | 0.6 | 1.25 |

The 10 slowest browser tests of the sample:

| # | Test | Total s | Setup s | Call s | Teardown s |
|--:|---|--:|--:|--:|--:|
| 1 | `test_agent_editor_layout.py::test_seven_versions_show_the_newest_two_and_the_first_and_fold_the_four_bet...` | 16.58 | 14.56 | 1.86 | 0.16 |
| 2 | `test_assistant_settings.py::test_the_assistant_is_set_saved_refused_at_the_field_and_is_there_after_a_r...` | 11.61 | 7.81 | 3.65 | 0.15 |
| 3 | `test_card_labels.py::test_show_on_card_decides_which_labels_are_chips_and_the_dialog_shows_all` | 5.23 | 0.20 | 4.89 | 0.14 |
| 4 | `test_assistant_settings.py::test_the_accordion_switches_are_derived_from_the_single_tools` | 4.99 | 0.65 | 4.20 | 0.14 |
| 5 | `test_card_labels.py::test_the_grip_orders_the_labels_by_keyboard_and_pointer_and_the_order_stays` | 4.71 | 0.21 | 4.35 | 0.15 |
| 6 | `test_lane_collapse_reorder.py::test_pinned_cards_stay_on_top_for_the_icons_too` | 4.49 | 0.21 | 4.13 | 0.15 |
| 7 | `test_approval.py::test_the_window_has_reject_and_approve_and_no_target_and_approving_takes_th...` | 4.15 | 0.63 | 3.38 | 0.14 |
| 8 | `test_copy_button.py::test_the_button_ticks_for_a_moment_and_says_copied` | 3.63 | 0.20 | 3.29 | 0.14 |
| 9 | `test_drag_shape.py::test_the_ghost_changes_its_size_at_the_border_of_a_collapsed_lane_and_back` | 3.57 | 0.22 | 3.21 | 0.14 |
| 10 | `test_lane_collapse_reorder.py::test_the_icons_and_the_cards_are_one_order_in_both_directions` | 3.41 | 0.23 | 3.04 | 0.14 |

### The reset of the `api` fixture (card #469)

What the fixture did before each test: a new `httpx.Client`, then 25 HTTP calls on the shared server (the card rules, the cards, the artifact
fields, the personal settings with the sort rules and the lane headers, the lanes, the card states and labels, the pipelines and actions, the
guards, the agents), each of them a read of the part and a write or delete only where the part was not clean. Method of the numbers below: a
plugin outside the repository wraps `httpx.Client.send` while the fixture runs and records every call with its step and its duration; the
same 41 files (355 tests, of them 338 with the shared `api`) in the same order, `taskset -c 0,1`, two runs per state. The tests whose file has
its own `api` fixture (`test_agents`, `test_card_source`, `test_dry_run_stop`, `test_executions`, `test_execution_queue`, `test_persist_policy`
and the files that import it) are not in these numbers: they have their own, shorter reset on another server.

| Per test, mean of the shared `api` (338 tests, 39 files) | Before | After |
|---|--:|--:|
| Time of the fixture, run 1 / run 2 | 157.4 / 156.4 ms | 66.4 / 66.7 ms |
| Median, run 1 / run 2 | 147.7 / 146.8 ms | 42.8 / 44.2 ms |
| 90th percentile, run 1 / run 2 | 184.6 / 184.0 ms | 135.3 / 132.8 ms |
| HTTP calls | 25.2 | 8.7 |
| Sum over the 338 tests, run 1 / run 2 | 53.2 / 52.9 s | 22.5 / 22.5 s |
| Wall time of the 355 tests, run 1 / run 2 | 909.6 / 902.5 s | 877.8 / 876.3 s |
| Paired per test (run 2): saving | | mean 89.7 ms, standard deviation 29.8 ms, one test slower of 338 |

The spread between the two runs of a state is 1 ms (0.6 %) in the mean and up to 2.5 ms in the 90th percentile; the earlier figure of 0.275 s
(104 tests, 15 files) came from a sample with the files that have their own `api` and from a run with a busier machine, and is not
comparable with these. The wall time of the whole run also holds the browser's own noise, so its difference (about 30 s, 3 %) is the rougher number; the sum of the
fixture is the exact one: 30.5 s less over 338 tests.

| Step (mean per test) | Calls before | ms before | Calls after | ms after |
|---|--:|--:|--:|--:|
| Card rules (board and three lanes) | 4.12 | 36.2 | 0.89 | 8.1 |
| Lanes (titles, style, folded, order) | 7.32 | 24.4 | 1.67 | 6.4 |
| Personal settings, sort rules, lane headers | 3.00 | 21.5 | 0.29 | 3.1 |
| Pipelines and actions (read and delete) | 2.81 | 10.1 | 2.04 | 10.2 |
| Card list | 1.00 | 9.8 | 0.45 | 6.8 |
| Unarchive and stop of a card | 0.97 | 5.6 | 0.97 | 5.7 |
| Delete of a card | 0.91 | 4.9 | 0.91 | 5.0 |
| Artifact fields | 1.00 | 5.6 | 0.01 | 0.1 |
| Agents | 1.02 | 3.9 | 0.64 | 2.7 |
| Guards | 1.06 | 3.8 | 0.67 | 2.7 |
| Card states | 1.00 | 3.5 | 0.10 | 0.4 |
| Card labels | 1.00 | 3.1 | 0.10 | 0.3 |
| HTTP, sum | 25.2 | 132.5 | 8.7 | 51.5 |
| Not HTTP (the client, and after the change the two reads of the database) | | 24.5 | | 15.0 |

What was changed (`tests/e2e/reset.py`, `tests/e2e/conftest.py`):

- **A step runs only when its tables changed.** The fixture reads the server's own database (read only, `sqlite3`, one snapshot, 29
  tables, 1.4 ms on an empty database) before the steps and after them. A step is skipped when all of its tables are byte for byte what
  the last complete reset left; a step whose tables differ runs exactly as before; the first reset of a server and the one after a reset that
  failed half way know nothing and run every step. Most tests change the cards and nothing else (the cards step runs in 45 % of the tests, the
  rules step in 22 %, the personal settings in 10 %, the card states and labels in 10 %, artifact fields in 1 %; the agents and guards steps
  in about 65 %, because their table list shares `definition_changes` with the pipelines on purpose, a margin that costs about 4 ms). The cost of the
  step with data in it (deleting pipelines and cards) is unchanged.
- **`httpx.Client(verify=False)`:** the client of the fixture talks plain http to `127.0.0.1`; creating the TLS context reads the certificate
  bundle and took 18.3 ms of the 157 (0.33 ms with `verify=False`, measured in a loop of 50).
- **No second read when no step ran:** the fingerprint of the clean state is then the one that is already known.

That every test sees the same start was shown three ways. (1) `tests/e2e/test_api_reset.py` (18 tests, 13 s, no browser) makes each of 12
parts dirty on its own (rules, cards with an archived one, artifact fields, the settings, the lanes, a deleted default lane, states, labels,
pipelines, actions, guards, agents), runs the reset and compares the board with the start: three lanes with their titles, style, folded state
and order, no rules, one card state `Open` under `Status`, no label, field, card, pipeline, action, guard or agent, the personal settings, the sort
rules and the lane headers as they were; it asserts that the step of the part ran, that nothing runs after a test that changed nothing, that
a test that made one card runs the cards step only, and that secrets and providers are not touched (as before). Wrong table lists were tried: the
test fails for each. (2) A shadow run over the sample (not committed): after the new reset of every one of 298 tests, the complete old reset was
run and the board (the API view of the 15 parts) and the tables compared (the code of that run was the one of the change without the last two
small items, which do not touch the steps): 0 differences in the board, and the complete reset changed no table
(298 of 298). (3) The outcomes of every test of the sample, nodeid by nodeid, in two runs before and two after: the same 355 tests, all
passed in one run of each state, and in the other run of each state one test of two unrelated flaky ones failed (see below).

Differences that remain, to be seen: the `security_events` table (the audit of mutating calls) gets one row less per skipped write, because
the reset no longer writes the settings of a clean board; no browser test reads it (the shared server has no test of it). The card numbers
and the ids of the default lanes are as before.

Estimate for a full run (not measured as a whole): about 980 of the 1,249 browser tests use the shared `api` (1,031 are in files that do);
90 ms x 980 is about 88 s of 4,652 s (1.9 %); the card's estimate of 340 s was 3.9 times too high for the reasons above. The reset
that remains costs about 66 ms x 980 = 65 s.

Not done, with the reason:

- **A migrated template database for `_serve`** (copy instead of `alembic upgrade head`, 3.3 to 3.8 s per server, 12 servers: about 40 s,
  0.9 %): rejected for now. The seed rows of a migration have random ids (lane and card state ids differ between two migrations), so every server
  would start with the same ids and the process-wide `LANE_IDS` of the helpers would become valid on all servers, which changes what a test with
  a second server can see; the gain is below the noise of a run. Not measured inside the suite.
- **Deleting by one request or by direct SQL on the server's file:** the API has no bulk route (and none is to be made for tests), and a write
  behind the server's back skips its cascades, its caches and its audit; not tried.
- **A cheaper listing of the empty parts (one `GET` for several):** the API has no combined read; each skipped `GET` is already 3 ms.
- **Reusing one client for the whole session:** a test can set headers or cookies on the client it gets; not tried.
- **Finer keys inside `app_settings`** (it holds the rules, the personal settings, the sort rules, the lane headers, the state title and the layout of
  the windows): the page itself writes to it, so the rules step runs in 22 % of the tests; a finer split would save at most 4 ms per test.

Two flakes seen on the way (not caused by the change, not touched): `test_editor.py::test_a_selected_connection_keeps_its_bar_so_keyboard_and_touch_can_reach_it`
failed once in a run before the change, and `test_workbench.py::test_the_node_offers_four_operations_and_shows_only_the_settings_of_the_chosen_one`
once in a run after it; the second one was run alone ten times before the change (4 failed) and eight times after it (2 failed): the test waits
until the file name is stored (`eventually(... "file_name" ...)`) and then reads the content, which is stored by a later key press.

## 5. Cost of coverage

| Subset (211 tests, 7 files) | Run 1 | Run 2 |
|---|--:|--:|
| `pytest` | 111.94 s | 113.19 s |
| `coverage run -m pytest` | 248.18 s | 244.74 s |
| Factor | 2.22 | 2.16 |

Coverage adds 0.64 s per test on this subset (configuration in `pyproject.toml`: branch coverage, `concurrency =
["greenlet", "thread"]`). The audit's with-coverage figure (17,110 s) divided by 2.2 is about 7,800 s without; seven files
are not proof of the factor for the other 274.

## 6. Parametrized cases and suspected duplicates

6,546 Python tests: 2,572 (39 %) are parametrized cases; 346 parametrized functions; 16 of them have 20 or more cases
(690 cases, 10.5 % of all tests). The three files with the most tests are almost entirely parametrized:
`test_sqlite_shadow.py` 301 of 311, `test_secret_fields_inventory.py` 128 of 131, `test_script_node.py` 119 of 194.
Browser tests: 1,214 test IDs, 1,211 of them with the `[chromium]` suffix of the browser fixture (not real parameters);
real parameters: `test_ui_catalog.py` (`test_a_button_variant_is_readable_in_every_state` 32 cases) and two themes of
the pager test.

### Parametrized cases per file (the 25 files with the most tests)

| # | File | Tests | Test functions | Parametrized cases |
|--:|---|--:|--:|--:|
| 1 | `test_sqlite_shadow.py` | 311 | 15 | 301 |
| 2 | `test_script_node.py` | 194 | 88 | 119 |
| 3 | `test_secret_fields_inventory.py` | 131 | 5 | 128 |
| 4 | `test_agent_render.py` | 86 | 31 | 61 |
| 5 | `test_http_runner.py` | 77 | 30 | 59 |
| 6 | `test_branching.py` | 74 | 32 | 45 |
| 7 | `test_github_node_writes.py` | 72 | 34 | 47 |
| 8 | `test_agent_runtime.py` | 71 | 43 | 34 |
| 9 | `test_tasks.py` | 70 | 54 | 19 |
| 10 | `test_repeat.py` | 69 | 53 | 18 |
| 11 | `test_execution_nodes.py` | 67 | 48 | 22 |
| 12 | `test_run_context.py` | 67 | 41 | 31 |
| 13 | `test_sqlite_node.py` | 66 | 18 | 51 |
| 14 | `test_script_input_files.py` | 65 | 28 | 42 |
| 15 | `test_postgres_runner.py` | 64 | 33 | 35 |
| 16 | `test_card_rule_params.py` | 58 | 15 | 51 |
| 17 | `test_security.py` | 56 | 38 | 21 |
| 18 | `test_card_source.py` | 55 | 46 | 12 |
| 19 | `test_github_node.py` | 55 | 35 | 24 |
| 20 | `test_workbench_upload.py` | 54 | 26 | 42 |
| 21 | `test_http_request_tool.py` | 54 | 28 | 33 |
| 22 | `test_graphs.py` | 52 | 32 | 22 |
| 23 | `test_loops.py` | 49 | 36 | 15 |
| 24 | `test_quota_settings.py` | 49 | 10 | 42 |
| 25 | `test_web.py` | 47 | 43 | 5 |

### Parametrized groups with the most cases

| # | Test function (one parametrized group) | Cases |
|--:|---|--:|
| 1 | `test_sqlite_shadow.py::test_no_other_way_reaches_a_base_table_or_the_inside_of_a_view` | 170 |
| 2 | `test_secret_fields_inventory.py::test_every_text_setting_refuses_a_token_shape_and_never_repeats_it` | 115 |
| 3 | `test_sqlite_shadow.py::test_no_spelling_of_a_shadow_reads_the_inside_of_a_view` | 72 |
| 4 | `test_effects.py::test_the_agreed_assignment` | 42 |
| 5 | `test_sqlite_shadow.py::test_the_engine_alone_refuses_every_shadow_even_when_the_refusal_by_na` | 36 |
| 6 | `test_menu_kinds_addable.py::test_each_menu_entry_can_be_added` | 30 |
| 7 | `test_operator_routes.py::test_a_managed_token_is_refused_on_every_route_that_manages_access_or_` | 29 |
| 8 | `test_handbook_examples_lists_loops.py::test_a_pipeline_example_gives_the_output_the_page_states` | 24 |
| 9 | `test_quota_settings.py::test_a_weight_must_be_at_least_zero_with_two_decimals_and_cannot_be_cl` | 24 |
| 10 | `test_branching.py::test_operators_that_hold` | 23 |
| 11 | `test_script_node.py::test_a_path_that_leaves_the_work_folder_or_is_not_plain_is_refused_for` | 22 |
| 12 | `test_agent_tools_graph.py::test_wrong_tool_settings_are_refused` | 21 |
| 13 | `test_sqlite_node.py::test_a_statement_that_changes_or_reaches_out_is_refused` | 21 |
| 14 | `test_sqlite_shadow.py::test_the_names_a_statement_defines_are_found_as_sqlite_reads_them` | 21 |
| 15 | `test_agent_render.py::test_values_outside_the_bounds_are_refused` | 20 |
| 16 | `test_forms.py::test_a_bad_form_is_refused_with_its_file_name` | 20 |

### Suspected duplicates (a list only, nothing changed)

- Test functions with an identical body (AST of the statements after the docstring, three statements or more): one pair:
  `test_agent_tools_graph.py::test_tool_nodes_exist_only_in_action_definitions` and
  `test_github_postgres_graph.py::test_the_new_kinds_exist_only_in_action_definitions`. Whether the assertions are
  redundant needs a reading of both. None in `tests/e2e`.
- `@pytest.mark.parametrize` lists with a repeated entry (same AST twice): none in the Python tests and none in the browser tests.
- Groups where one function covers 20 or more cases (table above): 690 cases in 16 functions, the place to look first
  for redundant cases (card #443). Their cost per case is small (`test_sqlite_shadow.py`: 0.35 s per case, nearly all of
  it teardown).

## 7. Estimates per measure (cards #439 to #443)

Every estimate uses only numbers above; "model" marks the use of the straight line of section 1, which is an
extrapolation beyond 1,450 tests.

| Card | Measure | Estimated gain | Basis |
|---|---|---|---|
| #439 | Migrated template copied per test | **None left**: the template and the copy exist (3.25 s once per revision, 3 ms per test). | `_revision_template`, section 2 |
| #439 | Share the application (build `_create_app` once per session or per file) | At most 266 ms of the 525 ms of a `client` test; in the sample 471 of 1,450 tests (32 %) use an application: 471 x 0.27 s = 127 s of 907 s (14 %). The lifespan start (99 ms) and stop (14 ms) stay unless they are shared as well. | `_create_app` timing, setup classes |
| #439 | Share fixtures that change nothing | Not derivable from the numbers except: a file-local `api` fixture costs 510 ms per use (36.2 s over 71 uses in sample B), `db` 43 ms (12.6 s over 291 uses); the template copy and `settings` are 2 to 7 ms. | fixture timer |
| #439 (not on the card) | Do not collect all generations after every test (`gc.collect()` in `clean_engine`) | **Largest single item**: 56 % of a 1,450-test session (608 of 1,080 s), 83 % in files without an application; under the model about 6,800 of 8,900 s for 6,546 tests (76 %). The call is there to name the test that leaked a connection (docstrings of `clean_engine` and `client`), so a change has to keep that check; the numbers give what it costs, not how to keep it. | section 1 |
| #440 | Run only the tests of changed files | Proportional to the files not selected. Mean file in the sample 16.2 s (median 12.0 s, maximum 109.7 s); a change touching 5 files runs about 81 s (9 % of the sample's 907 s), if the map is exact. For all 281 files at the sample mean: 76 min (no growth). The safety net (an unmapped file runs its whole area) gives back the whole area's time; its size is not in the numbers. | per-file totals |
| #441 | Split into N jobs (by duration) | Two effects. (a) Linear: 6,546 tests / N. (b) Shorter sessions cost less per test because the collector cost depends on the session length. Model, without coverage: one session 148 min; 2 jobs of 3,273 tests 52 min each (0.32 s + 0.236 s + 0.245 ms x 3,273 / 2 = 0.96 s per test); 4 jobs of 1,636 tests 21 min; 8 jobs of 818 tests 9 min. With coverage about 2.2 times (section 5). Start of a job (checkout, install, Postgres 6 s) is not in these numbers. The largest file is 110 s, so a split by duration is not limited by one file. | section 1 (model) |
| #441 | Merge the coverage data | No time measured. Coverage itself is 2.2 times the time (section 5), which the jobs spread. | section 5 |
| #442 | Browser tests: server start per file | At most 12 x 6.3 s = 76 s of 4,652 s (1.6 %) are server starts; the base server is already shared by the session. | section 2 |
| #442 | Browser tests: move tests that need no browser | A browser test costs 2.53 s (sample) to 3.85 s (audit); 76 % of the sample is the test body. Each test moved to an API or JS test saves about 2.2 to 3.6 s minus the cost of the new test (0.3 to 1 s for a `client` test, 0.04 to 0.35 s for a pure test). Moving 10 % (121 tests) saves about 270 to 440 s (6 to 9 % of 4,652 s). Which tests can move is not in the numbers. | section 4 |
| #442 | Browser tests: distribute across jobs | Linear: 4,652 s / N plus 6.3 s per server start and the browser install per job. | section 4 |
| #443 | Time limit per test, 5 s warning, 30 s failure | Today none is over 30 s; over 5 s: none in the call phase, 2 in whole-test time (a one-time Postgres container start, 6.0 s, and a one-time template build, 3.65 s). A 5 s warning fires for 0.1 % of the tests; a limit of 1 s for 21 % (307 tests, 470.7 s) on whole-test time and 4.6 % (67) on the call phase. Whether the limit counts the call or the whole test changes the answer. | section 3 |
| #443 | Report of the 50 slowest | Costs nothing: `--durations=50` prints it; the 30 slowest of the sample are in section 3. | section 3 |

## Not measured

- **The complete Python distribution** (all 281 files, 6,546 tests): a serial run takes about 56 to 148 min without
  coverage by the figures above, and the limit was 90 min of compute for the whole measurement, of which the samples and
  probes took about 70 min. The sample is 20 % of the files (22 % of the tests), so the table of the 30 most expensive
  files is the table of the sample, not of the suite.
- The suite with coverage on all tests, and the CI runner (2 vCPU, other hardware, docker Postgres service): only the
  audit log of 2026-12-02/03 exists, without per-test times.
- Per-file times of the browser tests from the audit log (not in the log); only a 104-test sample was run (15 of 153 files).
- The cause of the growth of about 390 tracked objects per test (found afterwards, see the [follow-up](#follow-up-collection-after-each-test-card-439)).
- Whether the sampled files are typical of the 225 files that were not run; the two samples differ (0.82 and 0.51 s per
  test), which is the spread to expect.
- The 2 failing tests of `test_node_texts.py` and the failures of the audit logs: not investigated (outside the card).
- Run-to-run noise beyond the two repetitions of the coverage subset (differences of 1 % and 1.4 %).

## Follow-up: collection after each test (card #439)

Measured after the change of `tests/conftest.py` (`_settled_heap` freezes the heap once per module,
`forget_framework_caches()` empties FastAPI's and SQLAlchemy's per-application caches; `clean_engine` still collects after every
test). Same method as above: the 56 files of samples A and B in one pytest process (1,452 test ids), `taskset -c 0,1` (nothing
else ran on these cores), a measurement plugin kept outside the repository (outcome and time per phase of every test, time in
`gc.collect`), two runs per variant. The "before" runs are an export of the commit before the change.

| Variant (1,452 tests, one session) | Wall time, run 1 / run 2 | Mean | gc.collect total | Teardown total | Setup / call total |
|---|--:|--:|--:|--:|--:|
| Before (full `gc.collect()` after every test) | 1,184.8 s / 1,147.8 s | 1,166.3 s | 668.1 s / 649.4 s | 677.7 s / 658.4 s | 229.3, 225.4 s / 258.4, 249.3 s |
| Freeze per module + FastAPI caches emptied (first commit) | 569.6 s / 582.1 s | 575.9 s | 55.7 s / 59.2 s | 64.5 s / 68.5 s | 231.4, 234.0 s / 264.9, 271.1 s |
| Final (also the ORM mappers' compiled caches emptied) | 552.1 s / 554.9 s | 553.5 s | 39.8 s / 36.9 s | 49.0 s / 46.9 s | 231.7, 231.8 s / 262.7, 267.7 s |
| Only the freeze (no cache emptied; run on the commit of the second row), one run | 586.9 s | | 65.5 s | 74.2 s | 232.0 s / 267.5 s |
| Only FastAPI's caches emptied (no freeze, no mapper caches), one run | 1,144.5 s | | 633.8 s | 643.4 s | 227.9 s / 253.6 s |

Spread: before 3.2 % between the two runs, final 0.5 %. The session needs 52.5 % less time (1,166 s to 554 s); the
collector part falls from 658.8 s (mean of two) to 38.4 s. Setup is unchanged (227.4 s before, 231.8 s final); the call phase is 253.9 s
before and 265.2 s in the final runs (+4 %, more than the spread of the before runs, 3.6 %; not explained).

Mean time of one `gc.collect()` per 50-test block, before and final (run 1; the objects column is what the collector
tracks, so after the freeze it counts only what the module created):

| Tests done | Before ms | Before objects | Final ms | Final objects |
|--:|--:|--:|--:|--:|
| 50 | 230.9 | 455,000 | 53.5 | 0 |
| 300 | 311.4 | 621,000 | 24.3 | 0 |
| 800 | 529.0 | 1,001,000 | 40.2 | 78,000 |
| 1,000 | 634.2 | 979,000 | 38.0 | 0 |
| 1,450 | 647.4 | 1,023,000 | 42.9 | 0 |

The tracked objects of the "before" runs grow by only 4 % from test 800 to test 1,400 (1,001,000, 979,000 at 1,000,
984,000 at 1,200, 1,045,000 at 1,400), so the straight line of section 1 (0.245 ms per test already run) overstates the cost of
a longer session.

**Same tests, same results.** All 1,452 node ids of the five variants have the same outcome in setup, call and teardown as the
first "before" run (1,443 passed, 7 skipped, 2 failed: the two label-length tests of `test_node_texts.py`, as before); 0 differences
in every pair.

Cause of the growth (the 390 objects per test). Counting the tracked objects by type after a full collection, per file, and
following the references of the retained objects to a module: 

| What is kept | Held by | Objects |
|---|---|--:|
| The compiled insert and update statements of each model class (`Mapper._compiled_cache`, LRU of 500 entries), keyed by the dialect of the engine; every test has an engine and so a dialect, which pins its type memos (`String`, `Text`, `Integer`, `BindParameter`, ...) | SQLAlchemy 2.1.9, module-level mappers | `test_repeat.py` + `test_tasks.py` (139 tests): `String` 6,628 before, 233 after emptying; objects added during the two files: 37,149 `dict` and 25,649 `tuple` before, 3,847 and 5,004 after |
| The endpoint and dependency functions of every application (three `lru_cache` of 4,096 entries, keyed by the function) | FastAPI 0.165.0 | 420 `_CallIdentity` and about 1,250 objects per application (loop of 20 applications: 1,251 per application, 4 after `cache_clear`); `_CallIdentity` 11,596 in the two files before |
| Not examined | | the largest step of one file is `test_name_resolution.py` with 176,847 objects (lists, dicts, tuples, cells); the 55 file boundaries of the session add 659,296 in total, from all causes |

Both caches fill until they are full and are bounded; they are a property of the libraries (a process has one engine and one
application), not an error of the application. Emptying the FastAPI caches alone lowers the tracked objects by about 35,000 (455,000
to 420,000 at 50 tests, 1,023,000 to 988,000 at 1,450) and saves no time without the freeze.

Coverage, subset of 7 files (211 tests), two runs each, alternating, not the session above (it has too few tests to say anything
about the growth):

| Variant | Without coverage | With coverage | Ratio | gc.collect total without / with |
|---|--:|--:|--:|--:|
| Before | 123.3 s, 122.7 s | 267.6 s, 287.3 s | 2.17, 2.34 | 47.8, 47.2 s / 46.7, 52.6 s |
| Freeze + FastAPI caches | 82.5 s, 79.4 s | 237.4 s, 239.0 s | 2.88, 3.01 | 6.7, 6.9 s / 7.7, 8.6 s |
| Final | 80.8 s, 80.7 s | 229.3 s, 224.5 s | 2.84, 2.78 | 5.7, 5.8 s / 5.7, 5.6 s |

With coverage the time of the test bodies and setups doubles (setup + call 68.6 s without, 201.7 to 215.2 s with) and the collector part stays
the same, so the gain in seconds is the same with and without coverage (about 42 s of 123 s without, 38 to 63 s of 268 to 287 s with),
while the ratio between the two grows from 2.2 to 2.8.

Sharing the application between tests (building `_create_app` once) was not changed: see the card. `_create_app(settings)`
closes over the settings of the test (its own `tmp_path` database), 127 test files build their own application 203 times with
changed settings, and the services, the event bus and the lifespan hold per-application state.

