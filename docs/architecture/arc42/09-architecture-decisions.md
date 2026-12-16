# 9. Architecture Decisions

## Overview of Decisions

Architecture decisions are documented as Architecture Decision Records (ADRs) in the [`docs/architecture/adr/`](../adr/)
directory. The index of every ADR, with its status and its relations to the others, is
[`docs/architecture/adr/README.md`](../adr/README.md); the ADR files are the source. An accepted ADR keeps its text:
when reality changes, a dated `Update` section is added at the end and the relation lines are filled on both ADRs
([template](../adr/TEMPLATE.md)).

The table below lists only the early decisions (ADR-001 to ADR-036) as they stood when it was last kept; the
[index](../adr/README.md) is current, for these too.

| # | ADR | Status | Relations |
|---|-----|--------|-----------|
| 1 | [Project Initialization](../adr/001-project-initialization.md) | Accepted | — |
| 2 | [Application Language](../adr/002-application-language.md) | Accepted | — |
| 3 | [Backend Framework](../adr/003-backend-framework.md) | Accepted | — |
| 4 | [Frontend Approach](../adr/004-frontend-approach.md) | Superseded | Superseded by [ADR-010](../adr/010-frontend-without-htmx.md) |
| 5 | [Database and Persistence](../adr/005-database-persistence.md) | Accepted | Amended by [ADR-020](../adr/020-sqlite-stays-postgres-as-data-source.md) |
| 6 | [API Design](../adr/006-api-design.md) | Accepted | Amended by [ADR-010](../adr/010-frontend-without-htmx.md) (HTMX), [ADR-016](../adr/016-access-protection-integration-api-and-mcp.md) (authentication) |
| 7 | [Docker Distribution and Deployment Model](../adr/007-docker-distribution.md) | Accepted | Amended by [ADR-020](../adr/020-sqlite-stays-postgres-as-data-source.md) |
| 8 | [Security and Operations Foundation](../adr/008-security-operations.md) | Accepted | Amended by [ADR-016](../adr/016-access-protection-integration-api-and-mcp.md), [ADR-017](../adr/017-request-hardening-and-signed-sessions.md), [ADR-023](../adr/023-safety-model-of-execution-nodes.md) (execution nodes), [ADR-024](../adr/024-credential-store.md) (credential store) |
| 9 | [Technology Summary and Implementation Roadmap](../adr/009-technology-summary.md) | Deprecated | Amended by [ADR-011](../adr/011-board-interactions-sse-and-pointer-dnd.md) (real-time updates), [ADR-020](../adr/020-sqlite-stays-postgres-as-data-source.md) |
| 10 | [Frontend without HTMX — Server-rendered Shell with Vanilla JavaScript](../adr/010-frontend-without-htmx.md) | Accepted | Supersedes [ADR-004](../adr/004-frontend-approach.md); Amends [ADR-006](../adr/006-api-design.md) (HTMX); Amended by [ADR-029](../adr/029-dialog-system.md) (dialogs) |
| 11 | [Board interactions — SSE-driven UI and Pointer-Events drag & drop](../adr/011-board-interactions-sse-and-pointer-dnd.md) | Accepted | Amends [ADR-009](../adr/009-technology-summary.md) (real-time updates) |
| 12 | [Pipeline and action definitions as a graph, edited on a canvas](../adr/012-workflow-definition-editor.md) | Accepted | Amended by [ADR-014](../adr/014-building-blocks-and-extension-points.md) (routing select), [ADR-015](../adr/015-vocabulary-and-storage-names.md) (vocabulary), [ADR-030](../adr/030-accessibility-scope.md) (accessibility) |
| 13 | [Execution engine and pipeline runs](../adr/013-execution-engine-and-runs.md) | Accepted | Amended by [ADR-015](../adr/015-vocabulary-and-storage-names.md) (vocabulary), [ADR-018](../adr/018-typed-runs-one-error-one-persistence-rule.md) (run model, atomic start), [ADR-021](../adr/021-execution-nodes-as-executors.md) (executors), [ADR-025](../adr/025-execution-history-and-retention.md) (history), [ADR-026](../adr/026-origin-of-a-run-started-by.md) (origin) |
| 14 | [Building blocks and extension points](../adr/014-building-blocks-and-extension-points.md) | Accepted | Amends [ADR-012](../adr/012-workflow-definition-editor.md) (routing select); Amended by [ADR-019](../adr/019-module-boundaries-and-single-sources.md) (module boundaries, registry-derived settings), [ADR-021](../adr/021-execution-nodes-as-executors.md) (executors), [ADR-022](../adr/022-node-settings-as-json-config.md) (settings as JSON), [ADR-030](../adr/030-accessibility-scope.md) (accessibility) |
| 15 | [Vocabulary and storage names](../adr/015-vocabulary-and-storage-names.md) | Accepted | Amends [ADR-012](../adr/012-workflow-definition-editor.md), [ADR-013](../adr/013-execution-engine-and-runs.md); Amended by [ADR-016](../adr/016-access-protection-integration-api-and-mcp.md) (resolves §6) |
| 16 | [Access protection, integration API and MCP](../adr/016-access-protection-integration-api-and-mcp.md) | Accepted | Amends [ADR-006](../adr/006-api-design.md), [ADR-008](../adr/008-security-operations.md), [ADR-015](../adr/015-vocabulary-and-storage-names.md) §6; Amended by [ADR-017](../adr/017-request-hardening-and-signed-sessions.md) (sessions, hardening), [ADR-026](../adr/026-origin-of-a-run-started-by.md) (origin of a run) |
| 17 | [Request hardening and signed, expiring sessions](../adr/017-request-hardening-and-signed-sessions.md) | Accepted | Amends [ADR-016](../adr/016-access-protection-integration-api-and-mcp.md), [ADR-008](../adr/008-security-operations.md); Amended by [ADR-023](../adr/023-safety-model-of-execution-nodes.md) (code nodes), [ADR-024](../adr/024-credential-store.md) (secret key) |
| 18 | [Typed runs, one refusal error, one persistence rule](../adr/018-typed-runs-one-error-one-persistence-rule.md) | Accepted | Amends [ADR-013](../adr/013-execution-engine-and-runs.md); Amended by [ADR-032](../adr/032-removal-of-the-unused-workspace-model.md) (unused errors removed) |
| 19 | [Module boundaries and single sources](../adr/019-module-boundaries-and-single-sources.md) | Accepted | Amends [ADR-014](../adr/014-building-blocks-and-extension-points.md); Amended by [ADR-022](../adr/022-node-settings-as-json-config.md) (settings), [ADR-032](../adr/032-removal-of-the-unused-workspace-model.md) (unused code removed) |
| 20 | [SQLite stays; PostgreSQL only as a data source](../adr/020-sqlite-stays-postgres-as-data-source.md) | Accepted | Amends [ADR-005](../adr/005-database-persistence.md), [ADR-007](../adr/007-docker-distribution.md), [ADR-009](../adr/009-technology-summary.md) |
| 21 | [Execution nodes as executors](../adr/021-execution-nodes-as-executors.md) | Accepted | Amends [ADR-013](../adr/013-execution-engine-and-runs.md), [ADR-014](../adr/014-building-blocks-and-extension-points.md) |
| 22 | [Node settings as JSON config](../adr/022-node-settings-as-json-config.md) | Accepted | Amends [ADR-014](../adr/014-building-blocks-and-extension-points.md) (update of 2026-11-22), [ADR-019](../adr/019-module-boundaries-and-single-sources.md) §3.1 |
| 23 | [Safety model of execution nodes](../adr/023-safety-model-of-execution-nodes.md) | Accepted | Amends [ADR-008](../adr/008-security-operations.md), [ADR-017](../adr/017-request-hardening-and-signed-sessions.md) |
| 24 | [Credential store](../adr/024-credential-store.md) | Accepted | Amends [ADR-008](../adr/008-security-operations.md) §5, [ADR-017](../adr/017-request-hardening-and-signed-sessions.md) §5.2 |
| 25 | [Execution history and retention](../adr/025-execution-history-and-retention.md) | Accepted | Amends [ADR-013](../adr/013-execution-engine-and-runs.md) §3, §4; Amended by [ADR-027](../adr/027-execution-flow-by-replay-over-the-frozen-snapshot.md), [ADR-028](../adr/028-global-executions-page-and-keyset-paging.md) |
| 26 | [Origin of a run (`started_by`)](../adr/026-origin-of-a-run-started-by.md) | Accepted | Amends [ADR-013](../adr/013-execution-engine-and-runs.md), [ADR-016](../adr/016-access-protection-integration-api-and-mcp.md) |
| 27 | [Execution flow by replay over the frozen snapshot](../adr/027-execution-flow-by-replay-over-the-frozen-snapshot.md) | Accepted | Amends [ADR-025](../adr/025-execution-history-and-retention.md) |
| 28 | [Global executions page and keyset paging](../adr/028-global-executions-page-and-keyset-paging.md) | Accepted | Amends [ADR-025](../adr/025-execution-history-and-retention.md) |
| 29 | [Dialog system](../adr/029-dialog-system.md) | Accepted | Amends [ADR-010](../adr/010-frontend-without-htmx.md) §6 |
| 30 | [Accessibility scope](../adr/030-accessibility-scope.md) | Accepted | Amends [ADR-012](../adr/012-workflow-definition-editor.md) (update of 2026-11-22), [ADR-014](../adr/014-building-blocks-and-extension-points.md) §4 |
| 31 | [Licence Apache-2.0](../adr/031-licence-apache-2-0.md) | Accepted | — |
| 32 | [Removal of the unused workspace model (Project/WorkItem) and repositories](../adr/032-removal-of-the-unused-workspace-model.md) | Accepted | Amends [ADR-018](../adr/018-typed-runs-one-error-one-persistence-rule.md) §3.1, [ADR-019](../adr/019-module-boundaries-and-single-sources.md) §4 |
| 33 | [Run context](../adr/033-run-context.md) | Accepted | Amends [ADR-021](../adr/021-execution-nodes-as-executors.md), [ADR-025](../adr/025-execution-history-and-retention.md) |
| 34 | [Branching nodes and reference suggestions](../adr/034-branching-nodes-and-reference-suggestions.md) | Accepted | Amends [ADR-021](../adr/021-execution-nodes-as-executors.md), [ADR-022](../adr/022-node-settings-as-json-config.md) |
| 35 | [Artifact types and card parameters](../adr/035-artifact-types-and-card-parameters.md) | Superseded by ADR-044 | Amends [ADR-022](../adr/022-node-settings-as-json-config.md), [ADR-033](../adr/033-run-context.md) |
| 36 | [UI conventions and lane settings](../adr/036-ui-conventions-and-lane-settings.md) | Accepted | Amends [ADR-011](../adr/011-board-interactions-sse-and-pointer-dnd.md), [ADR-029](../adr/029-dialog-system.md) |

