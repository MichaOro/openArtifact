# 4. Solution Strategy

## 4.1 Technology Decisions

| Layer | Technology | Reference |
|-------|------------|-----------|
| Application Language | Python 3.12+ | [ADR-002](../adr/002-application-language.md) |
| Backend Framework | FastAPI + Pydantic v2 | [ADR-003](../adr/003-backend-framework.md) |
| Frontend | Jinja2 + CSS design tokens + vanilla JS | [ADR-010](../adr/010-frontend-without-htmx.md) (supersedes ADR-004) |
| Dialogs | Native `<dialog>`, one class hierarchy, ARIA tabs | [ADR-029](../adr/029-dialog-system.md) |
| Database | SQLite (WAL mode), for good | [ADR-005](../adr/005-database-persistence.md), [ADR-020](../adr/020-sqlite-stays-postgres-as-data-source.md) |
| Migration | Alembic | [ADR-005](../adr/005-database-persistence.md) |
| API | REST + OpenAPI + SSE for live updates | [ADR-006](../adr/006-api-design.md), [ADR-011](../adr/011-board-interactions-sse-and-pointer-dnd.md) |
| Deployment | Docker + Docker Compose | [ADR-007](../adr/007-docker-distribution.md) |
| Access and hardening | One token, server-side sessions, request hardening | [ADR-016](../adr/016-access-protection-integration-api-and-mcp.md), [ADR-017](../adr/017-request-hardening-and-signed-sessions.md) |
| Execution | In-process `asyncio` run engine | [ADR-013](../adr/013-execution-engine-and-runs.md), [ADR-018](../adr/018-typed-runs-one-error-one-persistence-rule.md) |
| Execution nodes | Executor registry: one executor per node kind (Code, HTTP, timer, Agent, ...); settings as JSON `config`, kinds declared as YAML manifests (ADR-054) | [ADR-021](../adr/021-execution-nodes-as-executors.md), [ADR-022](../adr/022-node-settings-as-json-config.md) |
| Safety of execution nodes | A container per job through the runner service (Execute Command, its tool, the Code node), SSRF guard | [ADR-023](../adr/023-safety-model-of-execution-nodes.md), [ADR-113](../adr/113-execution-runtime-with-a-container-per-job.md) |
| Credentials | `secrets` table, AES-256-GCM, references `${secret:NAME}`, masking by value | [ADR-024](../adr/024-credential-store.md) |
| History | `executions` and `run_node_results`, retention per artifact, origin `started_by`, replayed flow, global list with keyset paging | [ADR-025](../adr/025-execution-history-and-retention.md), [ADR-026](../adr/026-origin-of-a-run-started-by.md), [ADR-027](../adr/027-execution-flow-by-replay-over-the-frozen-snapshot.md), [ADR-028](../adr/028-global-executions-page-and-keyset-paging.md) |
| Accessibility | Known scope and limits | [ADR-030](../adr/030-accessibility-scope.md) |
| Licence | Apache-2.0 | [ADR-031](../adr/031-licence-apache-2-0.md) |
| Unused workspace model removed | `Project`/`WorkItem` and `repositories/` gone (migration 0026) | [ADR-032](../adr/032-removal-of-the-unused-workspace-model.md) |

## 4.2 Feature Location

```
┌───────────────────────────────────────────────────────────────────────┐
│                           OpenArtifact                                │
│                                                                       │
│  ┌─────────────┐  ┌─────────────────────────┐  ┌───────────────────┐  │
│  │ HTTP Layer  │  │      Run engine         │  │  Stores           │  │
│  │ FastAPI     │  │ walk · executors        │  │ tasks, graphs     │  │
│  │ REST · /mcp │  │ (one per node kind)     │  │ executions, steps │  │
│  │ SSE · pages │  │ history · flow replay   │  │ secrets (AES-GCM) │  │
│  └──────┬──────┘  └────────────┬────────────┘  └─────────┬─────────┘  │
│         │                      │                         │            │
│  ┌──────▼──────────────────────▼─────────────────────────▼─────────┐  │
│  │                      Application Core                           │  │
│  │   Config · Logging · Lifecycle · Event bus · Alembic migrations │  │
│  └─────────────────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────────────────────┘
```

- **HTTP Layer** — FastAPI routes: server-rendered Jinja2 pages, static assets, the browser API, the integration API, the MCP server and the SSE stream
- **Run engine** — asyncio tasks that walk a pipeline; one executor per node kind (Code, HTTP, timer, Agent and others); recording of executions and steps; retention; replay of the walked path for the flow view
- **Stores** — artifacts and graphs, the execution history, and the credential store (SQLAlchemy over SQLite, WAL)
- **Application Core** — configuration, logging, lifecycle, event bus, migrations
- **Docker Layer** — Multi-stage build, entrypoint script (runs the migrations, `python -m openartifact.migrate`), compose config

