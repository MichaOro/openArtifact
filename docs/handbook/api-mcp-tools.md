---
id: api-mcp-tools
title: The tools of the MCP server
summary: Every tool of the MCP server in groups - cards and the board, runs and executions, the handbook, the emergency stop, storage, secrets, agents, providers, guards, the observe mode and notifications - with the arguments each needs and whether it changes something.
order: 2070
since: 0.1.0
tags: [mcp, tools, list_artifacts, start_processing, create_artifact, stop, observe, guards, notification, arguments]
---

# The tools of the MCP server

The server offers **58 tools**. The column **Changes** says whether a call changes something in the application (yes) or only reads (no). **Needs** names the arguments you must give; the others are optional. Every tool is described to the client with its full argument list (`tools/list`, [The MCP server](api-mcp.md)); this page says what each is for. A card is named by its number, a lane, pipeline, stage and action by name or id.

## The board

| Tool | Changes | Needs | What it does |
|------|---------|-------|--------------|
| `list_pipelines` | no | | The pipelines with their stages in running order and the actions of each stage. |
| `list_lanes` | no | | The lanes in order, with name, id and style. |
| `list_states` | no | | The values of the state field. |
| `get_sort_rules` | no | | How the cards of each lane are ordered. |
| `list_labels` | no | | The labels. |
| `list_artifact_fields` | no | | The fields every card has, with kind, default and limits. |

## Cards: reading

| Tool | Changes | Needs | What it does |
|------|---------|-------|--------------|
| `list_artifacts` | no | | Cards in board order. Optional `lane`, `parent`, `labels`, `archived`, `brief` (a compact form), `limit` (up to 500), `offset`. |
| `count_artifacts` | no | | How many cards, in total or in one `lane`. |
| `search_artifacts` | no | `query` | Cards whose title or text contains the text, or whose number it is. |
| `get_artifact` | no | `artifact` | One card. |
| `get_artifacts` | no | `artifacts` | Up to 20 cards at once, optionally with their comments. |
| `list_comments` | no | `artifact` | The comments of a card, oldest first. |
| `list_open_questions` | no | | The questions to the user that nobody has answered yet. |
| `list_activity` | no | `artifact` | What changed on a card and who did it, newest first, in pages. |
| `list_workbench` | no | `artifact` | The files that Workbench nodes kept for a card. |
| `get_workbench_file` | no | `artifact`, `file_id` | The text of one such file, in parts. |

## Cards: changing

None of these deletes. The bulk tools take at most **50 cards** per call, handle each card on its own and say why one was refused; `dry_run` only reports.

| Tool | Changes | Needs | What it does |
|------|---------|-------|--------------|
| `create_artifact` | yes | `title` | Creates a card (lane, body, parent, pipeline, fields, state, labels optional); `request_key` makes a repeated call harmless. It is not started. |
| `update_artifact` | yes | `artifact` | Changes a card in one go, or not at all: title, body, lane, state, labels, pin, fields, parent, pipeline, `archive`. |
| `add_comment` | yes | `artifact`, `text` | Adds a comment under the name of the token. |
| `archive_artifact` | yes | `artifact` | Puts one card into the archive. |
| `unarchive_artifact` | yes | `artifact` | Takes one card out of the archive. |
| `move_artifacts` | yes | `artifacts`, `lane` | Moves cards into a lane. |
| `archive_artifacts` | yes | `artifacts` | Archives several cards. |
| `set_parent` | yes | `artifacts` | Makes cards the children of a card (`parent`), or takes them out of their parent. |
| `set_fields` | yes | `artifacts`, `fields` | Sets the same field values on several cards. |
| `add_comments` | yes | `artifacts`, `text` | Adds the same comment to several cards. |

## Runs and executions