## Reading Guide

| Topic | Start with | Then |
|-------|-----------|------|
| Why this stack | ADR-003 (FastAPI), ADR-005 (SQLite), ADR-010 (vanilla JS), ADR-020 (SQLite stays) | ADR-009 is deprecated; ADR-007 (Docker) |
| Pipelines, actions and the engine | ADR-012, ADR-013, ADR-014 | ADR-018 (typed runs, atomic start), ADR-021, ADR-022 |
| Execution history | ADR-025 | ADR-026 (origin), ADR-027 (flow replay), ADR-028 (global list) |
| Rules and guards | ADR-052 (retention rules, rule builder) | ADR-060 (one rule system, guards; addendum: the guard library, definitions and attachments), ADR-081 (versions of guards), ADR-177 (the inputs of a guard's action are mapped where the guard is attached) |
| Security | ADR-008, ADR-016, ADR-017 | ADR-023 (execution nodes), ADR-024 (credential store) |
| Code node (Python without commands) | ADR-118 (kind `script`, the stricter job kind, the result contract, the module list as depth) | ADR-113, ADR-075 |
| Branch model: `develop` integrates, `main` is released | ADR-187 (one fixed integration branch, the default branch; ruleset and CI triggers follow) | ADR-104 (the GitHub node never moves the default branch) |
| Names of declared values are checked in one module | ADR-186 (`validation/names.py`: profiles `data_name` and `python_variable`, case kept, the editor reads the same profiles from a data block of the page; secrets, paths, tags, card fields and `${var.NAME}` stay outside) |
| Declared values and files of a Code node | ADR-185 (three optional settings: input values reach the script as `context["values"]`, outside the run context; a required output value or file that is missing fails the node with its name; the Mapping tab draws them; nothing is read from the code) | ADR-118, ADR-119, ADR-080 |
| Files of an execution | ADR-119 (the carrier `run_files`, `${node:ID.file:PATH}`, input files under `in/`, no automatic collection, no excerpt, no encryption; withdraws ADR-118 section 2.7a) | ADR-118, ADR-114 |
| For Each: a branch with a back edge | ADR-121 (one node, the frame `loop` and the state in the context, `Arrival`, collecting, failure and limits, `item_index`, the count per edge) | ADR-027, ADR-060, ADR-061, ADR-072, ADR-082, ADR-114, ADR-120 |
| Repeat: rounds, the progress rule and the limit | ADR-122 (one node, the same walk and `Arrival` as For Each, `max_rounds` and `loop_max_rounds`, the marginal gain in the node, `limit` as an exit that fails when unconnected, `round` per step) | ADR-039, ADR-060, ADR-072, ADR-073, ADR-081, ADR-114, ADR-121 |
| The handbook and its read tools | ADR-124 (Markdown pages in the table `handbook_pages` with an FTS5 index, filled from the repository by the user's update, front matter `since`, `search_docs` and `read_doc`, text framed as data, pages newer than the running version marked) | ADR-079, ADR-123 |
| The Workbench of a card | ADR-123 (the node `workbench`, the table `workbench_files` of the card and the execution that wrote the file, `name-1.ext` instead of overwriting, text only, limits frozen with the execution, days after archiving, the read-only explorer), ADR-179 (a file of a run the user persists: detached from its execution, kept when it is deleted, the user's like an upload), ADR-123 addendum of card #578 (a link to one file by its id that opens the Workbench on it, a notice when it is gone) | ADR-119, ADR-084, ADR-120 |
| The definition of the assistant | ADR-125 (one setting `assistant.config`, a fixed system prompt in code, a definition frozen per session, `/api/settings/assistant` on the browser API only) | ADR-039, ADR-111 |
| The change log of definitions | ADR-126 (the table `definition_changes`, names and never values, 500 per object, entries of a deleted object stay, the author kind `assistant`, the read route and the event `definition.changed`) | ADR-058, ADR-084 |
| The storage of assistant sessions | ADR-127 (the tables `assistant_sessions` and `assistant_messages`, a definition without secrets, 50 sessions kept, texts cut with a marker, the service in the caller's transaction) | ADR-125, ADR-084 |
| One turn loop and one sink for the assistant and the agent node | ADR-141 (the layers core, settings, adapters and specialisation; `TurnSink` as the seam; the assistant writes its rounds while it runs; one list of the settings the loop reads; one preparation of a run) | ADR-040, ADR-125, ADR-127, ADR-130 |
| Lists as the output of a node | ADR-120 (a list is an array in `data`, the path segment `length`, Split List and Join List, the limit `list_max_items`, the error kind `limit_reached`) | ADR-072, ADR-082, ADR-112, ADR-114 |
| Tools of an agent | ADR-040 (tool nodes, the loop) | ADR-117 (web access: the HTTP Request tool reads pages the agent names, Tavily Search, the groups Agent tools and Agent MCP), ADR-079, ADR-080, ADR-110 |
| Edit Fields in three modes | ADR-140 (Mapping, JSON and Markdown; every field keeps its variable, a value too long for the variables of the run is a file of the node behind the marker in the variable and is read back whole by every reader, never a failure for size; `${var.NAME.path}`) | ADR-039, ADR-033, ADR-119, ADR-142 |
| One standard length for content strings | ADR-142 (100,000 characters for a text, a list entry, an input, an output, a prompt and a setting of the types lines and code; what does not fit the document the run keeps is the file `answer_NAME.md` / `output_NAME.md` of the node; the inventory of every limit); ADR-178 (the standard length is the least of the content length a user sets, up to 250,000; with the size of a value kept whole and the default size of a Build Context package, read from one place and frozen with an execution) | ADR-033, ADR-085, ADR-140 |
| The syntax of code is checked in the sandbox | ADR-144 (a register of checkers, one per language; the manifest of a code setting names it; a fixed job of the runner that only compiles or reads; the button *Check syntax*, the underline and the check before publishing) | ADR-054, ADR-082, ADR-113, ADR-118 |
| The action *Notify* of the rules | ADR-145 (one success notification per execution of a rule, named, never what it did; where a rule is executed in each family; the retention rules take several actions; a guard that notified stands for the ending of its run) | ADR-143, ADR-071, ADR-052, ADR-060 |
| A long text is handed over as text | ADR-146 (`${node:ID.data.FIELD}` of a text that went to a file is the whole text, read back by the system, in every place a reference is valid; `.file:` stays for files; an action whose inputs cannot be bound records a failed step at its Trigger; a reference cut off before its `}` is an error before publishing) | ADR-142, ADR-119, ADR-083 |
| An action that did not run opens as a preview | ADR-148 (a stand-in visit of the frozen definition made by the page, not one of the visits of the run, the API unchanged; the place is `?visit=N&via=<node>`; a node that did not run is grey) | ADR-027 |
| Watching a card keeps what was missed on it | ADR-149 (a person watches a card for chosen types; every actor but the user's own action in the browser tells; a page connected: a box to the card's history; no page: kept in `missed_notifications`, without any text of a card, until seen, 200 per person; two tables bound to the acting person; amends ADR-143) | ADR-143, ADR-131 |
| Tags, filter and order of the management pages | ADR-176 (one pool of tags per page, links with foreign keys that cascade, `graphs.tags` a copy; an element takes only tags of its page; the lists filter by every tag given, by status and text and order on the server, finding what each page searched before; the order remembered per page, the address wins; amends ADR-069) | ADR-069, ADR-098 |
| Core, distributions and slots | ADR-131 (closed: the core, distribution 0, slots, discovery, the addenda per slot family) | ADR-132 (the layout file only for arrangeable slots), ADR-133 (one refusal rule, migrations stop the start), ADR-134 (files and text keys have one owner), ADR-135 (the public surface `openartifact.extension`, versions); the generated [slot reference](../../reference/slots.md) |
| Frontend | ADR-010, ADR-011 (board), ADR-029 (dialogs) | ADR-030 (accessibility scope) |
| Structure and conventions | ADR-015 (vocabulary), ADR-019 (module boundaries) | ADR-032 (unused model removed) |
| Legal | ADR-031 (Apache-2.0) | `LICENSE` |

Each ADR gives the context, the decision and the consequences; ADR-021 to ADR-032 are written in the short form and each
names where it is implemented (a migration, a module).
