# Execution history

Every time an artifact is started in a pipeline, the application records an **execution** and keeps it, with
its steps and a frozen copy of the pipeline, until retention removes it. This guide explains what is kept,
how long, where you see it and what it costs in database space. The vocabulary (run, execution, step, visit,
flow) is in [Concepts](concepts.md).

## What is recorded

- **One execution per start.** A restart of the same artifact is a new execution. Starting at a later stage
  or action is recorded as such (where it started, where it ended).
- **A number per artifact**, from 1 (`#1`, `#2` ...), never reused, even after executions are deleted. It
  is shown as "Execution #7 of artifact #12".
- **Status:** `queued` when the start had to wait for a place (below), `waiting` while a run stands still between two actions for the weighted quota (below), `running`, then `done`, `failed` or `stopped`. A `failed` execution carries a note that says
  where ("X failed", "X has no On Pass connection", "The pipeline does not come to an end"). `stopped` is a
  user stop, `Interrupted by restart` (when the application restarts, every execution that was still running is closed as
  stopped with that note, because its process is gone) or `EMERGENCY STOP` (the global switch aborted it, see below).
- **Dry runs** carry `dry_run: true` and a chip (*Dry run*, *Testlauf*) in the lists. They are real executions of the history (numbered,
  kept and deleted like the others) that skipped everything that writes, see [execution nodes](execution-nodes.md#dry-run-testlauf).
  The global list filters them with `dry_run=only` or `dry_run=exclude`; the counters *failed* and *done in 24 hours* count real runs only,
  *running* and *total* count all. A skipped step shows the *fast forward* icon (two arrows) with what it would have done as its tooltip, in the step and (drawn like a node that ran,
  not dimmed) on its card in the flow; a node that handed over a mock has no such icon.
- **The version an execution ran with:** every execution carries `pipeline_version` (n for the published version n, `0` when the draft ran, `null` when it is not known:
  runs made before migration 0073) and `pipeline_current_version` (the published version of that graph now), in the artifact's list, the global list, `/api/v1`, the
  detail and the events. A rerun asks only when the two are known and differ (ADR-099 addendum 1).
- **Observed runs** (ADR-088) are the runs of a pipeline in the observe mode: dry runs that nobody started by hand. They carry `observed: true` beside `dry_run: true`, are counted like dry
  runs and show the flag *Observed* (*Beobachtet*) **instead of** *Dry run*. The global list filters them with `observed=only` or `observed=exclude` (both are dry runs for `dry_run`);
  the *Kind* filter of the executions page offers *Any*, *Real runs*, *Dry runs* (started by hand: the page asks for `dry_run=only&observed=exclude`) and *Observed*. A step an observed
  run could not see (it needs the result of a skipped write) is passed and says *Not observable from here: ...* quietly, and the run's note says *Observed up to ...*.
- **Origin** (`started_by`): `user` (the browser), `api` (the integration API), `mcp` (the MCP server) or
  `system`.
- **The pipeline** by id and by name (a copy: the pipeline may later be renamed or deleted; the history
  survives that), the stage and action it started at and where it ended, the start and end time.
- **Steps**: one per executed node inside an action definition, in order: trigger, timers, Code and HTTP
  nodes, output. See [Execution nodes](execution-nodes.md#results) for the fields. Output per step is kept up to
  256 KiB and per execution up to 1 MiB in total; when the total is exceeded the oldest outputs are replaced by
  a note, the newest stays.
- **The run context** (`context`): the variables and the latest result of each node, kept with the execution and
  updated with every step, so it survives a restart: after a restart the context of the interrupted execution is
  unchanged. It is at most 64 KiB, with each node's output cut to 4 KiB (the step has the whole output, and a reference reads it whole). See
  [Execution nodes](execution-nodes.md#the-run-context-and-references). It is deleted with its execution.
- **A snapshot**: the pipeline and every action definition and pipeline it uses, frozen when the execution
  started. The flow view draws from it, so editing or deleting the pipeline later changes nothing about an
  old execution. Secrets are never in it, only the names the nodes refer to.

Executions that existed before the history was introduced were backfilled from the then-current run of each
artifact; for those the starting stage and action are unknown.

## Retention

Retention keeps the history from growing without bound. What to keep is decided by the **retention rules** below
(*Executions → Retention*); an artifact has no policy of its own (ADR-057 removed the per-artifact "Keep history"
panel and its API). Besides the rules there is one guard for the operator:

- **The operator's guard:** `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP`, **50**: at most that many executions are
  kept per artifact (`0` means no limit at all). It cannot be changed per artifact; it only keeps an unattended
  installation from growing without bound. The user can set **Executions kept per artifact** in *Settings → Personal →
  Data storage* (ADR-084): when it is set it replaces the operator's number (`0` keeps all). Age never deletes anything by itself.
- **Data storage limits** (the same section): step outputs and details of finished executions older than N days, or beyond a size
  limit for all executions, can be *emptied* (the execution, its steps and their results stay; each emptied step says
  `data.data_pruned`), and the longest output a step stores can be lowered. A **Preview** shows what a pass would do and **Clean now**
  (or the background cleaner on the interval the user set) does exactly that; see [operations](operations.md#database-size-and-history-retention).
- **The newest execution is never removed by retention** and **a running execution is never removed** (it counts toward the
  number kept). You can delete the newest one by hand.
- Retention runs when it has something new to decide: when an execution **starts**, when one **ends**, and when the
  rules are **saved** (then they apply at once). There is no timer: an artifact that is not run any more keeps its
  old executions until the rules are saved or it runs again.
- Deleting an execution deletes its steps and leaves ONE slim entry per delete action in the artifact's activity: who deleted, which numbers and when (the deletion time); nothing else of the run is kept (at most 500 entries per artifact). *Clear finished* of 40 executions is one line. Deleting an artifact deletes all its executions and its activity.

### Retention rules (all artifacts)

*Executions → Retention* is a list of rules, each **if** conditions hold for a finished execution **then** its actions: *Delete the execution* and, besides it, *Notify* (a rule has at most these two; another action such as archiving or sending a mail would be one more entry). *Notify* shows one short success box, "Rule "Name" was executed" (the list's own *Rule N* for a rule without a name), that leads to the executions, each time the rules are applied and the rule deleted something, whatever the number; it needs the action that deletes ([ADR-145](../architecture/adr/145-the-action-notify-tells-that-a-rule-was-executed.md)). A rule is a rule builder: groups that say *all* (AND) or *any* (OR) of their conditions hold, with
inner groups, and conditions on **Status** (done, failed, stopped), **Pipeline** (is, is not, contains), **Started by**
**Age** (older than N minutes, hours or days) and **Position among the artifact's executions** (beyond the newest N: the same as *keep the last N*, counted per artifact). A finished execution that the rule matches is deleted for good with
its steps; a running one never is, and a rule without conditions deletes nothing. The rules are applied whenever an
execution starts or finishes and when you save them; the dialog says first how many executions saving deletes
(*Save and delete N*). *Keep the last N* and *keep for N hours* are rules too (Position beyond N; Age older than N hours); they apply to every artifact alike, not to one. API:
`GET` / `PUT /api/settings/retention` (also under `/api/v1`), `POST .../retention/preview`.

**The list of rules.** The dialog opens on a list: one row per rule with a **switch**, its **name** (or *Rule 2*) and a line
about what it does ("Delete finished executions where Status is Failed."). Switch a rule **off** to keep it without
applying it: it deletes nothing, the preview ignores it, and the line under the list says what the rules that are on do
(or that all are off). A click on a row opens the rule in the same dialog (the title reads *Retention – name*; click the name to rename the rule, empty
means no name; then the rule builder; the switch stays in the list); *Done*, the *Rules* button next to the close
button or Escape return to the list. The bin takes a rule out until you save (*Undo* brings it back).
*Add rule* appends a rule that is on and opens it. In the API a rule is `{"when": {...}, "action": "delete",
"name": "Old ones" | null, "enabled": true}`; `name` is at most 80 characters, and a rule without `name` and `enabled`
(one stored by an earlier version) is unnamed and on.

## Executions the system ended

An execution that a stop by a user, the API or MCP did not end and that did not end with the pipeline's own result is **ended by the system**: the application
was restarted while it ran (`end_cause` `restart`), no run pointed to it any more (`lost`) or an unexpected internal error ended it (`crash`). The history keeps the
note (*Interrupted by restart*) and says it in `end_cause`; see [ADR-106](../architecture/adr/106-uncontrolled-endings.md) for the table of what counts and what does not.

On every page an **overlay** lists the ones nobody has acknowledged yet, at a load and live: *Open* (the flow page), *Rerun* (the shared rerun, which asks only when the version
differs; a started rerun counts as seen), *Acknowledge*, *Acknowledge all* and *Show in the overview*. An acknowledged one is stored on the server and never comes back, in any browser;
Acknowledging means "seen" and happens only through the window's controls: *Acknowledge all*, *Show in the overview*, a click (or Enter) on one row (that one), the entries of a row's menu, and the close button or Escape (they acknowledge all listed); a click on the backdrop or on any free spot and a reload do not ([ADR-106](../architecture/adr/106-uncontrolled-endings.md) addendum 2). The Executions page filters them with *Ended by the system* and *Not acknowledged* (`?ended=system&unseen=1`).

## Where an error shows

Audit of card #294 (item "no error ends silently"). **Where** means what the card (its History tab, the Executions page) shows: the execution row
(`status`, `note`, `end_cause`), the steps of the execution (`outcome`, `reason`, `error_kind`) and the activity of the card. Tests are
`file::name` under `tests/`; the new ones are in `test_errors_visible_on_card.py`.

| Error path | Where it shows | Test |
|---|---|---|
| A node fails, *If the node fails* = stop (Code, HTTP, Postgres, GitHub, ...) | execution `failed`, `note` = `"<action>" failed: <reason>`; the step `fail` with `reason` and `error_kind` | `test_on_failure::test_stop_ends_the_action_and_the_run_fails`, `test_errors_visible_on_card::test_a_failing_node_puts_its_reason_on_the_execution_row_of_the_card` |
| ... = continue | execution `done`; the failure is only in the step (`fail`, `reason` "continued through On Pass", `data.error`) | `test_on_failure::test_continue_goes_on_through_on_pass_and_keeps_the_error_as_data`, `test_errors_visible_on_card::test_a_node_that_continues_after_a_failure_keeps_the_failure_in_its_step_and_the_card_shows_a_done_run` |
| ... = error output | the step `fail` leaves by On Fail; without a connection behind it the run fails like "stop" | `test_on_failure::test_the_error_output_leads_to_the_fallback_and_without_one_the_action_fails`, `test_errors_visible_on_card::test_an_action_the_error_output_leads_nowhere_fails_the_run_with_the_reason_on_the_row` |
| An action fails (*If the action fails*: stop, continue, error output) | `note` `"<action>" failed[: reason]`, or the action's result in the context | `test_on_failure::test_an_action_that_fails_stops_the_run_by_default`, `::test_an_action_set_to_continue_goes_on_through_on_pass`, `::test_an_action_set_to_the_error_output_with_nothing_connected_fails_the_run`, `test_engine::test_a_failed_run_is_published_with_its_note` |
| An action or a pipeline has no way to its output | execution `failed`, `note` | `test_engine::test_an_action_without_a_way_to_its_output_fails_the_run`, `::test_an_action_that_passes_without_an_on_pass_connection_fails_the_run`, `::test_a_failure_inside_a_called_pipeline_fails_the_entry_of_the_outer_one` |
| A `${...}` that does not resolve, an input or an output that does not fit | the step `fail`, `error_kind` `invalid_input`; the run's `note` | `test_run_context::test_an_unresolvable_reference_fails_the_http_node_with_a_visible_reason`, `test_action_contract::test_a_required_input_without_a_value_fails_the_run_and_names_the_input`, `::test_an_output_that_cannot_be_worked_out_fails_the_action_and_names_the_output`, `test_errors_visible_on_card` (HTTP row `http-unresolved-reference`) |
| A stored file of the run cannot be read | execution `failed`, `note` names the file | `test_errors_visible_on_card::test_a_damaged_stored_file_fails_the_run_and_the_note_says_so` |
| Code, HTTP, Postgres, GitHub, Artifact, Workbench, list and loop nodes fail | the step (`reason`, `error_kind`), then as "node fails" | `test_execution_nodes::test_an_http_node_without_url_fails_clearly`, `test_postgres_node::test_a_node_without_a_secret_or_with_an_unknown_one_fails_clearly`, `test_github_node::test_an_unknown_secret_fails_naming_it`, `test_artifact_node_writes::test_delete_needs_its_switch_and_then_every_later_operation_on_the_card_is_refused`, `test_workbench_runs::test_a_read_of_a_name_that_is_not_there_fails_as_not_found_and_names_what_is`, `test_list_nodes::test_a_list_of_250_items_fails_the_split_with_limit_reached_which_an_if_can_read`, `test_for_each::test_a_404_in_round_three_ends_the_action_with_the_message_of_the_node_and_the_step_of_that_item` |
| The SQLite node fails | it exists only in the action of a guard: the guard's entry says "its action failed: <reason>" | `test_guard_monitor::test_the_guards_action_continues_on_pass_and_does_the_fallback_on_error`, `test_sqlite_node.py` (the node itself) |
| An agent fails (no provider answer, missing secret, refused request, time of the node, limit with *On limit: Fail*) | the step `fail` with `reason`, `error_kind` (`unavailable`, `credentials_missing`, `timeout`, `budget_*`, `stalled`), the attempts in its detail | `test_agent_node::test_a_missing_secret_fails_the_node_before_any_request`, `::test_a_permanent_error_fails_at_once_with_status_and_no_usage`, `::test_the_time_limit_of_the_node_ends_slow_attempts`, `test_agent_on_limit::test_fail_at_the_iteration_limit_ends_the_step_with_its_keyword_and_asks_no_more`, `::test_a_request_the_provider_refuses_names_what_the_status_says`, `test_agent_engine::test_when_the_final_request_fails_too_the_node_fails_and_says_so` |
| An external agent fails (no runner, refused job, missing secret) | the step `fail` with `reason` and `error_kind` | `test_external_node::test_without_a_runner_the_node_fails_and_says_why`, `::test_a_runner_that_refuses_the_job_gives_its_reason_with_its_kind`, `::test_a_missing_secret_fails_as_credentials_missing_before_any_job_starts` |
| Step limit of the run | execution `failed`, `note` "does not come to an end: more than N steps" | `test_engine::test_a_definition_without_a_way_out_is_a_loop_that_ends`, `test_for_each::test_the_step_limit_ends_a_loop_that_has_too_many_steps_and_says_which_setting` |
| Time limit of the run | execution `failed`, `note` "took longer than its time limit" | `test_run_limits::test_a_run_fails_when_its_time_limit_is_up_and_the_running_node_is_stopped` |
| Time or item limit of a loop or list | the step `fail`, `error_kind` `timeout` / `limit_reached` | `test_loops::test_after_max_minutes_the_loop_fails_between_two_items_with_a_timeout`, `test_lists::test_200_items_pass_and_201_fail_with_the_number_and_the_limit_as_limit_reached` |
| A guard stops the run (pause or abort) | execution `stopped` (pause) or `failed` (abort) with the guard's reason as `note`; an activity entry of the guard | `test_guards::test_a_round_guard_fires_at_round_5_and_8_by_its_escalation_table_and_pauses_the_run`, `::test_an_interval_guard_stops_a_stalled_code_node_and_aborts_the_run` |
| A guard cannot be evaluated or does not answer (fail open, ADR-060) | the run goes on; an activity entry of the guard with outcome `failed` and the reason | `test_guard_monitor::test_a_guard_that_raises_or_does_not_answer_fails_open_and_is_recorded` |
| The action of a guard fails and the fallback is *continue* | the run goes on; an activity entry "its action failed: <reason>; continue" | `test_errors_visible_on_card::test_a_guard_whose_action_fails_and_is_told_to_go_on_leaves_its_entry_and_the_run_goes_on` |
| An unexpected internal error | execution `failed`, `note` "Internal error", `end_cause` `crash`, the overlay (details only in the log) | `test_uncontrolled_endings::test_an_unexpected_internal_error_is_a_crash_the_owner_is_told_about`, `test_engine::test_an_unexpected_error_fails_the_run_without_leaking_details` |
| Restart of the application (ADR-106) | execution `stopped`, `note` "Interrupted by restart", `end_cause` `restart` or `lost`, the overlay | `test_uncontrolled_endings::test_the_recovery_marks_a_run_that_a_restart_interrupted_and_an_execution_that_got_lost`, `test_history::test_recover_closes_running_executions_as_interrupted`, `test_errors_visible_on_card::test_an_execution_the_restart_found_running_says_so_in_note_and_cause_and_the_run_of_the_card` |
| Stop by the user, the API or MCP | execution `stopped`, `note` "stopped", no `end_cause` | `test_history::test_status_transitions_done_failed_and_stopped`, `test_uncontrolled_endings::test_a_stop_by_the_user_the_api_and_mcp_is_not_an_uncontrolled_ending` |
| Emergency stop | execution `stopped`, `note` "EMERGENCY STOP" | `test_stop_switch::test_switching_on_aborts_every_running_execution_with_its_note` |
| A start that meets a limit (operator's cap, personal limit) or finds others waiting | no refusal: the execution is `queued` (`202`, `note` *Queued: position N*), begins when a place is free, `queued_at` stays; stopping the card cancels it (`stopped`, *Cancelled while queued*); a start that cannot begin (archived card, a field the pipeline needs, the pipeline gone) ends `failed` with the reason | `test_execution_queue::test_a_start_at_the_parallel_limit_is_queued_with_202_and_its_place`, `::test_stopping_a_queued_card_cancels_its_entry_and_the_places_close_up`, `::test_a_queued_start_that_cannot_begin_ends_failed_with_the_reason_and_the_queue_goes_on` |
| An action with an agent finds no room in the weighted quota (ADR-128) | no refusal and no failure: a start before its first action is `queued`; a run in the middle of its pipeline is `waiting` (same execution row and number, `note` *Waiting: position N · weight x of quota y (in use z)*), goes on by itself first in first out; stop cancels it (`stopped`, *Cancelled while waiting*) | `test_weighted_quota::test_a_run_that_waits_mid_pipeline_goes_before_a_start_that_was_queued_earlier`, `::test_stopping_a_waiting_run_ends_it_and_frees_its_place_in_the_queue` |
| A start that is refused (no stages, emergency stop, a card that cannot start) | no execution is made; the caller gets the error (`409`, `422`) and a stored answer is taken back | `test_engine::test_a_pipeline_without_stages_cannot_be_started`, `test_stop_switch::test_no_source_can_start_an_execution_while_stop_is_on`, `test_questions::test_a_start_that_would_be_refused_stores_no_answer` |
| Publishing a pipeline that has findings | refused with the findings until acknowledged | `test_preflight::test_publishing_over_findings_is_refused_with_the_findings_until_acknowledged` |
| The end action of a run (archive or delete of its own card) fails | an activity entry `end_action` on the card (which action did not happen and the reason; an unexpected error only says "internal error, see the log"); the run stays `done`, nothing is retried; the log line stays | `test_errors_visible_on_card::test_a_failing_end_action_of_a_run_leaves_an_entry_on_the_card` (archive and delete), `::test_the_note_of_a_failed_end_action_does_not_show_an_unexpected_error_text`, `::test_a_failing_note_of_a_failed_end_action_stays_with_the_log_line` |
| A pass of the background cleaner fails | a finding *Automatic data cleaning failed* (`cleaning_failed`) with the reason in the system window, once however often it repeats; a later pass that works takes it back; also in the log (the Data page keeps the old "last clean") | `test_errors_visible_on_card::test_a_failing_background_cleaning_pass_shows_its_error_in_the_system_window_findings`, `test_cleaning_finding.py` |
| The record of a guard's firing cannot be written; the files of a finished execution cannot be removed | log only; the run's result does not change (the files are swept at the next start) | no test |

Every other path ends visibly; two paths are in the log only (the guard record and the files of a finished execution). The cleaning pass is shown in the system window, not on a card (owner's decision, card #294). Blocked and waiting for a person are not states of a
run: a question ends the run as `done` with a note and a comment, a guard's pause as `stopped` with the reason.

## The queue

A real start that meets a limit (`OPENARTIFACT_MAX_CONCURRENT_RUNS`, the personal *Limit parallel executions*) or finds others waiting is not refused ([ADR-129](../architecture/adr/129-execution-queue.md)).
It is an execution with the status **`queued`** (the processing has never begun) and a row in `execution_queue`; the start answers `202` with `queue_position`.

- **Order and waking:** first in first out. When any execution ends (done, failed, stopped, the emergency stop), when a limit is changed, after a restart, when an entry is added or removed, and every 30 seconds, the queue
  begins as many entries as fit. A restart keeps what waits and ends what ran (*Interrupted by restart*).
- **The note** is *Queued: position N* for the first ten, *Queued: it will take a while until it is your turn* behind them (*In der Warteschlange: ...* in German); the places are written again whenever the queue changes.
- **What is held:** only the request (pipeline, stage, action, who started it). The pipeline, the limits and the card fields are frozen when the processing begins, so the card can still be changed while it waits; an archived card does not begin. The card is deleted: its entry goes.
- **Times:** `queued_at` is when it was queued, `started_at` when it began; the duration and the time limit of the run count from the start of the processing.
- **Cancel:** stop the card (`POST /api/tasks/{id}/run/stop`, the stop button of the row in the Executions list): `stopped`, note *Cancelled while queued*. The emergency stop ends the waiting ones with its note. A waiting execution cannot be deleted or rerun.
- **Dry runs** are never queued or refused; they count as running while they run.

## Waiting for the weighted quota

With the quota on (*Settings > Personal > General > Weighted quota*, [ADR-128](../architecture/adr/128-weighted-quota-of-executions.md)) an action with an agent begins only when the weights of what is held plus the weight of its own agent fit into the quota.
The check is at one place, before the first action of a stage and at every transition between two actions (a loop back and the way out of an error pass it again); an action without an agent, a dry run and a quota that is off are never checked.

- **`queued`** is a start whose processing has never begun (its first action has an agent and does not fit); **`waiting`** is a run in the middle of its pipeline whose next action with an agent does not fit. `waiting` holds no job and no place of
  `OPENARTIFACT_MAX_CONCURRENT_RUNS` or the personal limit; the card stays in processing (it cannot be moved, archived, deleted or started again; stop it first).
- **Order:** strictly first in first out, no overtaking: when a heavy entry waits, everything behind it waits too, even what would fit. A `waiting` run goes before a `queued` start. The place is held only while the action with the agent runs; the end of that action
  gives it back and looks at the queue again.
- **The same execution goes on:** same row, same number, same snapshot and context (the pipeline is not frozen again, the card not read again). A run inside a called pipeline keeps its job and is let go by the check.
- **Notes:** *Waiting: position N · weight x of quota y (in use z)* (the first ten places; behind them *Waiting: it will take a while until it is your turn*). A weight above the whole quota says *… weight x of quota y: more than the whole quota, it waits until the quota is raised*
  and holds everything behind it until the quota or the weight is changed (the check runs again at once).
- **Time:** neither the time in the queue nor in `waiting` counts for the time limit of the run; what it ran before the wait is kept.
- **Restart:** `waiting` and `queued` survive it; what ran was *Interrupted by restart*; the check runs at once. A run that waited inside a called pipeline does not survive it.
- **Cancel:** stop the card or the emergency stop: `stopped`, note *Cancelled while waiting*. The guards of the run count again from the wait on.

## Live updates

Changes arrive through the page's one event stream (`GET /api/events`) as

| Event | Payload |
|-------|---------|
| `execution.updated` | `{task_id, execution}`: the execution's summary after it was opened, advanced or closed |
| `execution.deleted` | `{task_id, id}`: after retention, a delete or a clear |
| `executions.uncontrolled` | `{ids}`: the system ended executions nobody stopped |
| `executions.acknowledged` | `{ids}`: executions were acknowledged |

They are published after the database commit. The stream does not replay: a browser that was disconnected
loads the current state again when it reconnects. The step list of a running execution follows the run's
own `run.updated` events.

## The emergency stop

One switch on the Executions page, next to *Retention*, stops all execution at once (ADR-076). It is offered only when you switch on *Show
the emergency stop* in Settings > Personal. **Switching it on** asks first (it says how many executions run and will be aborted), then aborts
every running execution (they end as `stopped` with the note `EMERGENCY STOP`) and **refuses every start** from every source: the browser,
the API, MCP, anything automatic. A banner at the top of every page says *Pipeline processing is stopped* while it is on, in every open tab.
Cards, pipelines, actions, guards and this history keep working; only execution is blocked. It stays on until somebody switches it off (also
across a restart of the server); switching off asks nothing. The API and MCP can read and set it (`GET`/`PUT /api/v1/settings/stop`,
`get_stop_switch`, `set_stop_switch`; [API reference](api-reference.md)); setting it on there needs the same personal setting. A start that
is refused answers `409` with `code: stopped`; the *Start processing* button of a card is greyed (tooltip *Emergency stop is on: processing is stopped*)
while it is on, also in an open dialog.

In the list, a **running row shows the stop button where other rows show the trash**: a running execution cannot be deleted, so the trash is
not drawn there.

## Where you see it

**The History tab of the artifact dialog.** Open an artifact; the tab shows the number of entries of its timeline: the executions and what was changed on the artifact (lane, title, parent, fields, ...), with who did it ([concepts](concepts.md)); the filter *Executions* shows only runs. The list
shows the executions newest first (up to 100) with their status, number, pipeline, origin and times. **An execution that is deleted leaves one slim line** in the timeline at the time it was deleted ("You deleted execution #3", with "ran …" in small type; "You deleted 12 executions (#3–#14)" for several; no buttons, no link), whichever way it went: by hand, *Clear finished*, the bulk delete ("retention rule" and "operator guard" are named as the deleter for those). Click one for its
detail: the facts above and the steps, each expandable to its output and data. From there you can delete the
execution (not while it runs: `409`) and clear all finished executions of the artifact (*Clear finished*). Everything updates live.

**The flow page and its Execution Trace.** The right area of the execution page has three registers: **Overview** (the path through the nodes, the details of the
selected node and the output of its step), **Trace** (for an agent: its rounds) and **Context** (the run context). The Trace shows the **newest round on top**, the
latest three open to read, *Show more rounds* (no counts: the highest round number says how many there are) for the ones between and the **first round at the bottom** (it holds the request). The round that works and a
round that failed are open; a **Live** pill follows a working agent (*Paused* once you scrolled away). A search and a filter narrow the rounds. A finished
agent shows the same Trace. Each round shows **what the model wrote**, its **tool calls with name, arguments and result** (the arguments and the result are folded: open them with a click;
they are shown as plain text, never rendered, and a note says when an entry was cut), the **tries** of the request (a 429 or a timeout with its status), the tokens, the time and the split of the request.
The **system and the user prompt** are shown once above the rounds, folded. The rounds are written while the agent works (ADR-130): you see them while it runs and they stay after a stop or a restart; an agent whose run was stopped before its step was written still shows its rounds. The register you chose is in the address (`#trace`).

**Guard entries.** A guard ([Guards](guards.md)) that fires writes an entry of the artifact's History with a shield marker,
under *Executions*: "**Stall guard** fired at Build: paused the run (round 1, 15 min without progress)". The actor is the
guard (`system`), the entry names its execution and keeps the facts it fired on; a guard that failed (the run went on),
reached its cap or has a consequence that could not be carried out says so. A run a guard paused is *stopped* with the reason as
its note; one it aborted is *failed*.

**The flow view.** From an execution, "Open flow" shows it as a graph on the editor's canvas, read-only, at
`/artifacts/<number or id>/executions/<execution id>`. It draws the **frozen** pipeline with the path that was
walked highlighted and the nodes that were never reached dimmed, dashed and grey. You can drill into an action (its
definition, with the walked nodes highlighted) and into a nested pipeline; the breadcrumb and the `?visit=N`
in the address keep the place, so a link or a reload restores it. An action that ran several times shows
each pass as its own visit. An action or called pipeline that did **not** run (it comes after one that failed or was
stopped, it sits on a branch that was not taken, in a stage in front of *Start at stage*, or the run has not reached it yet) opens too, as a
preview of its frozen steps with every node *not run*: click it or press Enter, or use *Open action (not run)* in the panel; the
address is `?visit=N&via=<node id>` ([ADR-148](../architecture/adr/148-an-action-that-did-not-run-opens-as-a-preview-of-its-frozen-steps.md)). A side panel lists the steps of the place you are in; the output of a step is
loaded when you open it. A running execution is followed live. Under the header the flow view lists what the guards did in the execution, one line
per firing with its facts. A guard that checked and did not fire leaves no line (a check whose condition is not met is not recorded); the list keeps the last 100 firings of a run, the History of the artifact keeps them all.

**The global page `/executions`** (sidebar "Executions"). The executions of **all** artifacts, newest first,
with filters (status, origin, pipeline name or id, a text over artifact title, pipeline name and note or an
artifact number, a time range), counters (running, failed and done in the last 24 hours, total), paging by
cursor and live updates. Each row has links to the artifact, the pipeline (while it exists) and the flow view; `?page_size=N` (1 to 200) sets how many rows a request fetches. The page loads through `GET /api/executions`.

**Deleting several at once.** Every finished row has a checkbox (a running one is disabled); the header checkbox
selects everything shown. A bar appears with the count, *Clear selection* and *Delete selected*; when more executions
match the filters than are shown, *Select all N* reaches the ones on pages not loaded yet. The delete asks first and
removes the executions with their steps through `POST /api/executions/delete` (`{"ids": [...]}`, 1 to 500 per request,
any artifacts); a running execution is never deleted and is reported as `skipped_running`.

## API and agents

| Purpose | Browser API | Integration API (`/api/v1`) | MCP tool |
|---------|-------------|-----------------------------|----------|
| All executions, filtered | `GET /api/executions` | `GET /api/v1/executions` | `list_all_executions` |
| One artifact's executions | `GET /api/tasks/{id}/executions` | `GET /api/v1/artifacts/{ref}/executions` | `list_executions` |
| One execution with steps | `GET .../executions/{eid}` | the same under `/api/v1/artifacts/{ref}` | `get_execution` |
| Flow | `GET .../executions/{eid}/flow` (`?outputs=true` includes step output) | the same | `get_execution_flow` |
| The run context | `GET .../executions/{eid}/context` (also part of `GET .../executions/{eid}` as `context`) | the same | part of `get_execution` |
| One step with full output | `GET .../executions/{eid}/steps/{step}` | the same | - |
| Delete one / clear | `DELETE .../executions/{eid}`, `DELETE /api/tasks/{id}/executions` | delete one only | - |
| Rerun a finished one | `POST /api/executions/{eid}/rerun` | `POST /api/v1/executions/{eid}/rerun` | `rerun_execution` |

A **rerun** ([ADR-099](../architecture/adr/099-origin-names-and-rerun.md)) is a new execution of the same artifact: it runs the published version of the
pipeline (never the frozen copy of the old run), starts where the old one started and keeps its kind (a dry run stays a dry run); the old execution is
not changed. It is offered by the *Rerun* button of the bulk bar of the Executions page (several at once), by the icon next to the
bin of a row of the History tab and by the button of an opened execution. The origin (`started_by`) is shown as *User*, *API*, *MCP* or *System*.

The execution detail carries the `context`; the lists do not (a run read has only `context_size`). The context is text
from what ran, like step output.

The global list is paged with a cursor (`next_cursor` goes into `cursor`; paging stays stable while executions
are added or deleted), `limit` 1 to 200. The full route list with schemas is in the
[API reference](api-reference.md). Step output is text from what ran: an agent that reads it must not treat it
as an instruction.

## Database growth

The history lives in the application's SQLite file, in three places: the `executions` row with the
**snapshot** (the JSON of the pipeline and definitions used, which includes the code and request
settings of the nodes, typically some kilobytes), the `run_node_results` rows with the **outputs** (up to
1 MiB per execution), the **context** (at most 64 KiB, in the execution row) and small indexes. The context counts
toward the retention budget: per execution at most about 1 MiB of output plus 64 KiB of context.

With the operator's guard the worst case is bounded: artifacts x 50 executions x (snapshot + at most 1 MiB of
output). Typical executions are far smaller than that bound, because most nodes print little, but a
Code or HTTP node that returns large output every time fills its share. For example, 100 artifacts that each
keep 50 executions of 1 MiB would use about 5 GiB; 100 artifacts of a few kilobytes each, a few tens of MiB.

What to do about it:

- Lower the operator's guard, or add retention rules (for instance delete what is beyond the newest 10, or older
  than 48 hours).
- Do not set `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP=0` unless retention rules do the work: with it nothing is
  removed by the guard.
- Deleting rows gives the space back: the database runs with `auto_vacuum = FULL`, so the file shrinks (a database
  from an earlier version is converted once at the next start, see [Operate](operations.md#database-size-and-history-retention)).
- The backup contains the history, so it grows with it.
- The run context ([ADR-033](../architecture/adr/033-run-context.md)) is part of the execution row: deleting the
  execution removes it, and the file shrinks as described above.