| Tool | Changes | Needs | What it does |
|------|---------|-------|--------------|
| `start_processing` | yes | `artifact` | Starts a run. Optional `pipeline`, `stage`, `action`; `dry_run`, `inputs` and `version` for a dry run. Queued at the limit. |
| `dry_run_graph` | yes | `graph` | A dry run of a pipeline, or of an action by itself; the published version unless `version` is `draft`. |
| `stop_processing` | yes | `artifact` | Stops the run of a card, or cancels a start that waits in the queue. |
| `rerun_execution` | yes | `execution`, or `artifact` and `number` | Starts the same card again with the published version. |
| `acknowledge_executions` | yes | `executions` or `all` | Marks executions the system ended by itself as seen. |
| `get_processing_status` | no | `artifact` | How the run stands. |
| `get_processing_results` | no | `artifact` | Every step of the run with its output. |
| `list_executions` | no | `artifact` | The executions of a card, newest first (up to 500). |
| `list_all_executions` | no | | The executions of all cards with filters (`status`, `started_by`, `pipeline`, `query`, `since`, `until`, `dry_run`, `observed`) and a `cursor`. |
| `list_uncontrolled_executions` | no | | Executions the system ended without a stop by a user, a program or MCP, not yet acknowledged. |
| `get_execution` | no | `artifact`, `execution` | One execution with its steps and its context. |
| `get_execution_flow` | no | `artifact`, `execution` | The path of an execution through the graphs; `outputs` adds step outputs. |
| `get_execution_position` | no | `artifact`, `execution` | Where an execution is, and what comes next. |
| `get_graph_neighbours` | no | `graph` | Every node of a pipeline or action with what leads to and from it. |

## The handbook

| Tool | Changes | Needs | What it does |
|------|---------|-------|--------------|
| `search_docs` | no | `query` | Searches the handbook that was loaded into the application ([The handbook as the assistant's knowledge](assistant-handbook.md)). |
| `read_doc` | no | `id` | Reads one page, or one section of it. |

## The instance

| Tool | Changes | Needs | What it does |
|------|---------|-------|--------------|
| `get_stop_switch` | no | | The emergency stop: whether it is on, since when, whether the switch is offered, how many executions run. |
| `set_stop_switch` | yes | `active` | Switches the emergency stop on (aborts every running execution at once and refuses every start) or off. Refused with `stop_unavailable` unless the user offers the switch in the personal settings. |
| `get_storage_status` | no | | The size of the database and its biggest tables, the last cleaning pass. |
| `preview_storage_cleanup` | no | | What a cleaning pass would delete now. It changes nothing. |
| `list_secrets` | no | | The names and dates of the stored secrets. Never values. |
| `list_agents` | no | | The agents, with their published version, how many nodes use them and their tags; `tags` (every one), `status` and `sort` narrow and order the list. |
| `get_agent` | no | `agent` | One agent with its published configuration, its draft and its versions. |
| `list_providers` | no | | The LLM providers with their models and the last connection test. Never a key. |
| `heartbeat` | yes | `execution_id` | Says that a running execution still makes progress (a note of up to 200 characters); the stall clock of its guards starts again. |
| `send_notification` | no | `type`, `text` | Shows a short notice on the pages that are open now (`type`: `error`, `success`, `warning` or `info`). Nothing is stored. |

## Guards and the observe mode

| Tool | Changes | Needs | What it does |
|------|---------|-------|--------------|
| `list_guards` | no | | The guard library with attachments and tags; narrow it with `pipeline` or `action_definition`, `tags` (every one), `status`, and order it with `sort`. |
| `set_guard_enabled` | yes | `guard`, `enabled` | Switches a guard on or off where it is attached. Off acts at once on running executions. |
| `get_observe_mode` | no | `pipeline` | The observe mode of a pipeline: draft, published, state and counters. |
| `set_observe_mode` | yes | `pipeline`, `enabled` | Sets it in the **draft**; it goes live with a publication. With `publish` true this call publishes the pipeline too, and is refused when the draft holds other unpublished changes. |
| `release_observe_block` | yes | `pipeline` | Releases a pipeline from its observe mode: it runs for real again. |
| `observe_again` | yes | `pipeline` | Observes a pipeline again from now. |

## The same tools elsewhere

The tools of the groups **The board**, **Cards** (reading and changing), **Runs and executions** and **The handbook** are the same functions that the **OpenArtifact MCP** node gives to an agent in a pipeline ([OpenArtifact MCP](node-openartifact-tool.md)) and that the assistant uses with its own limits ([What the assistant may change](assistant-writes.md)). The tools of **The instance** and of **Guards and the observe mode** exist only on this server.

## Related pages

[The MCP server](api-mcp.md); [Errors and status codes](api-errors.md).
