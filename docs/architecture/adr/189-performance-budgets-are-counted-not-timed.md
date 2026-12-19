# ADR-189: Performance budgets are counted, not timed

**Status:** Accepted  
**Date:** 2026-12-19  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `tests/perf_budget.json`, `tests/perf_budget_support.py`, `tests/test_perf_budget_sql.py`, `tests/test_perf_budget_pages.py`, `tests/test_perf_budget_rules.py`, `ModuleGraph.stats` in `openartifact/web/static.py`  
**Affected chapters:** guide [Testing](../../guides/testing.md#performance-budgets)

### 1. Title

How does the performance initiative keep what it gains, without a test that fails on a slow machine?

### 2. Context

The initiative (about 0.1 s perceived load) is measured on the owner's real path: a browser, an SSH tunnel, HTTP/1.1. On that path the cost of a page is the number of requests, the bytes and the length of the chain of modules, and on the server the number of SQL statements a request runs. Wall-clock time is the result of these on one machine at one moment; a limit on it fails on a loaded CI runner and passes on a fast one, and it says nothing about the cause. The values that cause it are the same on every machine.

### 3. Decision

1. **What is counted** (all in process, no browser, no clock), in the core tier:
   - the **SQL statements** a request runs (`before_cursor_execute` of the engine), for the endpoints the main pages call when they open: the board, the editors, the lists and the settings;
   - for the **module graph** of each main page (`ModuleGraph.stats` over the module scripts of the rendered page): the number of modules, their bytes together and the depth (the levels of imports a browser walks);
   - the **size of the HTML** of each main page, as rendered in process.
2. **Ceilings** are kept in one file, `tests/perf_budget.json`, one number per value. A ceiling is today's value, with at most 10 percent headroom for SQL statements and 5 percent for modules, bytes and HTML (rounded up). The `chunks` section (the closure of each `import()` target) gets the same 5 percent headroom as the modules. An endpoint that does not depend on the number of rows (flat) also runs with 3 and with 30 rows and must run the same statements. A list that asks the database once per row (N+1) has a ceiling and no test of independence until a slice makes it flat; that slice adds the test.
3. **The ratchet.** A test fails when a value is above its ceiling, and also when a ceiling is above the highest the headroom allows for the value. So a pull request that makes a value smaller lowers its ceiling in the same pull request. **Raising a ceiling is allowed only by editing the file on purpose and stating the reason in the commit message** (what the change buys, and why it cannot be cheaper). A value without a ceiling and a ceiling without a value fail too, so a new page or endpoint is added to the file with its first count.
4. **Wall-clock timings never gate CI.** They stay a manual or nightly report (the measurements of the initiative, [the time report](../../guides/test-time-report.md)), read by a person. The slow-test warning of `tests/time_limits.py` stays a warning.

### 4. Consequences

- A regression of a count (a new query in a loop, a feature that comes into the critical module graph, a template that grows) fails in the pull request that causes it, on any machine, with the key and the numbers in the message.
- The seed of a test is part of the value: the SQL counts are for the seed of `tests/test_perf_budget_sql.py`, the HTML sizes for the seed of `rendered_pages`. A change of the seed is a change of the ceilings and says so.
- The bytes and the HTML change with any edit of a template or a module, so an unrelated pull request can touch a ceiling; the headroom is there to keep that rare, not to hide growth.
- Not covered: the time itself, the request count and bytes of a page in the browser, and endpoints that the main pages call later (on interaction). They are added to the file when a slice needs them.
