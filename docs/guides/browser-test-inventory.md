# Browser test inventory

Inventory for card #442 (test strategy 5, child of epic #437): which browser tests need the browser, which ones prove
something an API test or a JS model test proves as well, and a rule for new ones. Read-only: **no test was changed,
moved, deleted or disabled**, and no code. Times come from `tests/ci_shards.json`, the tiers from `tests/ci_tiers.json`
through `tools/tier_tests.py` (read only). What was not checked is listed under [Not checked](#not-checked).

## Summary (the numbers)

- **155 files** in `tests/e2e/`, **1,166 test functions**, **1,249 collected tests** (the difference is parametrized cases:
  `test_ui_catalog.py` 34 instead of 2, `test_assistant_settings_phone.py` 25 instead of 2, and others). Estimated time
  **3,158.6 s** in `ci_shards.json`; the audit of 2026-12-02/03 measured 4,652 s for 1,209 tests with traces
  (`test-time-report.md`, section 4). Only 15 of the 155 files have a measured time; the other 140 are
  tests x 2.53 s (marked `*` below), so the time per file is a count, not a measurement.
- **Tiers** (`tools/tier_tests.py`): `core` 580 tests, 1,462 s; `extended` 669 tests, 1,697 s (a file with both is in both lists).
- **By category** (per file, see [Categories](#categories)):

| Category | Files | Tests | Share of tests | Est. seconds | Share of seconds |
|---|--:|--:|--:|--:|--:|
| browser only | 35 | 297 | 23.8 % | 755 | 23.9 % |
| partly browser | 120 | 952 | 76.2 % | 2,403 | 76.1 % |
| could be API/JS (whole file) | 0 | 0 | 0 % | 0 | 0 % |

  Of the 952 "partly" tests, **16 (1.3 % of all) have an equivalent counterpart today** and are the [candidates](#candidates-to-move);
  they are the only tests proposed for a move. A further pool of about 155 tests (12 %) has a JS model test for the same logic,
  but the browser test also proves the wiring; that pool is a list to look at later, not a saving
  ([second look](#second-look-not-proposed)).
- **Possible saving** if the 16 candidates were moved: about **37 s** at the estimated 2.53 s per test (14 browser tests x 2.53 s, plus
  about 1.4 s measured for the two that never use a page), **about 55 s** at the audit's 3.85 s per test. That is **1.2 %** of the browser
  time either way. The replacement tests exist already (JS, 5 ms each; 35 JS tests of two files run in 0.19 s) except one
  extension of a Python test (about 0.3 s).
- **Server start per file** (item 4): 12 starts x 6.3 s = 76 s = 1.6 % of 4,652 s. Not worth sharing, see
  [Server start per file](#server-start-per-file).
- The finding that matters more for the budget than the candidates: **the browser suite is mostly browser work or wiring
  work.** The saving has to come from the rule for new tests, not from moving old ones.

## Method

1. Every file of `tests/e2e/` was listed with its test names (the names are full sentences), its fixtures and the features
   its code uses (drag, keyboard, bounding boxes, computed style, clipboard, reload, timers), by a script kept outside the repository.
2. The names and, for about 45 tests, the bodies were read. The ~45 were chosen because the name or the counterpart suggested
   an overlap; the category of the other files rests on names, the feature counts and the matching test files.
3. The counterparts were searched in `tests/test_*.py` and `tests/js/*.test.mjs` by the same file name and by shared words of the
   test names; each candidate below was checked by reading both sides. The numbers in brackets in the table are the **test
   functions** of the counterpart file (not parametrized cases).
4. One measurement: two tests that use no page (see candidates 15 and 16) were run once, pinned with `taskset -c 0,1`.

### Categories

- **browser only**: the assertions are about something only a real browser produces: pointer and touch drags, painted layout and
  measured sizes, focus and caret, key handling in a page, windows and viewports, colours and contrast, the clipboard, CSP
  enforcement, timers and animation, cookies and redirects, two pages that follow each other live.
- **partly browser**: the page shows or triggers a result that a model or the API decides (form values, saving, selection, lists,
  texts). The browser part is the **wiring** (the control calls the model, the DOM shows the result), usually next to a
  rule that has its own Python or JS tests. These files stay in the browser; some single tests in them are candidates.
- **could be API/JS**: every assertion is a result of data or a rule and the page only triggers it. **No whole file is in this
  category**; single tests are (the candidates).

## Inventory by file

`Tests` and `Est. s` are the collected tests and seconds of `ci_shards.json` (`*` = estimate: tests x 2.53 s). `Tier`: `core`,
`extended`, or `mixed core/extended` (test functions). The last column lists the counterparts in Python (`test_*.py`) and JS
(`*.test.mjs`) with the number of test functions; "none" means no file of that area was found.

| File | Tests | Est. s | Tier | Category | What it checks, why this category | Existing coverage (test functions) |
|---|--:|--:|---|---|---|---|
| `test_access.py` | 5 | 12.6* | core | browser only | redirect after sign-in, session cookie, live stream stops on 401 | `test_access.py` (13), `test_security.py` (38) |
| `test_action_contract.py` | 9 | 22.8* | extended | partly browser | trigger/output windows and input mapping rows (form values, names shown); Tab order | `test_action_contract.py` (10), `action-purpose.test.mjs` (3) |
| `test_action_purpose.py` | 5 | 12.6* | extended | partly browser | which kinds a menu offers per action purpose; tint and frame of the chosen type | `test_action_purpose.py` (9), `action-purpose.test.mjs` (3) |
| `test_activity.py` | 22 | 55.7* | mixed 19/2 | partly browser | history list order and live arrival; scroll, composer position, pulse, reduced motion | `test_activity.py` (23), `activity-model.test.mjs` (22) |
| `test_agent_editor_layout.py` | 4 | 22.6 | extended | browser only | version fold, input table breaking in pairs at narrow width (layout) | `fold-list.test.mjs` (5) |
| `test_agent_node_mapping.py` | 5 | 12.6* | core | partly browser | which references the mapping pickers offer (list content); the popup is the browser part | `reference-completion.test.mjs` (29), `agent-problems.test.mjs` (4) |
| `test_agent_rounds.py` | 1 | 2.5* | extended | partly browser | live growth of the rounds panel while an agent runs; limit note | `test_agent_loop.py` (12), `test_agent_turns.py` (13), `live-rounds.test.mjs` (4) |
| `test_agent_tool_state.py` | 2 | 5.1* | extended | browser only | colour of a tool card: green/red/dim and bubbles (appearance, animation) | `test_agent_tool_state.py` (5), `flow-bubbles.test.mjs` (4) |
| `test_agent_tools.py` | 3 | 7.6* | core | partly browser | attach a tool by drag from the Tools port; step lists tool calls | `agent-tools.test.mjs` (6), `test_agent_tools_graph.py` (9) |
| `test_agent_trace_content.py` | 1 | 2.5* | extended | partly browser | text, calls and prompts of a running and a finished agent in the trace | `trace-model.test.mjs` (18), `live-rounds.test.mjs` (4) |
| `test_agent_usage.py` | 3 | 7.6* | extended | partly browser | usage tab rows and links; draft mark | `test_agent_usage.py` (7) |
| `test_agents.py` | 21 | 53.1* | mixed 19/2 | partly browser | agent dialog: provider, versions, inputs order by handle, inspector, unsaved-changes guard; wide layout, sticky sidebar | `test_agents_api.py` (24), `test_providers_api.py` (36), `agents-model.test.mjs` (20) |
| `test_agents_page.py` | 5 | 12.6* | core | partly browser | agents list: selection, show-more cut, double click and keys, delete guard | `test_agents_api.py` (24), `agents-model.test.mjs` (20) |
| `test_answer_format.py` | 3 | 7.6* | core | partly browser | answer format set in editor and offered as data fields in a node window | `test_answer_format.py` (20), `test_answer_format_run.py` (6) |
| `test_approval.py` | 3 | 9.8 | core | partly browser | approval window: approve/reject take the branch; refusal keeps the question | `test_approval.py` (17) |
| `test_archive_view.py` | 12 | 30.4* | extended | partly browser | archive list/preview content; row overlap and scrolling at narrow width | `archive-model.test.mjs` (10), `test_card_actions.py` (19) |
| `test_artifact_fields.py` | 16 | 40.5* | mixed 13/3 | partly browser | field editor: save, remove warning, options rename; dialog growth, rail scroll, grip order | `test_artifact_fields.py` (30), `artifact-fields.test.mjs` (12), `test_field_schema.py` (12) |
| `test_artifact_node_ui.py` | 4 | 10.1* | extended | partly browser | artifact node pickers (shared combobox, card title under the number) | `test_artifact_node.py` (11), `combobox-model.test.mjs` (6) |
| `test_assistant_chat.py` | 10 | 25.3* | core | partly browser | conversation: answer with tool line, stop, busy state, markup as text, confirm/decline, paste, limit hint | `assistant-chat-model.test.mjs` (20), `assistant-chat-markdown.test.mjs` (4), `test_assistant_routes.py` (20), `test_assistant_session.py` (15) |
| `test_assistant_dock.py` | 15 | 37.9* | extended | browser only | undock/dock, drag by title bar, arrow keys, viewport clamp, first-paint state, storage (window behaviour) | `assistant-dock-model.test.mjs` (14) |
| `test_assistant_history.py` | 8 | 20.2* | extended | partly browser | history tab: reload continues conversation, delete after second step, paging, hover colour | `assistant-history-model.test.mjs` (11), `test_assistant_store.py` (18) |
| `test_assistant_mobile.py` | 4 | 10.1* | extended | browser only | phone: full-screen panel, touch target, keyboard shrinks viewport, overflow | `assistant-panel-model.test.mjs` (8) |
| `test_assistant_panel.py` | 7 | 17.7* | core | partly browser | entry button, panel stays open over navigation and reload, Escape, other tab untouched | `assistant-panel-model.test.mjs` (8) |
| `test_assistant_settings.py` | 4 | 21.1 | extended | partly browser | assistant settings form, tool accordion switches; German overflow, bar lengths | `test_assistant_tool_toggles.py` (10), `test_assistant_tool_areas.py` (7) |
| `test_assistant_settings_phone.py` | 25 | 63.2* | extended | browser only | panel on every settings page at phone size (viewport, attribute claim) | none |
| `test_assistant_ui_context.py` | 3 | 7.6* | extended | partly browser | which screen context the assistant receives (selected node, never credentials) | `test_assistant_ui_context.py` (15), `assistant-ui-context-model.test.mjs` (8) |
| `test_board.py` | 8 | 20.2* | core | partly browser | main path: empty board, create, validation, order, delete confirm; expired sign-in and stream refusal | `test_tasks.py` (54), `test_web.py` (43) |
| `test_board_search.py` | 12 | 30.4* | extended | partly browser | search field: query keeps URL and reload, focus, slash key, drag under a query; filter logic | `board-search.test.mjs` (6), `filters.test.mjs` (20) |
| `test_branching.py` | 7 | 17.7* | mixed 6/1 | partly browser | If/Switch configuration, ports, flow page, reference suggestions by keyboard, phone fit | `test_branching.py` (21), `test_if_node.py` (39), `branching-views.test.mjs` (8) |
| `test_card_body.py` | 4 | 10.1* | core | partly browser | read view shows finished text, edit shows original; warning for missing field | `test_card_body.py` (18), `test_card_body_api.py` (11), `body-model.test.mjs` (7) |
| `test_card_dialog_height.py` | 3 | 7.6* | extended | browser only | dialog height vs rail height, inner scrolling (layout) | none |
| `test_card_field_choice.py` | 3 | 7.6* | core | partly browser | a card field chosen as reference is stored and read back in two editors | `card-field-choice-model.test.mjs` (4) |
| `test_card_format.py` | 5 | 12.6* | extended | partly browser | format settings: custom tone preview, title/body drawn apart, bad hex | `test_card_format.py` (10), `card-rules.test.mjs` (13) |
| `test_card_icons.py` | 3 | 7.6* | extended | browser only | pin and shield position, gap, shared hover, keyboard order (icon list layout) | `card-icons.test.mjs` (2), `icon-list.test.mjs` (7) |
| `test_card_labels.py` | 7 | 20.8 | core | partly browser | label area, rule label colours, show-on-card, grip order by keyboard and pointer | `test_card_labels.py` (27), `label-model.test.mjs` (10) |
| `test_card_rules_ui.py` | 3 | 7.6* | extended | partly browser | rule built in dialog with preview card; delete rule asks | `test_card_rules.py` (38), `card-rules.test.mjs` (13), `rule-model.test.mjs` (13) |
| `test_card_source.py` | 11 | 27.8* | core | partly browser | card as input source of an agent: picker, fixed row, warnings, mapping reaches the model | `test_card_source.py` (46), `card-source.test.mjs` (5) |
| `test_card_state.py` | 7 | 17.7* | core | partly browser | status area: add value, rename, refused name, grip order, chips | `test_card_states.py` (18), `state-model.test.mjs` (8) |
| `test_card_title.py` | 3 | 7.6* | mixed 1/2 | browser only | action card height, edge port, reserved title lines (layout) | none |
| `test_changes_tab.py` | 3 | 7.6* | core | partly browser | changes tab: entries, load older, refresh on event; unknown kind readable | `changes-model.test.mjs` (7), `test_artifact_change_list.py` (7), `definition-changes-model.test.mjs` (7) |
| `test_comments.py` | 13 | 32.9* | core | partly browser | comments: write with Ctrl+Enter, edit in place, delete, live arrival, copy and expand long text | `test_comments.py` (13), `test_comment_editing.py` (4), `comment-format.test.mjs` (7) |
| `test_connect_menu.py` | 16 | 40.5* | core | partly browser | line released on the canvas opens the add menu; connect/replace/cancel; stage cases; German | `connect-plan.test.mjs` (14), `test_graphs.py` (32) |
| `test_connect_menu_limits.py` | 2 | 5.1* | extended | partly browser | refused connection restores the old one; read-only flow draws nothing | `connect-plan.test.mjs` (14) |
| `test_context_node.py` | 3 | 7.6* | core | partly browser | sources list add/order/edit, size limit typed in a unit, step shows what went in | `test_context_node.py` (29), `sources-model.test.mjs` (11), `size-model.test.mjs` (5) |
| `test_copy_button.py` | 10 | 22.6 | extended | browser only | clipboard copy, tick, scrollbar-aware position, glyph centring | `copy-model.test.mjs` (6), `clipboard.test.mjs` (10) |
| `test_credentials.py` | 4 | 10.1* | core | partly browser | token shown once, external credential stored without value, window layout | `test_credentials.py` (30), `test_secrets.py` (31) |
| `test_csp.py` | 13 | 32.9* | core | browser only | real browser enforcement of the policy: no violation on pages, inline script really blocked (one test is a header check) | `test_security.py` (38), `test_i18n.py` (16) |
| `test_custom_colour_chips.py` | 2 | 5.1* | extended | browser only | custom colour reaches the chip (painted colour) | `card-chips.test.mjs` (8), `colour-model.test.mjs` (5), `test_custom_colour_states_labels.py` (5) |
| `test_data_nodes_and_limits.py` | 4 | 10.1* | extended | partly browser | Edit Fields node, switch case operator, run limits form and bounds, old address redirect | `test_run_limits.py` (10), `test_edit_fields.py` (8), `test_setting_validators.py` (2) |
| `test_data_storage.py` | 11 | 27.8* | extended | partly browser | limits saved/previewed/applied after question; tabs in address; tooltips on focus; no overlap | `test_data_storage.py` (24), `limit-model.test.mjs` (7) |
| `test_dialog.py` | 34 | 86.0* | mixed 23/10 | partly browser | card dialog: view/edit/cancel/save, lane chip, parent picker, rail; width and height rules | `test_tasks.py` (54), `test_web.py` (43), `test_card_actions.py` (19) |
| `test_dialog_fill.py` | 11 | 27.8* | extended | browser only | text field fills the window and follows its size (layout) | none |
| `test_dialog_sizes.py` | 7 | 17.7* | extended | browser only | every dialog within the width cap and a narrow screen (measured sizes) | none |
| `test_dnd.py` | 14 | 35.4* | core | browser only | drag and drop of cards: reorder, between lanes, abort, rollback, swipe, keyboard move | `lane-order.test.mjs` (5), `move-buttons.test.mjs` (3), `test_lane_order.py` (7) |
| `test_drag_shape.py` | 16 | 40.7 | mixed 13/3 | browser only | ghost changes shape between expanded and collapsed lanes; sort rule and pin on drop | `pin-model.test.mjs` (7), `sort-model.test.mjs` (16), `test_pinned_cards.py` (18) |
| `test_dry_run_agent_input.py` | 1 | 2.5* | extended | partly browser | typed dry-run value reaches the agent; no false warning in its window | `test_dry_run.py` (31), `dry-run-model.test.mjs` (14) |
| `test_dry_run_live_flow.py` | 3 | 7.6* | core | partly browser | working node drawn with bubbles in a dry run and a normal run | `test_dry_run.py` (31), `flow-bubbles.test.mjs` (4) |
| `test_dry_run_stop.py` | 2 | 5.1* | extended | partly browser | start button becomes stop while a dry run runs; row follows without reload | `test_dry_run.py` (31), `dry-run-model.test.mjs` (14) |
| `test_dry_run_tab.py` | 12 | 30.4* | mixed 11/1 | partly browser | dry-run tab: form with defaults, test card, rows, emergency-stop lock, narrow stack | `dry-run-model.test.mjs` (14), `test_dry_run.py` (31), `test_dry_run_standalone.py` (12) |
| `test_editor.py` | 37 | 93.6* | mixed 35/2 | partly browser | pipeline editor: create/rename/delete, stages, connect by drag, bars, zoom, styles, link/unlink action | `test_graphs.py` (32), `test_graph_contract.py` (8), `graph-model.test.mjs` (7) |
| `test_editor_draft_events.py` | 3 | 7.6* | extended | partly browser | draft change from another client is announced; refresh offered | `draft-follow-model.test.mjs` (3) |
| `test_error_kind.py` | 4 | 10.1* | extended | partly browser | error kind keyword on failed step, mock error kind, on-limit setting kept with draft | `test_error_kind_flow.py` (4), `test_error_kind_mock.py` (2), `error-kinds-model.test.mjs` (4) |
| `test_error_output_sync.py` | 7 | 17.7* | extended | partly browser | On Fail definition and its uses stay in agreement; notice with counts; German | `test_error_output_sync.py` (15), `error-output-sync.test.mjs` (6) |
| `test_execute_command.py` | 3 | 7.6* | core | partly browser | Execute Command node: menu text, output limit unit, switched-off instance | `test_execution_nodes.py` (48), `test_local_tools.py` (22) |
| `test_execution_back.py` | 5 | 9.4 | core | partly browser | Back link names its origin; bad origin leads to the board | `back-link.test.mjs` (4), `test_history_global.py` (20) |
| `test_execution_flow.py` | 22 | 55.7* | mixed 21/1 | partly browser | run flow page: walked stages, passes, live status, place in URL, keyboard, guard shields | `test_execution_flow.py` (18), `visit-model.test.mjs` (26), `flow-guards.test.mjs` (5) |
| `test_execution_failure.py` | 5 | 16.2 | extended | browser only | why a run failed: the error at the node that failed (up to 100 characters whole, longer behind "Show error" in the reader window, with keyboard and focus) and the message at the top | `failure-model.test.mjs` (9) |
| `test_execution_nodes.py` | 8 | 20.2* | core | partly browser | Code and HTTP node settings persist; Tab indents; focus stays while typing | `test_execution_nodes.py` (48), `test_script_node.py` (88), `test_http_runner.py` (30) |
| `test_execution_queue.py` | 2 | 5.1* | extended | partly browser | queued row shows mark and place, can be cancelled; filter | `test_execution_queue.py` (29), `test_weighted_quota.py` (31) |
| `test_execution_trace.py` | 11 | 27.8* | mixed 9/2 | partly browser | trace register: newest round first, failed round red, live pill, layout of round header | `trace-model.test.mjs` (18), `live-rounds.test.mjs` (4), `test_agent_turns.py` (13) |
| `test_executions.py` | 39 | 98.7* | mixed 36/3 | partly browser | executions page: filters in URL, keyboard, load more, live hint, delete/stop guards, retention dialog | `test_history_global.py` (20), `test_retention_rules.py` (21), `filters.test.mjs` (20), `rule-list-model.test.mjs` (11) |
| `test_expand_text.py` | 5 | 12.6* | extended | browser only | expand control follows scroll size of a block (scroll geometry) | `copy-model.test.mjs` (6) |
| `test_field_rows_and_names.py` | 11 | 27.8* | extended | browser only | compact input rows in columns, narrow stacking, keyboard order across columns (layout) | `schema-fields-model.test.mjs` (11), `label-model.test.mjs` (10) |
| `test_for_each_editor.py` | 7 | 17.7* | core | partly browser | For Each in the add menu, way-back edge drawn below nodes, flow counts, history grouping | `test_for_each.py` (28), `loop-flow.test.mjs` (7), `loop-model.test.mjs` (6) |
| `test_github_postgres.py` | 3 | 7.6* | extended | partly browser | GitHub/Postgres node settings in inspector; tool attached below agent | `github-postgres.test.mjs` (7), `test_github_node.py` (35), `test_postgres_node.py` (22) |
| `test_graph_interaction.py` | 12 | 27.7 | core | browser only | canvas: right-button pan, frame selection, double click, bars, copy/cut/paste, menu search | `graph-model.test.mjs` (7), `selection.test.mjs` (4) |
| `test_graph_versions_panel.py` | 3 | 7.6* | core | partly browser | versions panel: publish, change, publish again; fold; findings dialog | `test_graph_versions.py` (17), `versions-model.test.mjs` (4), `findings-model.test.mjs` (8) |
| `test_grouped_archived.py` | 11 | 27.8* | extended | partly browser | archived children rows, accordion setting, header icon list, row outlines | `grouping-model.test.mjs` (28), `archive-model.test.mjs` (10) |
| `test_grouped_nested.py` | 6 | 15.2* | extended | partly browser | nested accordions: grandchild rows, deep search, depth limit, progress counts | `grouping-model.test.mjs` (28) |
| `test_grouped_overlay.py` | 9 | 15.2* | extended | partly browser | expand control from the fourth row, list height, window with two blocks, focus return, nested accordion of a child in the window | `grouping-model.test.mjs` (28) |
| `test_grouped_view.py` | 3 | 7.6* | extended | partly browser | personal setting for grouped view; child shown as row; search through parent | `grouping-model.test.mjs` (28), `test_personal_settings.py` (15) |
| `test_guard_forms.py` | 11 | 27.8* | extended | partly browser | guard attach dialog narrowing, editor columns, folded advanced fields, trigger kinds, German | `guards-model.test.mjs` (15), `form-plan.test.mjs` (8), `test_guards.py` (28) |
| `test_guard_handover.py` | 3 | 7.6* | extended | partly browser | guard consequence ask-the-user: question on card, approve goes on, reject starts nothing | `test_guard_handover.py` (18), `test_approval.py` (17) |
| `test_guard_inner_note.py` | 3 | 7.6* | extended | partly browser | popup explains why an inner guard cannot be detached; link | `guards-model.test.mjs` (15), `test_guards.py` (28) |
| `test_guard_scopes.py` | 5 | 12.6* | extended | partly browser | add popup stacking, guard entry and shield per node kind, mirrored popup | `guards-model.test.mjs` (15), `test_guard_lanes.py` (6) |
| `test_guard_versions.py` | 3 | 7.6* | extended | partly browser | guard draft/publish/discard in versions tab and window popup | `test_guard_versions.py` (12), `versions-model.test.mjs` (4) |
| `test_guards.py` | 16 | 40.5* | core | partly browser | guards page and editor: new, rename, delete guard, attach shield, round and stall guards act in a run | `test_guards.py` (28), `test_guard_monitor.py` (24), `guards-model.test.mjs` (15) |
| `test_guards_page.py` | 4 | 5.0 | core | partly browser | guard list: select/open/delete, panel, search, sort by use | `test_guards.py` (28) |
| `test_handbook_sync.py` | 1 | 2.5* | extended | partly browser | handbook update button: states, conditional request, failure keeps state (also writes a screenshot, see Findings) | `test_handbook_sync.py` (27), `handbook-model.test.mjs` (5) |
| `test_handover_tool.py` | 2 | 5.1* | extended | partly browser | hand-over fields list (add/edit/order); step shows what was handed over | `test_handover_tool.py` (10) |
| `test_help_overlay.py` | 2 | 5.1* | extended | browser only | help popup opens and returns focus; native tooltip kept on other fields | `help-doc-model.test.mjs` (4) |
| `test_history.py` | 23 | 58.2* | mixed 21/2 | partly browser | history tab: tabs ARIA and arrows, list, detail, delete guards, live update, phone width | `test_history.py` (23), `test_history_global.py` (20), `history-format.test.mjs` (14) |
| `test_i18n.py` | 3 | 7.6* | extended | partly browser | language switch translates pages and dialogs and survives reload | `test_i18n.py` (16), `i18n.test.mjs` (5) |
| `test_icon_list_glyphs.py` | 2 | 5.1* | extended | browser only | glyphs centred in their square, same size (painted geometry) | `icon-list.test.mjs` (7) |
| `test_if_conditions_dialog.py` | 16 | 40.5* | mixed 15/1 | partly browser | condition tree dialog: edit, types/operators, groups, keyboard, screen-reader names, narrow | `conditions-schema.test.mjs` (12), `conditions-model.test.mjs` (5), `expression-model.test.mjs` (13), `test_if_node.py` (39) |
| `test_lane_collapse.py` | 9 | 22.8* | mixed 7/2 | partly browser | folded lane shows count icons; widths; drop onto folded lane; search keeps icon lines | `lane-collapse-model.test.mjs` (2), `test_lane_collapsed.py` (4) |
| `test_lane_collapse_reorder.py` | 8 | 22.2 | extended | browser only | drag of icons inside and between collapsed lanes, alt-arrows, rollback | `lane-order.test.mjs` (5), `pin-model.test.mjs` (7), `test_lane_order.py` (7) |
| `test_lane_header.py` | 7 | 17.7* | extended | partly browser | which elements a lane header shows; settings for board default and lane override | `lane-header-model.test.mjs` (11), `test_lane_header.py` (6) |
| `test_lane_header_overflow.py` | 4 | 10.1* | extended | browser only | header elements fold into a popup when room is short; title minimum (measured width) | `lane-header-model.test.mjs` (11) |
| `test_lane_meaning.py` | 19 | 48.1* | mixed 18/1 | partly browser | lane rule editor actions; parent progress bar and check mark; move parent to done | `lane-meaning.test.mjs` (27), `test_lane_meaning.py` (29), `lane-rules.test.mjs` (4) |
| `test_lane_reorder.py` | 8 | 20.2* | extended | browser only | reorder lanes by handle drag and arrow keys; slide animation; failed save restores | `lane-order.test.mjs` (5), `test_lane_order.py` (7) |
| `test_lane_settings.py` | 14 | 35.4* | mixed 9/5 | partly browser | lane settings dialog: rules, look of the lane, dark theme, size on phone, delete style | `card-rules.test.mjs` (13), `rule-model.test.mjs` (13), `test_card_rules.py` (38) |
| `test_lane_sorting.py` | 7 | 17.7* | extended | partly browser | sorting criteria rule in lane settings; drag refused in a sorted lane; mark opens the tab | `sort-model.test.mjs` (16), `test_sort_rules.py` (11) |
| `test_lanes.py` | 21 | 53.1* | mixed 18/3 | partly browser | lane add/rename/delete flows, limits, keyboard menu, second tab follows, width sharing | `test_lanes.py` (26), `test_lane_names.py` (14), `test_lane_labels.py` (17) |
| `test_layout.py` | 10 | 25.3* | mixed 3/7 | browser only | theme toggle, sidebar collapse, narrow overlay, phone overflow, card look | `layout-model.test.mjs` (18) |
| `test_lists_ui.py` | 3 | 7.6* | extended | partly browser | list menu entries, numbered folded list, items-per-list limit saved/refused | `list-model.test.mjs` (4), `test_list_nodes.py` (26), `test_lists.py` (22) |
| `test_management_pager.py` | 2 | 5.7 | extended | browser only | pager has no background and covers no card (painted overlap) | none |
| `test_management_pages.py` | 10 | 25.3* | extended | partly browser | management pages: select/open/delete keys, search and tags, panel as sheet, graph tab | `preview-layout.test.mjs` (11), `test_graph_management.py` (5) |
| `test_markdown.py` | 15 | 37.9* | extended | partly browser | Markdown bar, shortcuts, preview, rendering of the sample; wide table, link popup | `markdown.test.mjs` (39), `references.test.mjs` (14), `markdown-edit.test.mjs` (22) |
| `test_menu_icons.py` | 5 | 12.6* | extended | partly browser | every add-menu entry has a glyph; kinds name their glyph in the manifest | `test_menu_kinds_addable.py` (4), `test_node_manifests.py` (28), `node-types.test.mjs` (24) |
| `test_mock_tab.py` | 6 | 15.2* | core | partly browser | mock tab: autosave while typing, pin on card, invalid JSON message, test case, keep as mock | `mock-model.test.mjs` (7), `test_mock_data.py` (16), `test_mock_cleaning.py` (5) |
| `test_needed_fields.py` | 3 | 7.6* | extended | partly browser | needed-fields block enables start; missing field named | `test_needed_fields.py` (11), `needs-model.test.mjs` (4) |
| `test_node_cards.py` | 5 | 12.6* | mixed 2/2 | browser only | icons inline, same size per behaviour, text readable on its colour (painted) | `node-types.test.mjs` (24) |
| `test_node_reference_names.py` | 1 | 2.5* | extended | partly browser | If node names the node it refers to in editor and run | `reference-names.test.mjs` (12), `test_name_resolution.py` (7) |
| `test_node_settings.py` | 16 | 40.5* | mixed 14/2 | partly browser | node settings dialog: columns, advanced fold, per-kind forms (GitHub, MCP, HTTP tool, Tavily) | `settings-plan.test.mjs` (11), `test_node_manifests.py` (28), `test_setting_metadata.py` (11) |
| `test_node_window.py` | 15 | 37.9* | core | partly browser | node window: opening by double click/Enter, ARIA registers, done/cancel/Escape guards, footer | `node-window-model.test.mjs` (9), `test_node_update_concurrency.py` (1) |
| `test_observe_history.py` | 3 | 7.6* | extended | partly browser | observed flag in history and kind filter | `test_observe_api.py` (16), `filters.test.mjs` (20), `observe-model.test.mjs` (7) |
| `test_observe_ui.py` | 9 | 19.3 | extended | partly browser | observe switch, eye popup, status bar order, stop sign, release; management chip | `observe-model.test.mjs` (7), `test_observe_mode.py` (27), `test_observe_api.py` (16) |
| `test_on_failure.py` | 4 | 10.1* | extended | partly browser | error output port shown only with the third value; hiding disconnects; German | `test_on_failure.py` (13), `error-output-sync.test.mjs` (6) |
| `test_page_size.py` | 7 | 17.7* | extended | partly browser | page size fills the area, choices, remembered step, phone loads twelve | `page-size.test.mjs` (9) |
| `test_parallel_limit.py` | 1 | 2.5* | extended | partly browser | parallel limit switch/number; a start above it queues and says why | `test_parallel_limit.py` (10), `test_execution_queue.py` (29) |
| `test_parent_picker_search.py` | 6 | 15.2* | extended | partly browser | parent picker search: focus, number/title match, Escape order, arrow keys | `parent-picker-model.test.mjs` (8), `combobox-model.test.mjs` (6) |
| `test_persist_policy.py` | 7 | 17.7* | extended | partly browser | save on blur/Enter only; caret kept during live events; select saves once | `persist-policy.test.mjs` (8) |
| `test_personal_settings.py` | 3 | 7.6* | extended | partly browser | personal page entry, switch saved at once, legend, decimal separator select | `test_personal_settings.py` (15), `personal-model.test.mjs` (3), `test_decimal_separator.py` (5) |
| `test_pinned_cards.py` | 8 | 20.2* | extended | partly browser | pin/unpin from dialog; pins stay on top under a rule; drag among pins | `test_pinned_cards.py` (18), `pin-model.test.mjs` (7) |
| `test_plaintext_secret_warning.py` | 3 | 7.6* | core | partly browser | token typed in a field refused on leaving; publication blocked by stored value | `test_plaintext_secret_check.py` (11), `test_secret_scan.py` (6) |
| `test_processing.py` | 3 | 7.6* | core | partly browser | start/stop in the dialog, locked while it runs, rail picks pipeline/stage/action | `start-target-model.test.mjs` (6), `test_task_target.py` (7) |
| `test_publication_popup.py` | 9 | 14.0 | extended | partly browser | draft mark popup: publish, discard after asking, refusal shown, findings | `versions-model.test.mjs` (4), `test_graph_versions.py` (17) |
| `test_questions.py` | 6 | 15.2* | core | partly browser | question chip live, answer window sends when filled, refused start, rail toggle, copy/expand | `test_questions.py` (14), `question-model.test.mjs` (8) |
| `test_quota_settings.py` | 2 | 5.1* | extended | partly browser | quota section: conversion line follows weights; zero weight, negative refused | `test_quota_settings.py` (10), `quota-model.test.mjs` (11) |
| `test_reference_lists.py` | 11 | 27.8* | extended | partly browser | the ${ popup offers the lists each field declares (per manifest) | `reference-completion.test.mjs` (29), `test_node_manifests.py` (28) |
| `test_references.py` | 7 | 17.7* | core | partly browser | # opens artifact menu with keyboard; references as links; missing target; number never reused | `references.test.mjs` (14), `test_tasks.py` (54), `test_id_references.py` (14) |
| `test_repeat_editor.py` | 7 | 17.7* | extended | partly browser | Repeat node in add menu, way-back edge, limit rounds saved/refused, flow and history rounds | `test_repeat.py` (53), `loop-flow.test.mjs` (7), `loop-model.test.mjs` (6) |
| `test_rerun.py` | 9 | 22.8* | extended | partly browser | rerun from history/executions asks when versions differ; started-by chips; who published | `rerun-model.test.mjs` (10), `test_rerun_execution.py` (7), `test_published_by.py` (1) |
| `test_retry_run.py` | 2 | 5.1* | extended | partly browser | retried node lists its tries; stop ends a wait between tries | `test_retry.py` (14) |
| `test_retry_setting.py` | 6 | 15.2* | extended | partly browser | retry setting: defaults, unit typed and kept in ms, wrong count refused, bin placement | `test_retry.py` (14), `duration-model.test.mjs` (6) |
| `test_reverse_connect.py` | 4 | 10.1* | extended | browser only | connection drawn from an input port by pointer drag; no-fit drop; node still moves | `connect-plan.test.mjs` (14) |
| `test_rule_move_ui.py` | 3 | 7.1 | extended | partly browser | move-to-lane action built in dialog; loop guard off; label moves card and history names rule | `test_rule_moves.py` (31), `lane-meaning.test.mjs` (27) |
| `test_run_context.py` | 1 | 2.5* | extended | partly browser | history detail shows the run context an action built (folded block, copy) | `test_run_context.py` (41), `context-format.test.mjs` (3) |
| `test_runtimes.py` | 11 | 27.8* | extended | partly browser | runtimes tab: install button per pinned version, outcomes, tooltip on disabled button, node overrides | `test_runtimes_api.py` (9), `runtime-model.test.mjs` (10) |
| `test_skip_marker.py` | 4 | 10.1* | extended | partly browser | skipped node drawn as passed with a marker; marker shape in icon list | `skip-marker.test.mjs` (3), `test_workbench_runs.py` (13) |
| `test_sso.py` | 3 | 7.6* | core | browser only | real redirect through a provider stub, landing page, refusal of unlisted user | `test_sso.py` (28), `test_oidc_refusals.py` (16) |
| `test_stage_geometry.py` | 27 | 68.3* | extended | partly browser | stage points, grips, snap/guides, inner border: the model is JS-tested, the pointer drag is the browser part | `geometry.test.mjs` (49), `connect-plan.test.mjs` (14) |
| `test_startup_findings_overlay.py` | 7 | 17.7* | extended | partly browser | findings window at load and live; acknowledge per row; Escape; German; ignored click while popping up | `system-model.test.mjs` (9), `findings-model.test.mjs` (8), `test_startup_findings.py` (23) |
| `test_stop_switch.py` | 7 | 17.7* | core | partly browser | emergency stop switch: ask naming running executions, banner on every page, start greyed | `test_stop_switch.py` (15), `stop-state.test.mjs` (3) |
| `test_sync.py` | 6 | 15.2* | core | browser only | second tab follows create/move/edit/delete live (event stream across two pages) | `test_events.py` (10), `test_event_contract.py` (4), `clients.test.mjs` (5) |
| `test_system_window.py` | 15 | 37.9* | extended | partly browser | combined system window sections, acknowledge rules, focus, German, other tab follows | `system-model.test.mjs` (9), `uncontrolled-model.test.mjs` (6) |
| `test_tool_edges.py` | 8 | 14.3 | extended | browser only | tool lines drawn clear of cards, same bar, style stored and drawn on the flow page | `edge-kinds.test.mjs` (10), `attachment-path.test.mjs` (3) |
| `test_ui_catalog.py` | 34 | 86.0* | extended | browser only | contrast computed from painted colours of every button variant/state; every button from the catalog | none |
| `test_uncontrolled_overlay.py` | 14 | 35.4* | extended | partly browser | overlay for system-ended executions: acknowledge rules, rerun, keyboard, focus on heading | `uncontrolled-model.test.mjs` (6), `test_uncontrolled_endings.py` (9) |
| `test_uniform_cards.py` | 7 | 17.7* | extended | browser only | all cards same size, grid wraps by room, editor draft mark (measured sizes) | none |
| `test_weighted_quota.py` | 2 | 5.1* | extended | partly browser | waiting row shows mark/weight and goes on by itself; cancel from list | `test_weighted_quota.py` (31), `test_quota_ledger.py` (10), `quota-model.test.mjs` (11) |
| `test_window_areas.py` | 12 | 30.4* | extended | browser only | arrange areas: drag a setting between areas, keys, stacking, own areas, German, themes | `layout-model.test.mjs` (18), `test_ui_layout.py` (25) |
| `test_window_layout.py` | 17 | 43.0* | extended | browser only | window arrange mode: handle, drag sections/fields, keys, export YAML, themes | `layout-model.test.mjs` (18), `test_ui_layout.py` (25), `test_window_rule.py` (2) |
| `test_workbench.py` | 3 | 7.6* | extended | partly browser | workbench node operations; explorer lists files, opens as text, downloads | `test_workbench.py` (18), `test_workbench_runs.py` (13) |
| `test_workbench_upload.py` | 4 | 10.1* | extended | partly browser | upload by button and by dropping; taken name dialog; refusal; removal after confirm | `test_workbench_upload.py` (26), `test_workbench_admin.py` (15) |

## Candidates to move

Only tests where **a counterpart exists today** or where the statement without a browser would be the same. Nothing is done;
each row is a proposal for the owner. "Time" is per test at 2.53 s (estimate) to 3.85 s (audit), except where measured.
"Risk" says what stops being proven if the browser test goes and nothing else is added.

| # | Test (`tests/e2e/`) | Tier | What the browser test also checks | Carried by | Time | Risk |
|--:|---|---|---|---|--:|---|
| 1 | `test_lane_meaning.py::test_no_check_mark_when_a_child_was_archived_from_a_lane_that_is_not_done` | core | the card draws "4 of 5" and the check button is hidden (DOM wiring) | server count: `tests/test_lane_meaning.py:505`; display rule: `tests/js/lane-meaning.test.mjs:49`; the wiring stays in `::test_the_check_mark_appears_when_every_child_is_done_and_one_click_moves_the_parent` and `::test_the_progress_follows_a_child_that_moves_while_the_page_is_open` | 2.5-3.9 s | low |
| 2 | `test_lane_meaning.py::test_a_child_archived_from_the_done_lane_still_counts_as_done_and_the_check_mark_is_offered` | core | "5 of 5" text and visible check button | `tests/test_lane_meaning.py:488`, `lane-meaning.test.mjs:54` (the same case, "7 of 7") | 2.5-3.9 s | low |
| 3 | `test_lane_meaning.py::test_no_check_mark_while_the_board_has_no_done_lane` | core | "0 of 2" text and hidden check button | `lane-meaning.test.mjs:66`; the server half (`children_done` without a done lane) is **not** shown in `tests/test_lane_meaning.py` by name, add one assertion there when moving | 2.5-3.9 s | low to medium |
| 4 | `test_parent_picker_search.py::test_the_number_without_a_hash_and_a_part_of_the_title_find_the_card` | extended | the typed text reaches the matcher in the open picker | `tests/js/parent-picker-model.test.mjs:32` (number with or without `#`, digits in titles) and `:14` (words, case) | 2.5-3.9 s | low |
| 5 | `test_parent_picker_search.py::test_the_descendants_and_the_card_itself_are_not_found` | extended | the picker list is built from the board (card, descendants left out) | `parent-picker-model.test.mjs:53` and `:14` | 2.5-3.9 s | low |
| 6 | `test_parent_picker_search.py::test_a_query_without_a_match_shows_the_hint_and_keeps_no_parent` | extended | the hint text appears | `parent-picker-model.test.mjs:47` (the rule); the hint line is DOM only | 2.5-3.9 s | low to medium (hint text) |
| 7 | `test_markdown.py::test_old_texts_read_as_they_always_did` | extended | the renderer is used in three places (dialog, comment, board card) | `tests/js/markdown.test.mjs:314`; the three places stay covered by `::test_the_sample_is_drawn_with_headings_a_list_a_quote_code_and_a_table` (dialog, comment) and `::test_a_list_is_drawn_in_the_card_dialog_and_the_first_words_of_the_card_are_plain` (card) | 2.5-3.9 s | low |
| 8 | `test_markdown.py::test_the_card_on_the_board_shows_plain_lines_without_block_marks_or_links` | extended | the board card calls the plain renderer | `markdown.test.mjs:454`, `tests/js/references.test.mjs:119` | 2.5-3.9 s | low to medium (one of two tests that look at the board card) |
| 9 | `test_markdown.py::test_a_reference_is_still_a_link_inside_the_formatting` | extended | title attribute of the link, `strong a.ref`, the card draws no link | `references.test.mjs:98` and `:119` | 2.5-3.9 s | low |
| 10 | `test_board_search.py::test_a_title_query_keeps_the_cards_whose_title_has_it_and_never_looks_at_the_body` | extended | typing in the field filters the board and the badge says "1 card matches" | `tests/js/board-search.test.mjs:17`, `:32` (accents folded), `:40` (body not read), `:45` (tally); wiring stays in `::test_a_reload_and_a_link_keep_the_query` and `::test_the_badges_say_how_many_match_and_a_lane_without_a_match_says_so` | 2.5-3.9 s | low |
| 11 | `test_board_search.py::test_a_number_finds_the_card_and_a_hash_number_finds_only_the_card` | extended | same as 10 | `board-search.test.mjs:24` | 2.5-3.9 s | low |
| 12 | `test_error_output_sync.py::test_switching_on_fail_off_disconnects_the_uses_and_says_how_many` | extended | the alert "Disconnected 2 connections" is drawn | `tests/test_error_output_sync.py:116` (edges gone, modes), `tests/js/error-output-sync.test.mjs:13` and `:22` (the sentence); the editor wiring stays in `::test_on_fail_in_the_definition_gives_the_use_its_error_output` | 2.5-3.9 s | medium (the alert element) |
| 13 | `test_execution_back.py::test_without_an_origin_or_with_a_bad_one_back_is_the_board` | core | the page puts the resulting `href` on the link; **4 page loads** in one test | `tests/js/back-link.test.mjs:13` (the rule: nothing outside the list is taken) | 2.5-3.9 s, or about two thirds of it if cut to one page load | low (reduce, not delete: keep one load) |
| 14 | `test_archive_view.py::test_a_card_whose_lane_is_gone_says_so_instead_of_showing_nothing` | extended | the label "(lane no longer exists)" on a tile, with a stubbed API answer | `tests/js/archive-model.test.mjs:49` (a lane that is gone is said so) | 2.5-3.9 s | low |
| 15 | `test_references.py::test_a_new_artifact_never_reuses_a_deleted_number` | core | **nothing**: it never opens a page, only the API | `tests/test_tasks.py:567` (same statement, 2 and 3), `tests/test_history.py:163` | about 0.4 s (setup of the page fixture plus teardown, measured) | none |
| 16 | `test_csp.py::test_the_policy_is_strict_on_every_page` | core | **nothing browser**: `httpx` reads the header of 6 paths (`/pipelines`, `/actions`, `/executions`, a flow page are SPA routes) | `tests/test_security.py:216` (`/` only), `tests/test_i18n.py:173`; add the 5 other paths to one of them | about 0.95 s (measured: 0.15 setup, 0.42 call, 0.38 teardown) | low (the paths are the only addition) |

Measurement for 15 and 16: `taskset -c 0,1 python3 -m pytest <both> -m e2e --durations=0 --durations-min=0`: 15 spends 0.07 s in
the call and 0.14 s in the teardown, 16 spends 0.15 + 0.42 + 0.38 s; the 8.1 s of setup in the same run is the session server start
(paid once by the first test). So a "browser" test that uses no page costs **under 1 s**, not 2.5 s: the 2.53 s average does not
describe them.

**The five most important** (saving x certainty): 1-3 (`test_lane_meaning.py`, three tests, all in `core`, triple coverage: server
count, JS display rule, remaining wiring tests); 4-6 (`test_parent_picker_search.py`, three tests); 7-9 (`test_markdown.py`, three tests);
10-11 (`test_board_search.py`, two tests); 12 (`test_error_output_sync.py`, one test, the only one with a medium risk because of the alert).
Together 12 tests, about 30 s at 2.53 s (46 s at 3.85 s). Candidates 13 to 16 are small and easy, but yield about 5 s together.

### What would have to be written new

Nothing for 1-14 (the JS and Python tests exist). 3 may need one assertion in `tests/test_lane_meaning.py`, 16 the extra paths in
`tests/test_security.py`. No new test file.

### Second look (not proposed)

These files have a JS model test for the same logic, but the browser test proves that a **real pointer, key or event** reaches the
model, so the proposal is not to move them. They are the pool to look at when the owner wants more: `test_stage_geometry.py` (27
tests; `geometry.test.mjs` 45 tests has the same cases: snap, clamp, grips, loop path; the browser tests measure the painted ports
after a real drag), `test_connect_menu.py` (16; `connect-plan.test.mjs` 14), `test_grouped_archived.py`, `_nested.py`, `_overlay.py`,
`_view.py` (29 together; `grouping-model.test.mjs` 28), `test_if_conditions_dialog.py` (16; `conditions-schema` and `expression-model`),
`test_lane_sorting.py` (7; `sort-model.test.mjs` 15), `test_pinned_cards.py` (8; `pin-model.test.mjs` 7), `test_persist_policy.py`
(7; `persist-policy.test.mjs` 8), `test_page_size.py` (7; `page-size.test.mjs` 9), and the rest of `test_lane_meaning.py`,
`test_markdown.py`, `test_board_search.py`, `test_parent_picker_search.py`. About 155 tests (12 %). A saving would need a per-test
review of what the page adds, and in most of them the answer is "the wiring", which only a browser shows.

## Server start per file

Measured (`test-time-report.md`, section 2): one start of `_serve` is 6.3 s (`alembic upgrade head` as a subprocess about 3.3 s, then
`uvicorn` up and `/health`); there are 12 call sites in `tests/e2e` (two in `conftest.py`: the session server and the secured one;
ten in test files, each with module scope). 12 x 6.3 s = **76 s, 1.6 % of 4,652 s** (2.4 % of the estimated 3,158.6 s).

Assessment:

- **Sharing one server between files does not work without interaction.** The ten file-local servers exist because each starts with
  its own settings (`http_allow_private_networks`, `code_nodes_enabled=false`, the OIDC provider of `test_sso.py`, a provider and
  data for `test_agents.py`, the handbook source, the findings state). A shared server would need one settings set for all of them,
  and some tests set state on the server that the others must not see (`test_startup_findings_overlay.py` and `test_system_window.py`
  reset the findings of their own server).
- **The cost is not in the number of servers.** Every file that is not in the ten pays nothing extra, and the CI runs the browser tests in four
  blocks, so each block starts the session server once (4 x 6.3 s) whatever is done to the files.
- **A trivial, interaction-free gain exists** (proposal only, not done and not measured for the browser tests): `_serve` could copy a
  migrated template database instead of running `alembic upgrade head` in a subprocess, as `_revision_template` does for the Python
  tests (copy 3 ms against 3.25 s). That would take about 3.3 s of each of the 12 starts, about **40 s (0.8 %)**, and touches only
  `tests/e2e/conftest.py`. The gain is small; it is listed because it is the only item here without a side effect on any test.
- **Larger than all server starts together:** the `api` fixture empties the server before each test with about 25 HTTP calls,
  0.275 s per test in the timed run (`test-time-report.md`, section 2): 1,249 x 0.275 s is about **340 s, 10.9 % of the estimated browser
  time**. It was measured on a 104-test sample only. A cheaper reset (only what the test created, or one reset call on the server) is
  the item to look at first if the owner wants to lower the fixed cost per test; it is not part of this card.

## Findings on the way

None of these was touched (the task forbids changing a test).

1. `tests/e2e/test_handbook_sync.py:90` calls `page.screenshot(path=...)` with an **absolute path into a scratchpad folder of an agent
   session** (`/tmp/claude-.../scratchpad/screens/handbook-failed.png`). It is a leftover: it writes a file outside the repository at every
   run, on every machine. The three other screenshot calls (`test_assistant_dock.py`, `test_assistant_mobile.py`,
   `test_assistant_settings_phone.py`) write only when `OPENARTIFACT_SCREENS` is set.
2. `tests/e2e/test_startup_findings_overlay.py:27` and `tests/e2e/test_system_window.py:29` call `_serve(..., log_levle="info", prot="2910")`
   (and `"2911"`). `_serve` turns every keyword into `OPENARTIFACT_<KEY>`, so these become `OPENARTIFACT_LOG_LEVLE` and
   `OPENARTIFACT_PROT`, names no setting has (`openartifact/config.py:38` has `extra="ignore"`): the intended log level is **silently ignored**, and a port
   typed this way would not have worked anyway, because `_serve` sets `OPENARTIFACT_PORT` to a free port itself. Harmless today, wrong as written.
3. Two "browser" tests use no page (candidates 15 and 16); both are marked `e2e` only because they sit below `tests/e2e/`.
4. `docs/guides/testing.md` still says "about 240 tests" for the browser suite and "roughly 12 minutes"; the suite has 1,249 tests.
5. Of the 1,166 test functions, **103 (8.8 %) have a docstring**; no check exists that says what only the browser shows.

## Not checked

- The **bodies of about 1,120 of the 1,166 tests** were not read: the category of each file rests on the test names, the feature counts
  (drag, keyboard, bounding box, computed style, clipboard) and the counterpart files. A file marked "partly browser" may hold more
  tests with a counterpart than the 16 found; a file marked "browser only" is marked from its names and feature counts.
- Whether each counterpart **fails when the behaviour breaks** (mutation check) was not tried for any of the 16 candidates; only that
  the same statement is asserted.
- **No browser run** of the whole suite and no per-file time: the seconds are `ci_shards.json` (15 files measured, 140 estimated).
- The tiers of the 16 candidates are as in `tests/ci_tiers.json` of this commit; another agent changes that file now.
- Python tests of the same functions were found by name and by shared words; a counterpart under a different vocabulary may exist.
- JS tests run in CI as one step (`node --test 'tests/js/*.test.mjs'`), outside the tiers: moving a `core` browser test to a JS test
  makes it run in every job, not only in the `core` blocks.
