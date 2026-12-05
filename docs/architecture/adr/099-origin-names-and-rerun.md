# ADR-099: One way to name an origin, and the rerun of a finished execution

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-088](088-observe-mode.md) (the publication that switches the observe mode on names the door it came through), [ADR-058](058-activity-log-of-artifacts.md) (an entry made through a channel without a named person reads as that channel), [ADR-070](070-versions-of-actions-and-pipelines.md) (a version says who published it)  
**Amended by:** [ADR-106](106-uncontrolled-endings.md)  
**Implemented in:** `static/js/components/origin.js` (the one label table), `tasks/service.py` (`rerun_execution`, `execution_id_of`), `api/executions.py` and `api/v1.py` (`POST …/executions/{id}/rerun`), `api/board_tools.py` (`rerun_execution`), `graph/observe_service.py` (the door of a publication), `static/js/tasks/rerun.js`, `rerun-model.js`, `history-tab.js`, `executions/page.js`, the `rerun` icon  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [integration](../../guides/integration.md), [execution history](../../guides/execution-history.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

The origin of an action (the channel it came in by: the browser, the API, MCP, the system) was written in three ways: the executions list said *User*,
the versions list said *in the browser* or *through the API* (and knew no MCP), and a card's history said *user* in small letters. `user` is the
browser's own API, a **channel**, not a person: with a second user it would be wrong. Separately, an execution that failed or finished could not be
started again from where the owner looks at it (the Executions page and the History tab of a card).

## 2. Decision

**One label table for origins.** `components/origin.js` is the only place: `user` is shown as **User** (de *Benutzer*; the person at the screen), `api` as *API*, `mcp` as
*MCP*, `system` as *System*, `run` as *Run*. The stored and API value stays `user` (display only). Every list that shows an origin takes its label
from there: *Started by* of the executions (column, filter chips, retention rule), the history rows, the execution's facts, the versions. The label of a
**person** (the author of a comment, *You*) is another thing and keeps its own table (`comment-format.js`).

**Published by.** A version of a pipeline, action, guard or agent says *Published by User | API | MCP | System* (a rollback: *Rollback to version N,
published by …*), from `published_via`. Every path records its door: the browser's publish route `user`, the `/api/v1` routes `api`, and the observe
setting that publishes in the same call the door it was called through (`user`, `api` or `mcp`: it said `api` for MCP before, and so did the record of
the observe decision). There is no `/api/v1` publish route for pipelines and actions; a seed or an import would write `system`.

**A card's history.** An entry whose actor is a channel's generic name (`user`, `api`, `mcp`, `run`, as the server writes it when nobody is named)
reads as the channel's label; a person (*You*), a token's own name and the system's own actors (*retention rule*, *operator guard*) stay as they are.
No data is invented: an entry shows what it has.

**Rerun** (not *restart*: that word means the restart of the server, *Interrupted by restart*). `POST /api/executions/{id}/rerun`, the same under
`/api/v1`, and the MCP tool `rerun_execution` (the id, or the artifact's number and the execution's number) start a finished execution again:

- It is a **new execution** of the same artifact (a new number); the old one is never changed.
- It runs the **published version** of the pipeline or action, **never the frozen copy** of the old run, which for a failed run would fail the same
  way. A graph that was never published is refused (409 `never_published`); one that was deleted too (`pipeline_gone`); one that still runs
  (`running`).
- It starts **where the old one started**: the same pipeline, stage and action, on the same artifact. A dry run keeps the **inputs** it was given (read
  from the frozen run: the `entry_inputs` of the snapshot for an action, the `inputs` of the context for a pipeline); a real run has none.
- **The kind is kept.** A manual dry run restarts as a dry run and writes nothing. A real run starts as a real run. An observed run was a start nobody
  asked to be a dry run: it starts as a normal start and the observe mode of its pipeline decides again, which may be "not observed any more", so
  the confirmation counts it as a real run.
- **The rules of a start stay:** an artifact that runs already, an archived one and the emergency stop refuse with their own 409, as they do for any
  start. No new limit: any number of executions may run at once.
- `started_by` of the new execution is the channel that asked. A note *Rerun of #n* is not written: the note of an execution is written when it
  ends and would be overwritten; the old execution stays where it is and the new one has its own number.

**The pages.** The bulk bar of the Executions page has *Rerun* (the icon `rerun`: a line from the left, a tight corner, a straight line down, a tight
corner and a line back to the left that ends in an arrow) left of *Clear selection*: it starts every selected execution that has finished, one after
the other; it is off for a selection of running ones and for *Select all N* (what is not loaded is never started blind). It asks first **only when the
published version is another one than an execution ran with** (see the addendum 1); otherwise it starts at once. Items that are refused do not stop the others; the result says
*N started, M refused* with the reasons (the first three, then *and N more*), and the refused ones stay selected. A row of the History tab of a card
has an icon-only Rerun next to the bin (greyed for a running execution, absent on an archived card), and the opened execution has a *Rerun* button; both
use the same confirmation and result. The list refreshes live.

## 3. Consequences

- The origin reads the same everywhere and survives a second user: `user` is a channel.
- A failed run is rerun against what is published now, so a fix that was published is tried at once; a run that is meant to be rerun as it was
  needs the old version, which is the rollback, not the rerun.
- A rerun of a real run does what the run did before once more (comments, pull requests); the question before it is not about that (the owner knows what he starts) but about the version, see the addendum 1.
- The MCP tool is a write tool (*Allow writes* of the tool node covers it), and the board tools list names it.

## 4. Alternatives

- **Rerun with the frozen copy:** reproduces the failure; the point of a rerun is to try again with the fix.
- **A batch endpoint:** one call per execution gives each its own answer (started or refused and why) and needs no new response shape.
- **Rename the stored value `user` to `browser`:** a migration and a change of the API for a label; the stored value is the channel's key.

## Addendum 1 (2026-11-28): the question depends on the version, and an execution remembers its version

**The rule, the same on the Executions page and in the History tab.** A rerun runs the published version. It asks **only when an execution ran with another
version than the one that is published now**; the same version starts at once, for real and dry runs alike (the earlier question *N real and M dry runs
again?* is gone: it asked something the owner knows). The dialog is the shared `ConfirmDialog`, shown once for the whole batch before anything starts:
*Run again with the published version?* with one line naming the difference: for one execution *This execution ran with version 2. It will run with version 5.*
(*… ran with the draft …* for a run of the draft); for several *3 of 5 ran with another version than the published one (e.g. #98 run 4: version 2, now 5; …).*
with at most three examples. The decision is `versionChange` / `rerunPlan` / `rerunQuestion` in `tasks/rerun-model.js` (pure, tested), used by the one
function `rerunExecutions` in `tasks/rerun.js`, which both pages call, so they cannot diverge.

**What is recorded.** `executions.pipeline_version` (migration 0073, nullable integer) is the published version number of the **root** graph the run read (the
pipeline, or the action run by itself; the graphs it calls do not count): **n** for version n, **0** when the draft ran (a dry run reads the draft unless
`version: "published"` is asked for, ADR-086; a graph that was never published runs its draft), and **NULL** for every execution made before the column.
The encoding needs no second marker: 0 is the draft because a version number starts at 1; NULL is *not known*.
The read models of the lists (the artifact's, the global one, `/api/v1`), the detail and the events carry `pipeline_version` and `pipeline_current_version`
(the published number of that graph **now**; NULL when it was never published or is gone), one join or one grouped query, never one query per row.

**What counts as a difference.** `pipeline_version` and `pipeline_current_version` both known and not equal. An execution of before the column (NULL, not known)
asks nothing: we cannot tell, and the rerun still runs the published version. A graph that was never published asks nothing either: the rerun is refused with
its own reason (`never_published`). `pipeline_current_version` of a row is as old as the row: a page that stays open while a version is published elsewhere
asks by the numbers it loaded (the events refresh a row when its execution changes).
