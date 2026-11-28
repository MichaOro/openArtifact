# Architecture Decision Records

One file per decision, numbered in sequence (`NNN-short-kebab-title.md`). The format and the rules for changing
an accepted ADR are in [`TEMPLATE.md`](TEMPLATE.md) and [docs/README.md](../../README.md). Accepted ADRs keep their
history: when reality changes, a dated `Update (YYYY-MM-DD): title` section and the relation lines on both ADRs
record it. The index in [arc42 chapter 9](../arc42/09-architecture-decisions.md) follows this one.

**Status values:** *Proposed*; *Accepted*; *Superseded* (replaced entirely by a newer ADR); *Deprecated* (no longer
relevant, nothing replaces it). **Relations** are written on both sides.

| ADR | Title | Status | Date | Relations |
|-----|-------|--------|------|-----------|
| [001](001-project-initialization.md) | Project Initialization | Accepted | 2026-11-18 | — |
| [002](002-application-language.md) | Application Language | Accepted | 2026-11-18 | — |
| [003](003-backend-framework.md) | Backend Framework | Accepted | 2026-11-18 | — |
| [004](004-frontend-approach.md) | Frontend Approach | Superseded | 2026-11-18 | superseded by ADR-010 |
| [005](005-database-persistence.md) | Database and Persistence | Accepted | 2026-11-18 | amended by ADR-020 |
| [006](006-api-design.md) | API Design | Accepted | 2026-11-18 | amended by ADR-010, ADR-016 |
| [007](007-docker-distribution.md) | Docker Distribution and Deployment Model | Accepted | 2026-11-18 | amended by ADR-020 |
| [008](008-security-operations.md) | Security and Operations Foundation | Accepted | 2026-11-18 | amended by ADR-016, ADR-017, ADR-023, ADR-024 |
| [009](009-technology-summary.md) | Technology Summary and Implementation Roadmap | Deprecated | 2026-11-18 | amended by ADR-011, ADR-020 |
| [010](010-frontend-without-htmx.md) | Frontend without HTMX — Server-rendered Shell with Vanilla JavaScript | Accepted | 2026-11-20 | supersedes ADR-004; amends ADR-006; amended by ADR-029 |
| [011](011-board-interactions-sse-and-pointer-dnd.md) | Board interactions — SSE-driven UI and Pointer-Events drag & drop | Accepted | 2026-11-20 | amends ADR-009 |
| [012](012-workflow-definition-editor.md) | Pipeline and action definitions as a graph, edited on a canvas | Accepted | 2026-11-21 | amended by ADR-014, ADR-015, ADR-030 |
| [013](013-execution-engine-and-runs.md) | Execution engine and pipeline runs | Accepted | 2026-11-21 | amended by ADR-015, ADR-018, ADR-021, ADR-025, ADR-026 |
| [014](014-building-blocks-and-extension-points.md) | Building blocks and extension points | Accepted | 2026-11-21 | amends ADR-012; amended by ADR-019, ADR-021, ADR-022, ADR-030 |
| [015](015-vocabulary-and-storage-names.md) | Vocabulary and storage names | Accepted | 2026-11-21 | amends ADR-012, ADR-013; amended by ADR-016 |
| [016](016-access-protection-integration-api-and-mcp.md) | Access protection, integration API and MCP | Accepted | 2026-11-21 | amends ADR-006, ADR-008, ADR-015; amended by ADR-017, ADR-026 |
| [017](017-request-hardening-and-signed-sessions.md) | Request hardening and signed, expiring sessions | Accepted | 2026-11-22 | amends ADR-008, ADR-016; amended by ADR-023, ADR-024 |
| [018](018-typed-runs-one-error-one-persistence-rule.md) | Typed runs, one refusal error, one persistence rule | Accepted | 2026-11-22 | amends ADR-013; amended by ADR-032 |
| [019](019-module-boundaries-and-single-sources.md) | Module boundaries and single sources | Accepted | 2026-11-22 | amends ADR-014; amended by ADR-022, ADR-032 |
| [020](020-sqlite-stays-postgres-as-data-source.md) | SQLite stays; PostgreSQL only as a data source | Accepted | 2026-11-22 | amends ADR-005, ADR-007, ADR-009 |
| [021](021-execution-nodes-as-executors.md) | Execution nodes as executors | Accepted | 2026-11-22 | amends ADR-013, ADR-014 |
| [022](022-node-settings-as-json-config.md) | Node settings as JSON config | Accepted | 2026-11-22 | amends ADR-014, ADR-019 |
| [023](023-safety-model-of-execution-nodes.md) | Safety model of execution nodes | Accepted | 2026-11-22 | amends ADR-008, ADR-017 |
| [024](024-credential-store.md) | Credential store | Accepted | 2026-11-22 | amends ADR-008, ADR-017 |
| [025](025-execution-history-and-retention.md) | Execution history and retention | Accepted | 2026-11-22 | amends ADR-013; amended by ADR-027, ADR-028 |
| [026](026-origin-of-a-run-started-by.md) | Origin of a run (`started_by`) | Accepted | 2026-11-22 | amends ADR-013, ADR-016 |
| [027](027-execution-flow-by-replay-over-the-frozen-snapshot.md) | Execution flow by replay over the frozen snapshot | Accepted | 2026-11-22 | amends ADR-025 |
| [028](028-global-executions-page-and-keyset-paging.md) | Global executions page and keyset paging | Accepted | 2026-11-22 | amends ADR-025 |
| [029](029-dialog-system.md) | Dialog system | Accepted | 2026-11-22 | amends ADR-010 |
| [030](030-accessibility-scope.md) | Accessibility scope | Accepted | 2026-11-22 | amends ADR-012, ADR-014 |
| [031](031-licence-apache-2-0.md) | Licence Apache-2.0 | Accepted | 2026-11-22 | — |
| [032](032-removal-of-the-unused-workspace-model.md) | Removal of the unused workspace model (Project/WorkItem) and repositories | Accepted | 2026-11-22 | amends ADR-018, ADR-019 |
| [033](033-run-context.md) | Run context | Accepted | 2026-11-22 | amends ADR-021, ADR-025 |
| [034](034-branching-nodes-and-reference-suggestions.md) | Branching nodes and reference suggestions | Accepted | 2026-11-22 | amends ADR-021, ADR-022 |
| [035](035-artifact-types-and-card-parameters.md) | Artifact types and card parameters | Superseded by ADR-044 | 2026-11-22 | amends ADR-022, ADR-033 |
| [036](036-ui-conventions-and-lane-settings.md) | UI conventions and lane settings | Accepted | 2026-11-22 | amends ADR-011, ADR-029 |
| [037](037-agent-harness.md) | Agent harness: agents, LLM providers, the agent node | Accepted | 2026-11-22 | amends ADR-021, ADR-022, ADR-024, ADR-025, ADR-027, ADR-033 |
| [038](038-repository-layout.md) | Repository layout: one Python project at the root | Accepted | 2026-11-23 | amends ADR-001, ADR-019 |
| [039](039-edit-fields-switch-rules-and-run-limits.md) | Edit Fields node, a rule per Switch case, run limits as settings | Accepted | 2026-11-23 | amends ADR-013, ADR-033, ADR-034 |
| [040](040-agent-tools.md) | Tools for agents: tool nodes, MCP Client Tool, a bounded loop | Accepted | 2026-11-23 | amends ADR-012, ADR-037 |
| [041](041-github-and-postgres-nodes.md) | The GitHub node and Postgres: an action node and a tool for agents | Accepted | 2026-11-23 | amends ADR-012, ADR-020, ADR-040 |
| [042](042-provider-addresses.md) | The address of an LLM provider is just an address; http needs a confirmation | Accepted | 2026-11-23 | amends ADR-037 |
| [043](043-single-sign-on-oidc.md) | Single sign-on through OpenID Connect next to the API token | Accepted | 2026-11-23 | amends ADR-017 |
| [044](044-artifact-fields.md) | Artifact fields: global custom fields instead of artifact types | Accepted | 2026-11-23 | supersedes ADR-035 |
| [045](045-agent-editor-progressive-disclosure.md) | The agent editor: tabs, an options panel, switches that are kept but not in effect when off | Accepted | 2026-11-23 | amends ADR-037 |
| [046](046-optional-model-and-limit-settings.md) | Model and limit settings of an agent are optional; not set is not the default | Accepted | 2026-11-23 | amends ADR-037, ADR-045 |
| [047](047-agent-versions-and-use.md) | Versions & use of an agent: two columns, Open and Remove reference | Accepted | 2026-11-23 | amends ADR-045 |
| [048](048-identity-header-and-inline-editing.md) | One identity header and one inline editing for resources | Accepted | 2026-11-23 | amends ADR-045 |
| [049](049-version-view-and-leave-guard.md) | A version can be looked at; the page's own links ask before unsaved changes are lost | Accepted | 2026-11-23 | amends ADR-047 |
| [050](050-artifact-field-editor-and-multi-select.md) | The artifact field editor in two panes; multi select; renamed options keep their values | Accepted | 2026-11-23 | amends ADR-044 |
| [051](051-managed-credentials.md) | Managed credentials: internal tokens and external secrets under one service | Accepted | 2026-11-23 | extends ADR-024, ADR-043 |
| [052](052-retention-rules-and-rule-builder.md) | Retention rules for executions and a reusable rule builder | Accepted | 2026-11-23 | amends ADR-039 |
| [053](053-canonical-node-configuration.md) | One configuration experience for every node: sections, levels, inheritance | Accepted | 2026-11-23 | amends ADR-022, ADR-046 |
| [054](054-node-kinds-as-yaml-manifests.md) | Node kinds are declared as YAML manifests | Accepted | 2026-11-23 | amends ADR-014, ADR-022, ADR-053 |
| [055](055-comments-on-artifacts.md) | Comments on artifacts, who wrote them, and the Artifact node | Accepted | 2026-11-23 | amends ADR-051, ADR-054 |
| [056](056-internationalisation.md) | Internationalisation: English source, a dictionary per language | Accepted | 2026-11-23 | amends ADR-054 |
| [057](057-per-artifact-history-policy-removed.md) | The per-artifact history policy is removed; retention rules replace it | Accepted | 2026-11-23 | amends ADR-025, ADR-052 |
| [058](058-activity-log-of-artifacts.md) | The activity of artifacts: what changed, who did it, comments, one slim line per delete action | Accepted | 2026-11-24 | amends ADR-025, ADR-055 |
| [059](059-one-catalog-of-ui-building-blocks.md) | One catalog of UI building blocks: one definition per control, tokens for both themes, contrast that is tested; a window that saves carries its name in its title | Accepted | 2026-11-24 | amends ADR-036 |
| [060](060-guards.md) | Guards: scoped, event or interval driven specialised actions; one rule system; a guard library of definitions and attachments | Accepted | 2026-11-24 | amends ADR-052, ADR-058, ADR-039 |
| [061](061-what-a-failure-does.md) | What a failure does: Stop, Continue, or the error output (three values of *If the node fails*, for nodes and actions) | Accepted | 2026-11-24 | amends ADR-039, ADR-054, ADR-060 |
| [062](062-configuration-windows-as-data.md) | Configuration windows as data: a form manifest (YAML) per window, one renderer, widgets from a registry, texts overridable per language; the guard editor as the pilot | Accepted | 2026-11-24 | amends ADR-059, ADR-060 |
| [063](063-rearranging-manifest-windows.md) | Rearranging manifest windows: a layout layer in the data store over the shipped YAML, a handle on the top edge, an arrange view with drag and keys, reset and export | Accepted | 2026-11-24 | amends ADR-062, ADR-053, ADR-054 |
| [064](064-the-card-is-a-source-of-the-run.md) | The card is a source of the run: `${card.title}`, `body`, `number`, `id`, `text` always exist next to the custom fields, an empty field is empty text, an agent input of type artifact, a resolved preview, reserved field names |
| [065](065-every-window-is-a-form-manifest.md) | Every window is a form manifest: each new window or overlay that asks for something is a YAML form with the layout handle; handmade ones are named exceptions with a reason, kept by a test; the credential window moved first | Accepted | 2026-11-25 | amends ADR-062, ADR-059 |
| [066](066-modular-navigation.md) | Modular navigation: every entry is an object of a `NavEntry` class registered once in a `NavigationRegistry` (`app.state.navigation`), the sidebar, the rail and the active entry are drawn from it at every request, the active entry is the longest path prefix (no `active_nav` in routes), `visible_when` is a plain function that is logged when it fails, and a test keeps every page in the navigation |
| [067](067-pipeline-actions-and-guard-actions.md) | Pipeline actions and guard actions: an action definition is for pipelines or for guards (chosen when made, exclusive, changed with protection); a node kind says in which it may be used, with a hook for permissions | Accepted | 2026-11-25 | amends ADR-060, ADR-054 |
| [068](068-sqlite-node-for-guard-actions.md) | The SQLite node and tool: read-only SQL on the application's own data for guard actions, enforced by the database (read-only file, authorizer, listed `v_guard_*` views, a fixed floor of secrets), data sources registered by name | Accepted | 2026-11-25 | amends ADR-041, ADR-060 |
| [069](069-management-pages.md) | Management pages: one way to use the pages of pipelines, actions, agents and guards (click selects and shows the panel, double click and the pencil open, the bin asks first, keys), one frame component, a picture of the graph laid out from its structure (a row or a column), description and tags for pipelines and actions | Accepted | 2026-11-25 | amends ADR-059, ADR-065 |
| [070](070-versions-of-actions-and-pipelines.md) | Versions of pipelines and actions: a draft and published versions (frozen copies of the graph), publish and publish again in the panel, executions read the published version and fall back to the draft | Accepted | 2026-11-25 | amends ADR-015, ADR-067, ADR-069 |
| [071](071-card-rules.md) | Card rules: when a condition holds for a card, a lane or the board sets it as done, hides (archives) it, deletes an archived one, gives it a label or a colour; marks are derived when read, archive and delete are done by a sweeper with safeguards | Accepted | 2026-11-25 | amends ADR-036, ADR-052, ADR-060 |
| [072](072-result-contract.md) | The result contract: every node that ran leaves `success`, `outcome`, `reason`, `output`, `data`, `attempts` and `duration_ms`; `success` is derived from the outcome and asked as `${(Node).success}` | Accepted | 2026-11-26 | amends ADR-033, ADR-054 |
| [073](073-retry-on-fail.md) | Retry on fail: an optional setting of every node that runs something and of an action (2 to 10 tries, a wait of 0 to 10 minutes), only the failing node is tried again, the wait ends at once with Stop, the tries are `attempts` and `detail.tries` of one step | Accepted | 2026-11-26 | amends ADR-061, ADR-053, ADR-054 |
| [074](074-setting-row-and-durations.md) | The setting row (label, control, end action, no overlap) and durations as a number with a unit (ms, sec, min) | Accepted | 2026-11-26 | amends ADR-053, ADR-059 |
| [075](075-execute-command-node.md) | The Code node is called Execute Command, is off by default and has an output limit of its own | Accepted | 2026-11-26 | amends ADR-021, ADR-023, ADR-053, ADR-059, ADR-074 |
| [076](076-stop-switch.md) | The emergency stop: one global switch that blocks every execution | Accepted | 2026-11-26 | amends ADR-062, ADR-028 |
| [077](077-markdown-in-long-texts.md) | Markdown in the long texts: stored as written, a small subset (bold, italic, strikethrough, bullet lists) drawn by one safe renderer, a bar under the field | Accepted | 2026-11-26 | amends ADR-055, ADR-059, ADR-064 |
| [078](078-build-context-node.md) | The Build Context node: one package for an agent from the card, its neighbours and earlier results, within a size limit, with a list of what went in and what was left out | Accepted | 2026-11-26 | amends ADR-054, ADR-053, ADR-072 |
| [079](079-openartifact-mcp-tool.md) | The OpenArtifact MCP Tool: the board tools of the MCP server (with tools to tidy up many cards) for an agent in a run, in this process, read only until *Allow writes* | Accepted | 2026-11-26 | amends ADR-040, ADR-054, ADR-071 |
| [080](080-hand-over-tool.md) | The Hand Over Tool: a model hands over a document with the fields you define, the server checks every call, a later node reads it as the result of the tool node | Accepted | 2026-11-26 | amends ADR-040, ADR-054, ADR-072, ADR-078 |
| [081](081-guard-versions.md) | Versions of guard definitions: a draft and published versions, a new guard watches nothing until it is published, an execution freezes the published version, switching on or off stays immediate | Accepted | 2026-11-26 | amends ADR-060, ADR-070 |
| [082](082-references-by-id-and-the-publish-check.md) | References by the id of a node, numbered placements (Name #n) and the check before publishing: errors and warnings in a confirmation window | Accepted | 2026-11-26 | amends ADR-033, ADR-070 |
| [083](083-inputs-and-outputs-of-actions.md) | Inputs on the Trigger, outputs on the Output: the node that runs an action maps the inputs and its outputs are its result, read by its id | Accepted | 2026-11-26 | amends ADR-033, ADR-072, ADR-054 |
| [084](084-data-storage.md) | Data storage: limits the user sets in Settings, Personal (all empty by default), a pass that does exactly what its preview shows, step data emptied but never cards, comments or history, the log truncated and Shrink database | Accepted | 2026-11-26 | amends ADR-052, ADR-066 |
| [085](085-answer-format-of-an-agent.md) | The answer format of an agent: the final answer as a checked document (flat fields, the module of the Hand Over Tool), a report tool, one repair, the fields as the node's data | Accepted | 2026-11-26 | amends ADR-040, ADR-047, ADR-054, ADR-072, ADR-080 |
| [086](086-dry-run.md) | The dry run: a run under real conditions that skips what writes; every node kind declares its effect (none, read, write, mixed); skipped steps say what they would have done; draft or published version | Accepted | 2026-11-26 | amends ADR-054, ADR-070, ADR-076 |
| [087](087-mock-data-for-the-dry-run.md) | Mock data: a node of the draft hands over a stored result in a dry run (never in a real run or a published version); from the last run or a history step; test cases for the Trigger | Accepted | 2026-11-27 | amends ADR-086, ADR-070 |
| [088](088-observe-mode.md) | Observe mode: a pipeline whose every run is a dry run, set with a publication; the end blocks starts until the owner releases or observes again; a node that waits for a skipped write ends the run as done | Accepted | 2026-11-27 | amends ADR-086, ADR-070, ADR-082 |
| [089](089-card-less-dry-run-and-action-by-itself.md) | A dry run needs no card (a hidden technical card per graph), an action's dry run runs the action by itself up to its Output, and the execution page's Back button knows where it was opened from | Accepted | 2026-11-27 | amends ADR-086, ADR-087 |
| [090](090-lane-ids-and-names.md) | A lane has an id (uuid) and a name (its title); the key it was made from says nothing after a rename: MCP speaks names and ids, an unknown lane is an error that lists the lanes | Accepted | 2026-11-27 | amends ADR-011, ADR-036 |
| [091](091-board-search.md) | The board has a search by title and number (never the body): a client-side filter, `#154` is the number, the query is in the address, a card made by hand stays shown |
| [092](092-reorder-the-lanes.md) | The lanes can be reordered in a mode of the board (menu *Reorganize lanes*): handles above the lanes, only lanes move, saved by `POST /api/lanes/order`, MCP stays read-only |
| [093](093-kinds-of-connection-are-data.md) | One pipeline for every connection: the kinds of connection (flow, a tool's attachment, later ones) are rows of a table; the tool connection gets the bar and the three line styles; a test keeps kind checks out of the common code |
| [094](094-one-process-per-data-directory-lock.md) | One process per data directory: an exclusive `flock` on `openartifact.lock`, taken before recovery and held for the app's life; a second process is refused at start, a file system without locks only warns | Accepted | 2026-11-27 | amends ADR-020 |
| [095](095-grouped-board-view.md) | The board has a Grouped view (personal setting *Board view*): a card with a parent and no children of its own is a row in the accordion of its parent, every card keeps its lane, the classic view puts all back | Accepted | 2026-11-28 | amends ADR-011, ADR-091 |
| [096](096-expand-a-long-text-in-the-reader.md) | A text that scrolls can be opened whole in the reader window, next to the copy button: the artifact dialog's shape up to the screen edge, a copy button and no expand control inside | Accepted | 2026-11-28 | adds to the copy button; one more dialog size (ADR-059) |
| [097](097-card-state.md) | A card has one **state** (shown as *Status*, stored and spoken as `state` because `status` is the lane): values and the field's title are the user's, the preset is *Open* (the default), a rule can ask *State is …* by id, the card shows a chip only for a value whose *Show on card* is on (addition 2), together with the labels as one alphabetical collection of chips (addition 4); the board settings get a second area for it, ordered by a grip; the unused arrow-button component is kept on purpose (addition 3) |
| [098](098-card-labels.md) | A card carries any number of **labels**: stored, user-defined words (a tone from the rules' set, never a free colour) set by hand in a list that stays open, shown as chips, asked for by a rule *Label has …* by id; what a rule's action `label` draws is now called a **mark** on the page; the board settings get a third area for it |
| [099](099-origin-names-and-rerun.md) | **One label table for an origin** (`user` is the *Browser* channel, not a person; the stored value stays) in the executions, the versions (*Published by*, with the door of every publication) and a card's history, and the **rerun** of a finished execution: a new execution with the published version (never the frozen copy), from the same start, the same kind (a dry run stays one), real runs ask first; Executions bulk bar, History tab, API, `/api/v1`, MCP. |
| [100](100-limit-of-parallel-executions.md) | A **personal limit** of executions at the same time (*Settings › Personal › General*, a switch with a number from 1 to 999, off by default): a start above it is refused with `409` `parallel_limit` at the one place every start passes, dry runs count, a nested pipeline is one execution, no queue yet |
| [101](101-plaintext-secret-warning-and-start-messages.md) | A **warning for a secret typed into a node** in the publish check (the value of a stored credential, known token shapes; never the text), **understandable start messages** (a taken port, a database not at the revision of the code, exit code 2) and **loopback as the default bind address** (the image sets `0.0.0.0` itself) |
| [102](102-secrets-only-through-credentials.md) | **Secrets only through the credential store:** a text with the shape of a known token is refused when a setting is saved (the draft never holds it), and the value of a stored credential or a token shape in a node **blocks a publication** (409 `secret_in_plaintext`, also with `acknowledge`); bearer lines and `password=` assignments stay warnings; a test walks every node manifest (inventory); the one-click replacement was not built |
| [103](103-questions-to-the-user.md) | **A question to the user is a comment; the answer starts a new run:** comments get a kind (`question`, `answer`, migration 0074), the Artifact node's *Ask the user* writes a question and the run goes on (nothing waits); an open question shows the chip *waiting for you* and a reply button; the answer window (a form manifest, three required pickers that start empty) stores the answer and starts a new run at the chosen pipeline, stage and action without moving the card, and stores nothing when that start is refused; API, `/api/v1` and MCP (`answer_question`, `list_open_questions`) do the same |
| [104](104-github-node-writes-behind-a-switch-per-group.md) | **GitHub node writes behind a switch per group:** every operation is built, nothing greyed; *Allow comments*, *issues*, *pull requests*, *reviews*, *files*, *releases*, *invitations*, each off by default and checked before anything is sent; no merge, no closing (Update pull request sends title, text, base; Edit issue never a state), no branch deleted; a file edit names the blob it replaces |
| [105](105-yes-no-question-resumes-the-pipeline.md) | **A yes/no question carries on in the same pipeline:** the Artifact node's *Ask yes or no* ends its run at the node and writes a question that keeps where it was asked and the earlier results that later nodes refer to (`task_comments.resume`, migration 0075); *Approve* or *Reject* starts a new run after the node with `true` or `false` as its output, the carried results put back (`restored`) and the card unchanged; no suspended run, `409 resume_gone` when the node is gone. |
| [106](106-uncontrolled-endings.md) | **Executions the system ended are reported:** `executions.end_cause` (`restart`, `lost`, `crash`; migration 0076, old restart endings backfilled as acknowledged); an overlay on every page lists the unacknowledged ones (open, rerun, acknowledge, acknowledge all, show in the overview), acknowledged on the server for every browser; the Executions page filters *Ended by the system* and *Not acknowledged*; API, `/api/v1` and MCP list and acknowledge them; events `executions.uncontrolled` and `executions.acknowledged` |

## Notes

- The file name of ADR-012 keeps the word "workflow"; the content uses the vocabulary of
  [ADR-015](015-vocabulary-and-storage-names.md). Links stay valid, so the file is not renamed.
- ADR-009 is deprecated: it was the bootstrap plan. ADR-004 is superseded by ADR-010.
- ADR-001 to ADR-016 are written in the long form of the template (drivers and options), later ones partly in the
  short form. Old ADRs are not rewritten.
- Quarantine of unused code is part of [ADR-014](014-building-blocks-and-extension-points.md) §3.6, not a separate ADR.
