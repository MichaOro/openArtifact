# 12. Glossary

## Terms

| Term | Definition |
|------|------------|
| Artifact | Structured unit of work within OpenArtifact; a card on the board. **UI wording:** the interface always says "artifact" (never task, issue or work package). In code, API and database the same thing is still named `task` (`/api/tasks`, table `tasks`); that is an implementation name, not product language. Every artifact has a permanent number (`#12`) that is never reused and can be referenced as `#12` in other artifacts' bodies. |
| Lane | A column of the board, a row of the table `lanes` (an id, a uuid that artifacts carry in `status`, a title, a position, a style). The owner can add, rename and delete lanes (only empty ones) and choose in the lane's Settings whether its cards look finished (struck-through, dimmed titles). The lane at position N has colour N of the lane palette (cycling after 8). A lane can be collapsed to a strip of card-number icons (`lanes.collapsed`) and its header shows the elements the owner chose (count, sort mark, add, collapse arrow; the board's default and a lane's own choice), [ADR-115](../adr/115-flexible-lane-header-and-collapsible-lanes.md). |
| Orchestration | Carrying artifacts through pipelines: the run engine starts, executes, stops and records the runs. |
| Agent | (1) A reusable definition that an Agent node runs: prompts with `${input.NAME}`, declared inputs, provider, model and limits, with a draft and published versions (ADR-037). (2) An LLM-driven client of the integration API or the MCP server. |
| Agent node | The node kind of an action definition that asks a model for an agent; it maps the agent's inputs to the run, may override single settings and offers the model the tools attached to its *Tools* port (ADR-040). |
| Provider (LLM) | Where agents send requests: OpenRouter or an OpenAI-compatible endpoint, with its models; it refers to its API key by the name of a secret. |
| Pipeline | What an artifact runs through: a trigger, stages and a complete, connected by edges (ADR-012, ADR-013). Pages `/pipelines`. Formerly called "workflow" (ADR-015). |
| GitHub node | An execution node that reads GitHub (repository, issues, pull requests, files, releases, reviews, comments) and writes them behind a switch per group, never merging, without a model (ADR-041, ADR-104). |
| Postgres node / Postgres Tool | An execution node, or a tool of an agent, that runs one SQL statement with bound parameters on a database whose connection URL is a secret; read-only unless *Allow changes* is on (ADR-041). |
| Tool (of an agent) | A node attached below an Agent node (in the group *Agent tools*: *HTTP Request*, *Execute Command Tool*, *Postgres Tool*, ...; in the group *Agent MCP*: *MCP Client*, *GitHub MCP*, *OpenArtifact MCP*, *Tavily Search*) that the model may call; its edge is an attachment the engine never walks (ADR-040). |
| Trigger | The start node of a pipeline or action definition (placeholder for manual, webhook or event starts). |
| Stage | A container inside a pipeline that holds actions and connects to other stages. |
| Action | A step inside a stage that stands for one business execution; has an input, *On Pass* and *On Error*. It is linked to an action definition. |
| Action definition | What an action does: a graph of execution nodes between a trigger and an output with *On Pass* and optional *On Fail*. Pages `/actions`. |
| Execution node | A node inside an action definition that holds business logic: *timer* (waits), *Execute Command* and *Code* (scripts), *HTTP* (a request), plus the *trigger* and *output* that frame the definition; the kinds are classes (ADR-014, ADR-021). |
| Code node | An execution node (kind `script`) that runs Python as a job of the runner with no commands, no network, no secrets and no host workspace; the script returns `output`, `data` and `files` as `result`, which the application checks (ADR-118). The name *Code* was Execute Command's until ADR-075. |
| Files of an execution | The text files a Code node returned in `result["files"]`, kept in the table `run_files` for the one execution that made them and removed when it ends (ADR-119). A later node reads one as `${node:ID.file:PATH}`; a Code node opens one under `in/` when it is listed in its *Input files*. Not the permanent work folder of card #232. |
| Input files | The setting of a Code node that lists files of other nodes; the script finds them read only under `in/` of its working directory (ADR-119). |
| Execute Command node | An execution node that runs `sh` or Python as a job in a container of its own, started by the runner service (ADR-113, [8.5](08-cross-cutting-concepts/08.05-execution-nodes-safety.md)). |
| HTTP node | An execution node that calls an address and passes when the status is accepted; checked against server-side request forgery. |
| Executor | The registered async function that runs one kind of execution node and returns a `NodeResult` (`pass` or `fail`, output, reason, data); the engine stores the result as a step and leaves the node by the matching port (ADR-021). |
| Node setting / `config` | A setting of a node in the inspector (types integer, switch, text, lines, code, select); old ones are columns of `graph_nodes`, newer ones live in its JSON `config` (ADR-022). |
| Pipeline node | A node in a pipeline that calls another pipeline and continues when it is complete (ADR-013 §2.2). |
| Graph | The storage term for a pipeline or an action definition: nodes and edges (tables `graphs`, `graph_nodes`, `graph_edges`, ADR-015). Not shown in the UI. |
| Run | The *current state* of an artifact's processing: one row per artifact, reused by every start (status, current stage and action, snapshot) (ADR-013). The history of the starts is the executions. |
| Execution | One start of an artifact in a pipeline, restarts included: a number per artifact, its origin, status, note, steps and a frozen copy of the pipeline. The run is the state, the execution is a history entry (ADR-025). |
| History | The executions of an artifact (the History tab of its dialog) and the global list of all of them (`/executions`). |
| Retention | What bounds the execution history: the global retention rules (ADR-052) and the operator's guard (`OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP`, 50 per artifact); there is no per-artifact policy (ADR-057); the newest and running executions are never removed ([8.7](08-cross-cutting-concepts/08.07-history-and-retention.md)). |
| Step | One executed node of an action definition within an execution (a `run_node_results` row): outcome, port, exit code, masked output, reason, data. |
| Snapshot (frozen) | The copy of the pipeline and the action definitions it uses, taken when an execution starts; later edits do not change it. |
| Flow | The view of an execution as graphs with the path it took, computed by replaying the snapshot with the engine's rules (ADR-027, [6.9](06-runtime-view/06.09-history-retention-and-flow.md)). |
| Visit | One pass of an execution through a graph (a pipeline or an action definition); a node of the outer graph enters it. |
| Keyset cursor | The continuation mark `(started_at, id)` of the global executions list; pages stay stable when rows are inserted or deleted (ADR-028). |
| Deep link | `/?artifact=N` opens artifact N on the board. |
| Run stage | The state of one stage within a run: `pending`, `running`, `passed`, `failed` or `skipped`. |
| `created_by` | Where an artifact came from: `user` (browser), `api`, `mcp` or `action`. |
| Origin (`started_by`) | How a run or execution was started: `user` (browser), `api` (`/api/v1`) or `mcp` (MCP server); `system` is reserved for starts by the application itself and is not used yet (ADR-026). |
| API token | The one secret (`OPENARTIFACT_API_TOKEN`) that protects the whole application; sent as a bearer header or entered once on the sign-in page (ADR-016). |
| Sign-in, session | The browser's way in: the token is entered once and exchanged for a signed, expiring cookie (30 days); never the token itself (ADR-017). |
| Integration API | `/api/v1`: the stable REST interface for scripts and other systems, addressed by artifact number or id (ADR-016). |
| Max iterations | A safety net: how many requests an Agent node may make with tools offered (agent setting, 1 to 500, default 100, overridable per node); reaching it (like the time limit, the token budget or a run without progress) makes the agent answer once more without tools from what it has found, the step passes with a note (ADR-040 addendum, card #104). |
| MCP server | `/mcp`: the same operations as tools for LLM agents (Model Context Protocol, Streamable HTTP, bearer token). |
| Request hardening | The middlewares for Host check, body limit, cross-site guard and security headers (ADR-017). |
| Credential (secret) | A named value stored encrypted in the credential store (AES-256-GCM); nodes use it by name. Managed through the API only; values are never returned (ADR-024, [8.6](08-cross-cutting-concepts/08.06-credential-store.md)). |
| Secret reference | How a node names a credential: `${secret:NAME}` in an HTTP node's path, query, headers or body, or a list of names in an Execute Command node's `secrets` setting. |
| Masking | Replacing a credential's value (as it is, percent-encoded, Base64, JSON-escaped) with `***` in a node's result and in log lines ([6.8](06-runtime-view/06.08-credential-resolution.md)). |
| Artifact field | A custom field every artifact has (text, number, yes/no, choice, with a default); defined once on the board, set per artifact in the dialog's rail, read by runs as `${card.NAME}` (ADR-044; replaced the artifact types of ADR-035) |
| Card parameter | A typed value of an artifact defined by its type, checked when saved and readable in runs as `${card.NAME}`; plain user data, never a secret (ADR-035). |
| Run context | The `card` (the artifact's parameters at the start), the variables and the latest result of every node that ran in an execution, stored in `executions.context` (at most 64 KiB), written with every step and read by later nodes (ADR-033). |
| Reference (context) | `${node.NAME.output}`, `${node.NAME.data.key}`, `${var.name}`, `${now}` (the time of the evaluation, card #448) in an HTTP node's URL path or query, header values or body; replaced by text when the node runs, fails the node if it cannot be resolved. Not the same as a secret reference. |
| Variable | A named JSON value an Execute Command node sets with `"vars"` in its result line; part of the run context. |
| List | A JSON array under a name in the `data` of a node's result (no type of its own): the whole list `${node:ID.data.paths}`, an item `.N` (from 0), the number of items `.length`. Made by an agent with an answer format, a Code node or **Split List**; joined to text by **Join List**. At most `list_max_items` items (ADR-120). |
| For Each / loop | A node that runs the branch it leads to once for every item of a list, one after the other; the end of the branch is connected back to its input *Next item*. In the branch `${loop.item}`, `${loop.index}` (from 1) and `${loop.count}` are the item, its number and the number of items. A step in the branch carries `item_index` (ADR-121). |
| Repeat / round | A node that runs the branch it leads to round after round; the end of the branch is connected back to its input *Next round*, and an ordinary If in the branch is the condition that leaves the loop. It limits the rounds (`max_rounds`, the operator's `loop_max_rounds`) and ends a loop that no longer improves (the *marginal gain*: a measure that is a number, a direction, a least gain and a patience; the measure after round 1 is the baseline). `${loop.round}` (from 1) and `${loop.max_rounds}` read the round; a step in the branch carries `round` (ADR-122). |
| Workbench | The text files a user chose to keep with a card, by a Workbench node (Add, Remove, List, Read): they belong to the card and to the execution that wrote them, go with either, and are shown in a read-only explorer at the card. A taken name becomes `name-1.ext` unless Overwrite is on (ADR-123) |
| Split List / Join List | The nodes that make a list from a text (one item per line or a JSON array) and a text from a list (prefix, separator, marked cut, items marked as data by default) (ADR-120). |
| Branching node | An If or Switch node: compares values of the run context and leaves by a port of its own choice (If: `pass` / `not_pass`, and `fail` when it cannot decide and the error output is on; Switch: `case_1` ... `case_6` / `else`); a Switch's `else` means no case held or a comparison could not be decided (ADR-034). |
| Open mode | Running without `OPENARTIFACT_API_TOKEN`: pages and the browser API are open, `/api/v1` and `/mcp` answer 401, Execute Command nodes are refused and credentials cannot be saved. |
| Orphan process | A background process started by an Execute Command node that outlives a hard-killed application; the next start ends it using the registry (`code_registry`). |
| Quarantine | Unused code that is listed in `quarantine.json` and removed after 14 days without use (ADR-014 §3.6). |

