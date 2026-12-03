# ADR-100: A personal limit of executions at the same time, refused with `parallel_limit`

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amended by:** [ADR-129](129-execution-queue.md) (a start above the limit is queued, a dry run is never held back)  
**Amends:** [ADR-013](013-execution-engine-and-runs.md) (the operator's cap of active runs stays; the user's limit is a second, lower one), [ADR-095](095-grouped-board-view.md) (a personal setting that is a switch with a number)  
**Implemented in:** `engine/runner.py` (`RunEngine._check_parallel_limit`, `set_parallel_limit`, `refresh_parallel_limit`, `PARALLEL_LIMIT_CODE`), `api/settings.py` (`max_parallel_executions`), `app.py` (read at startup), `ui/forms/personal.yaml`, `static/js/tasks/processing.js` and `static/js/editor/dry-run-model.js` (the refusal in the user's words)  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [operations](../../guides/operations.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

Executions run side by side: the only limit was the operator's `OPENARTIFACT_MAX_CONCURRENT_RUNS` (default 8, `429`), an environment setting
nobody changes from the page. The owner wants to cap the number of executions at the same time **as a personal setting**, in the page, and to be able
to leave it off.

## 2. Decision

- **A switch with a number**, *Settings › Personal › General › Limit parallel executions*: off by default (`null`, no limit of the user, as before);
  switched on it offers the number *1 to 999* (the suggested value is 3). It is the `optional-number` widget of ADR-084, so switching off clears the
  number. `PUT /api/settings/personal` (and `/api/v1`) takes `max_parallel_executions`: a whole number from 1 to 999, or `null` to clear it; `0`, `1000`,
  text, a fraction or `true` are `422`. (A `null` is not refused: it is how the switch is turned off.)
- **One place decides:** the start of the engine. Every way to start goes through `RunEngine.start`: the browser, `/api/v1`, MCP, a rerun, a start by a rule
  or an agent. There, before any side effect and after the emergency stop and the "already being processed" check, the number of executions that are
  active now (the starts on their way plus the running jobs of this process) is compared with the limit. At or above it the start is refused with **`409`
  and the code `parallel_limit`**: *The limit of N parallel executions is reached (M are running). Try again when one has finished.* The operator's cap
  (`429`) is checked after it, so the user's more specific reason is the one that is shown when both apply.
- **What counts:** every execution, **dry runs included** (they use the same resources). A pipeline that calls other pipelines is **one** execution (a called
  pipeline runs inside the job of its caller; steps are not executions). A finished execution frees its slot at once.
- **No race:** the check runs before the first `await` of the start and the start registers itself right after it, on the single event loop of the one
  process (ADR-094). Two starts that race for the last slot cannot both pass; a test starts two at once with one slot left.
- **The number is remembered by the engine** (`set_parallel_limit`), written when the setting is saved and read once at startup
  (`refresh_parallel_limit`): the decision must not wait for the database. A setting saved before a restart applies after it. The count is not read from
  the database, so a row left `running` by a crash does not block anything (and `recover()` ends such rows at startup anyway, ADR-094).
- **The page says it in the server's words:** the start button of a card and the dry run of the editor used to turn every `409` into "already being
  processed"; a `parallel_limit` is shown as the server wrote it.

## 3. Consequences

- A user who sets 1 gets a sequential system; a start above the limit is not queued, it is refused. The owner's wish for a waiting line is the card
  *Eingang, Warteschlange und Kapazität*; when it exists the refusal becomes a wait without changing the setting.
- The limit is for the whole system, not per person: there is one user today. It is stored with the personal settings, which are one set.
- A limit above the operator's cap changes nothing (the cap applies); a limit of 3 under a cap of 8 shows the limit's reason.

## Update (2026-12-02): the refusal became a wait (card #366, ADR-129)

A real start above the limit (the user's or the operator's) is no longer refused with `409 parallel_limit` or `429`: it is **queued** and answers `202` with its place
([ADR-129](129-execution-queue.md)). A dry run is never queued and never refused at a limit; a running one still counts as an execution for the starts that wait. The code
`parallel_limit` and `PARALLEL_LIMIT_CODE` are gone; the engine's `_check_parallel_limit` is replaced by `_has_room` (the same count). The setting, its range and the remembering by the engine
are unchanged; a changed limit now wakes the queue.
