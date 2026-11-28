# ADR-106: Executions the system ended are reported: overlay, acknowledge, filter

**Status:** Accepted
**Date:** 2026-11-28
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-094](094-one-process-per-data-directory-lock.md) (what the recovery at start records), [ADR-099](099-origin-names-and-rerun.md) (the overlay uses the shared rerun flow), [ADR-091](091-board-search.md) (the filter panel of the Executions page)
**Implemented in:** `engine/runner.py` (`recover`, `_fail`, `END_RESTART`, `END_LOST`, `END_CRASH`), `models/runs.py` (`end_cause`, `acknowledged_at`, `acknowledged_by`), `alembic/versions/0076_uncontrolled_endings.py`, `engine/history_query.py` (`end_cause`, `acknowledged`), `engine/schemas.py` (`ExecutionRead`), `tasks/service.py` (`acknowledge_executions`), `api/executions.py`, `api/v1.py`, `api/board_tools.py` (`list_uncontrolled_executions`, `acknowledge_executions`), `static/js/components/uncontrolled-model.js` and `uncontrolled-overlay.js`, `templates/components/uncontrolled_modal.html`, `static/js/executions/filters.js`
**Affected chapters:** guides [execution history](../../guides/execution-history.md), [API reference](../../guides/api-reference.md), [integration](../../guides/integration.md), [operations](../../guides/operations.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

When the application restarts while an execution runs, the recovery at start ends it as *stopped* with the note *Interrupted by restart* (ADR-094). Nobody
stopped it, and nobody was told: the owner saw it only by chance in the history. A stop by a user, the API or MCP is a decision of the owner; a failure with
its own reason is the pipeline's result. What the **system** ended without either is different: the owner should learn about it, see what ended and decide
(accept it or run it again).

## 2. Decision

- **Which endings are reported** (`executions.end_cause`, a short text; `NULL` for every other end):

| Where an execution ends | `end_cause` | Reported |
|---|---|---|
| `recover()` at start: a run still `running` (the application was restarted or killed) | `restart` | yes |
| `recover()` at start: an execution still `running` that no run points to any more (a crash in between) | `lost` | yes |
| the run's own handler catches an unexpected exception (`Internal error`) | `crash` | yes |
| a stop by the user, the API or MCP (`stop()`) | — | no (the owner decided) |
| the emergency stop (ADR-076) and a guard that stops or fails the run (policy) | — | no |
| a failure with its own reason (`_RunFailedError`: no On Pass connection, the time limit, a failed node) | — | no (the engine handled it) |

- **Acknowledging** sets `acknowledged_at` and `acknowledged_by` (`user`, `api`, `mcp`) on the server, so it holds in every browser and tab. Only an execution
  with an `end_cause` can be acknowledged (`409 not_uncontrolled` for one; the bulk call counts only the ones it marked, asking twice is harmless).
  **Migration 0076** adds the three columns and an index, and backfills the executions an earlier restart ended (note *Interrupted by restart*) as `restart`
  **and acknowledged**, so no old row pops up.
- **Read models** (list, detail, card history, `/api/v1`, the events) carry `end_cause` and `acknowledged`. The list takes `end_cause` (`any`, `restart`, `lost`,
  `crash`) and `acknowledged` (`true`, `false`); the Executions page offers *Ended by the system* and *Not acknowledged* in its filter panel (URL `ended=system`, `unseen=1`).
- **The overlay** (`components/uncontrolled-overlay.js`, the markup in `base.html` on every page but the sign-in page) opens by itself at a load and live (the event
  `executions.uncontrolled` carries the ids) as soon as one execution is unseen. It lists long rows (`#artifact/#execution`, the title, a kind chip, the pipeline, the
  reason, the time); a click opens the execution's flow page; the menu offers *Open*, *Rerun* (the shared flow `tasks/rerun.js`, with its question when the
  version differs; a started rerun acknowledges the entry) and *Acknowledge*; the footer has *Acknowledge all* and *Show in the overview*. Escape closes it without acknowledging, it
  shows again at the next load. It closes by itself when nothing unseen is left; `executions.acknowledged` brings the other tabs along.
- **API:** `POST /api/executions/acknowledge` (`{ids}` or `{all: true}`) and `POST /api/executions/{id}/acknowledge`, the `/api/v1` twins, MCP `list_uncontrolled_executions`
  and `acknowledge_executions`; the channel is stored. Events: `executions.uncontrolled` and `executions.acknowledged` (`{ids}`).

## 3. Consequences

- A restart does not hide what it interrupted: the next page load tells the owner, who accepts it or runs it again with one click.
- `crash` makes an *Internal error* visible too; it was only a failed execution in the list before.
- The owner's own stops and policy stops stay quiet; classifying a new ending is one decision in the table above.
- An execution that is acknowledged stays in the history unchanged; only the flag is set.

## Addendum (2026-11-28): going to an execution or to the overview counts as seen

The first version kept the window until the user pressed *Acknowledge* or *Acknowledge all*. The owner found that *Open*, the row's menu *Open* and *Show in the overview* then led nowhere: the window opened again on the page they led to. Now **Open** acknowledges that execution and **Show in the overview** acknowledges all listed ones before they go (a failed acknowledgement never blocks the way). **Rerun** acknowledges only when it started a run (a refused rerun, for example for a pipeline that was never published, keeps the entry). The overview link is `/executions?ended=system` without `unseen=1`, so the acknowledged ones stay listed there.