## 4.3 Built and planned

This is the one place that says what exists. The bootstrap work packages (WP-00 to WP-05, git tag
`bootstrap-complete`) are history and are not repeated here. "Not built" means there is no code for it.

| Area | State | Reference |
|------|-------|-----------|
| Repository, documentation, tooling, runtime, migrations, Docker deployment | Built | [ch. 7](07-deployment-view.md) |
| Artifact model (cards, numbers, parents, pipeline target, `created_by`) | Built | [5.1](05-building-block-view/05.01-domain-model.md) |
| Pipelines and action definitions as graphs, canvas editor, node kinds as a registry | Built | ADR-012, ADR-014, ADR-015 |
| Run engine: start, stop, jump, sub-pipelines, timer node, recovery on restart | Built | ADR-013, ADR-018 |
| Execute Command node (`sh`, `python`), a container per job with network and workspace grants | Built; sandbox by default (`unsandboxed` for development), needs an API token (or an explicit development switch) | ADR-021, ADR-023, ADR-113 |
| Code node (Python without commands: no network, no secrets, no workspace; files other nodes can read) | Built; on by default, needs the runner; the files live for the execution that made them (the permanent text files of a card are the Workbench node, ADR-123); JavaScript not built | ADR-118, ADR-119 |
| HTTP node with SSRF guard | Built | ADR-021, ADR-023 |
| Run context: variables and node results of a run, `${node...}` / `${var...}` / `${card...}` references | Built | ADR-033 |
| If and Switch nodes (a rule per Switch case), Edit Fields node, editor suggestions for references | Built | ADR-034, ADR-039 |
| Artifact fields (global custom fields, set in the dialog's rail) | Built | ADR-044 (replaced ADR-035) |
| User-defined lanes with a card look per lane; one UI language (primary, destructive, neutral) | Built | ADR-011, ADR-036 |
| Credential store | Built: named secrets through the API (the provider dialog can store an API key); managed credentials (access tokens, credentials for other systems) on the page *Settings › Credentials* (`/settings/credentials`, ADR-051) | ADR-024, ADR-037 |
| Execution history per artifact with retention policy | Built | ADR-025 |
| Flow view of an execution (read-only, frozen snapshot) | Built | ADR-027 |
| Global executions page and API | Built | ADR-028 |
| Integration API (`/api/v1`) and MCP server (the tools depend on the configuration, see the [API reference](../../guides/api-reference.md)) | Built | ADR-016 |
| Access protection and request hardening | Built | ADR-016, ADR-017 |
| Settings area: LLM providers, run limits (steps and time per execution), personal settings, managed credentials and tokens | Built (ADR-037, ADR-039, ADR-051); the operator's cap of parallel runs is the environment variable `OPENARTIFACT_MAX_CONCURRENT_RUNS`, the user's own limit is a personal setting (ADR-100) | ADR-039, ADR-051, ADR-100 |
| Human-in-the-loop and waiting | Built: a question to the user is a comment, the answer starts a new run (a yes/no question carries on in the same pipeline); an execution waits in a queue (`queued`) or for the weighted quota (`waiting`). A start by the system is the run an agent's OpenArtifact MCP tool starts (`started_by` `system`); starts by a timer or a webhook are not built | ADR-103, ADR-105, ADR-128, ADR-129 |
| Agents: definitions with draft, versions and rollback, LLM providers (OpenRouter, OpenAI-compatible) with models and connection test, the Agent node with overrides, one request per run with retries, prompts and attempts in the history | Built; no streaming; the final answer can be a checked document (ADR-085); a loop is bounded by iterations, time and tokens (ADR-040) | ADR-037, ADR-085 |
| Tools for agents: the groups *Agent tools* (HTTP Request, which only reads pages the agent names, Execute Command Tool, Postgres Tool, SQLite Tool, Keenable Search, Hand Over Tool) and *Agent MCP* (MCP Client, GitHub MCP, OpenArtifact MCP, Tavily Search) as nodes attached below the Agent node, a loop bounded by max iterations, tool calls in the history | Built; no memory, multi-agent runs, approval before a tool call, local MCP servers; the HTTP Request tool has no host list and follows no redirect | ADR-040, ADR-117 |
| GitHub node (read and comment) and Postgres as a node and as a tool for agents: bound parameters, read-only enforced by the server, bounded results, the connection URL a secret | Built; one page of a list, one statement per call, a connection per call, no query the model writes itself | ADR-041 |
| Versions of pipelines, actions, guards and agents: a draft and published versions, an execution freezes the published one | Built | ADR-070, ADR-081 |
| Retention rules for executions, limits of the stored data and the shrink of the database | Built | ADR-052, ADR-084 |
| Guards: event or interval watches with consequences, a library of definitions and attachments | Built | ADR-060 |
| Dry run with mock data, and observe mode | Built | ADR-086 to ADR-089 |
| Comments, card state and labels, card rules, sort rules, pinned cards, the activity log of an artifact | Built | ADR-055, ADR-058, ADR-071, ADR-097, ADR-098, ADR-107, ADR-108 |
| Loops and lists: For Each, Repeat, Split List, Join List | Built | ADR-120 to ADR-122 |
| External coding agents (Claude Code, OpenCode) as a job of the runner | Built | ADR-116 |
| Execution queue and weighted quota | Built | ADR-128, ADR-129 |
| The assistant (one definition per instance, stored sessions, tools), the handbook with its read tools and the change log of definitions | Built | ADR-124 to ADR-127, ADR-141 |
| Single sign-on through OpenID Connect next to the token | Built | ADR-043 |
| Git, notifications, a general connector layer | Not built (PostgreSQL is reached by the Postgres node and tool, ADR-041) | ADR-020 |
| Reordering of lanes | Built | ADR-092 |
| A colour chosen per lane (a lane takes its colour from its place on the board), priorities, due dates, assignees | Not built | |
| Core and distributions: other distributions register through the entry-point group `openartifact.distributions` into slots (contract version, load order, refusal, layout file, regions of the shell) | Built; only a documented part of distribution 0 is public (`openartifact.extension`) | ADR-131 to ADR-135, [5.8](05-building-block-view/05.08-core-and-distributions.md) |
| Keyboard creation of graph connections, screen-reader use of the editor | Not built; known limitation | ADR-030, chapter 11 |
| Rate limiting | Not built (the proxy's job); per-session revocation (`/api/sessions`) and key rotation (`openartifact rekey`) are built | chapter 11 |

## 4.4 Frontend Status

| Area | State |
|------|-------|
| App shell (sidebar, header, theme toggle) | Jinja2 + CSS tokens + vanilla JS; narrow screens collapse the sidebar to an overlay |
| Sign-in (`/login`), sign out | With an API token set the whole UI asks for it; signed, expiring session cookie (ADR-016, ADR-017) |
| Themes | Light "Sand Dune" and dark "Midnight Purple"; persisted in `localStorage`, follows the system on first visit |
| Kanban board | User-defined lanes (three at the start; add, rename, delete when empty; at most 12), counters, cards loaded from `GET /api/tasks`, rendered client-side; responsive (horizontal snap board on phones) |
| Cards | Create, view, edit, delete; fractional `position` for the order in a lane; parent/child tree; numbers `#n` never reused; `#n` in the text is a link, unknown numbers are struck through; `/?artifact=N` opens a card |
| Drag and drop | Mouse, touch and keyboard (Alt+arrows); Pointer Events, optimistic with rollback (ADR-011) |
| Live updates | SSE (`GET /api/events`), all tabs stay in sync, resync on reconnect; no WebSocket |
| Artifact dialog | Tabs Details, Comments and History; one card navigation rail for the create dialog and a saved artifact (every entry in both, collected into the one create request while a card is created; archive and delete only for a saved one, ADR-114); sizing rule in [5.7](05-building-block-view/05.07-frontend-dialogs-tabs-and-flow-viewer.md) (ADR-029) |
| Agents and providers | Agent list and page (draft, publish, versions with rollback, preview, uses); *Settings › LLM providers* (test, models, defaults); Agent node inspector with inherited and overridden settings; the request of an agent step in the history (ADR-037) |
| Pipeline and action editor | List and canvas: trigger, stages with one start and end, actions, connections by dragging (curved, straight or elbow; three attachment points per stage side); hovering or selecting a connection shows a small bar on it with a bin (delete) and a pencil (the three line styles as pictograms with a tooltip), next to the inspector's buttons; a double click on an action (or a pipeline node) opens what it links to, like Edit; changes saved at once; inspector with settings per node kind including Code and HTTP (ADR-012, ADR-014, ADR-022) |
| Processing | Start and stop at a chosen pipeline, stage and action; the card is locked while it runs; state pushed by SSE (ADR-013) |
| History tab, flow page, executions page | List, detail with steps, delete and clear (what is kept is decided by the retention rules on the executions page, ADR-052); read-only flow on the editor canvas with drill-in; global list with filters and summary |
| Not implemented | Priorities, due dates, assignees; keyboard creation of graph connections |
| Never used | HTMX, Tailwind CSS, Alpine.js (ADR-010) |
