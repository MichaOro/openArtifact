# ADR-106: Executions the system ended are reported: overlay, acknowledge, filter

**Status:** Accepted
**Date:** 2026-11-28
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-094](094-one-process-per-data-directory-lock.md) (what the recovery at start records), [ADR-099](099-origin-names-and-rerun.md) (the overlay uses the shared rerun flow), [ADR-091](091-board-search.md) (the filter panel of the Executions page)
**Amended by:** [ADR-101](101-plaintext-secret-warning-and-start-messages.md)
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
- **The overlay** (`components/system-overlay.js with components/uncontrolled-section.js`, the markup in `base.html` on every page but the sign-in page) opens by itself at a load and live (the event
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

## Addendum 2 (2026-11-28): acknowledging means "the owner saw it", through the defined controls only

The owner found that a click acknowledged an execution he had not meant to deal with. Audit of the paths: the row's click handler sits on the row's own control only (the menu trigger stops its click and only opens the menu), and the window never acknowledges on its own (an event, an empty list, a reload). Two real causes were found: (1) the native dialog put the **focus on the first row** when it opened, so Enter or Space typed meanwhile acknowledged and navigated; (2) the window can **pop up under the pointer**, so a click aimed at the page behind it landed on a row or a footer button.

Rule (the owner's clarification): an acknowledgement means that the user knowingly dealt with the overlay. **Acknowledging** are: a click or Enter/Space on **one row** (that one, with *Open*); the entries of a row's menu (*Open*, *Acknowledge*, and a *Rerun* that started a run); *Show in the overview* and *Acknowledge all* (all listed); and the **close button (X)**, which means "I do not want to see this any more" and acknowledges all listed ones. **Escape** is the keyboard way of the same close and does the same (the coordinator's assumption, to be vetoed by the owner; Escape inside an open row menu only closes that menu, and over the rerun confirmation only closes that). **Not acknowledging** are: a click on the title, the intro and hint text, the empty footer or any free spot; a click on the **backdrop** (it is not a close control: the window stays open); the menu trigger; a soft or hard reload (it is then unknown whether the user saw it: the window shows again); focus changes; an event; and the window closing by itself because the list became empty.

The focus lands on the **heading** (`tabindex=-1`, `data-autofocus`), never on a control that acknowledges. For the first 600 ms after the window opened (`ARM_MS`; the dialog carries `data-armed` once ready) a click or key on a row and on the two footer buttons is ignored. The hint line under the intro says what counts as seen.

## Addendum 3 (2026-12-02): one window for what the system reports, with two sections

Two windows could appear on one page load: this one (the executions the system ended) and the window of the start findings (card #295, ADR-101 addendum 2). The danger the owner named: the user acknowledges the first, takes the second for the same error and acknowledges it without dealing with it. The two are now **one dialog** (`#system-modal`, `components/system-overlay.js`, `SystemOverlay`) with two **sections**, each with its own heading, count and tint:

- **Executions the system ended** (`uncontrolled-section.js`): the rows and actions exactly as above (Open, Rerun, Acknowledge, *Show in the overview*, *Acknowledge all*).
- **System findings** (`findings-section.js`; before card #294 *Start findings*): information only, one *Acknowledge* per row and *Acknowledge all* of the section, nothing to open or run.

A section is shown only when it has something unseen. With **one** section the window looks as before: its title is the section's title (`Executions the system ended (n)` or `System findings (n)`) and the section head is hidden. With **both** the title is `Needs your attention (total)` (`Das braucht deine Aufmerksamkeit (n)`) and each head shows its own title and count. The heads are told apart by a quiet tint and a stripe from the design tokens (`--card-tone-yellow` for what the system ended, `--card-tone-blue` for what the start found; no alarm red; readable in both themes), so they are not told apart by wording alone. There is **no global "Acknowledge all"**: each section has its own button, and acknowledging means the one section the user is looking at.

**Close button and Escape (the choice).** They acknowledge the **executions** (the rule of addendum 2 is unchanged) and **never the findings**. Reasons: a reflex close must not mark as read what the user did not read, and a start finding is a standing configuration problem that is only fixed by the owner; it stays and the window comes back at the next load until the *Acknowledge* of a row or of the section. This changes ADR-101 addendum 2 (there the close button acknowledged all findings): in the shared window the same X would mean two things for two sections, and the defensive meaning wins. A window closed this way does not reopen because of the acknowledgement that follows it (or an acknowledgement in another tab); it opens again only for something it has not shown yet (a new ending), or at the next load.

**One window per page** is kept by construction: one dialog element in `base.html`, a module-level guard (`made`), one events connection, and every change (a load, `executions.uncontrolled`, `executions.acknowledged`, `startup_findings.acknowledged`, an acknowledgement) goes through the single `render()`, which opens that same dialog or closes it (`system-model.js` `decide`). A section that appears while the window is open arms it again (600 ms). Another tab has its own page and its own single window and follows by events.

The delay against a click that was not meant (`ARM_MS`, `data-armed`), the focus on the heading, the backdrop that does nothing and the Escape rule (inside an open row menu it only closes the menu) are implemented once, in `SystemOverlay`, for both sections. The shared base the findings window had repeated (about 40 lines) is gone with the two windows. Fixed on the way: after *Acknowledge* of one row, *Acknowledge all* stayed disabled until the next load (the button was drawn while the request was still marked busy).

## Addendum 4 (2026-12-02, card #294): the findings section also shows what arises while the application runs

The section of the findings is titled *System findings* (*Befunde des Systems*), not *Start findings*: a finding is also raised while the application runs. The first one is `cleaning_failed` (severity warning): a pass of the background cleaning (`Cleaner.loop`) that fails used to be only a log line. `StartupFindings.raise_one` stores it (one row per fingerprint, so the same failure at every pass is one finding, and an acknowledged one stays acknowledged while the sentence is the same), `withdraw` deletes the unacknowledged ones after a pass that worked. Both publish `startup_findings.changed`; the open window reads the list again, so no reload is needed. A start does not delete findings of the codes in `RUNTIME_CODES`. The sentence has the kind of the error and the first line of its text only. No migration: `code` is a string column. The rules of the window (close and Escape acknowledge no finding) are unchanged.

## Addendum 5 (2026-12-02, card #369): the finding `rule_loop`

Card rules that move one card in a loop (five moves by rules within 30 seconds without a person in between, ADR-071 addendum 9) raise the finding **`rule_loop`** (severity `warning`, subject `#<number>`): the
sentence names the card by its **number**, the lanes it went through, and the rules that were switched off (`rule 2 of lane Review`, `board rule 1`, with the rule's name when it has one), never a title or a text of
the card. The fingerprint is that sentence, so the same loop of the same rules is one finding; an acknowledged one is not shown again while it stays the same, and a loop that comes back after the user switched
the rules on again is the same finding (the rule's state in the editor and the entry in the card's history tell about it). It is stored by `StartupFindings.raise_one`, written to the log and to the security
events (`startup.finding`, by `system`) and announced by `startup_findings.changed`; `rule_loop` is in `RUNTIME_CODES`, so a start does not delete it. The window words it (`findings.headline_rule_loop`) and shows the
server's sentence as it is. No migration: `code` is a string column.
