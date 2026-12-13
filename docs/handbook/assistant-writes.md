---
id: assistant-writes
title: What the assistant may change
summary: Allow writes, the tools that change cards and the drafts of pipelines, actions, agents and guards, what the assistant never does (publish, credentials), the write limit of a conversation, refused secrets and how its changes are recorded.
order: 1940
since: 0.1.0
tags: [assistant, allow writes, draft, create_graph, add_node, set_agent_draft, set_guard_draft, write limit, secrets, change history, bulk]
---

# What the assistant may change

By default the assistant only looks. This page explains what it may change when you let it, what it never changes, and what protects you from a mistake of the model.

## Allow writes

A tool that changes something is offered only when **both** hold:

1. the tool is switched on under **Enabled tools**, and
2. **Allow writes** is on (**Settings > Personal**, tab **Assistant**).

With **Allow writes** off, the tools that change something do not exist for the assistant, even when they are ticked; if the model calls one, the answer is "there is no tool named NAME". Switch **Allow writes** on only for a task that needs it and off again afterwards. The tools are listed in the tree of the settings under **Write (only with Allow writes)**.

## What it never does

- **It never publishes.** No tool publishes a pipeline, an action definition, an agent or a guard, and no tool switches a guard on or off. Every change goes to the **draft**; nothing that runs uses a draft until **you** publish it ([Draft, versions and publishing](pipelines-versions.md)). When you ask it to publish, it tells you to do it with the normal controls.
- **It never touches credentials.** It cannot create, change, read or delete a stored credential or token.
- **It deletes no card.** There is no tool for it; it can archive and take out of the archive. It does not set an Artifact node to delete a card or switch **Allow deleting** on either: it refuses and tells you to set that yourself in the editor.
- **It does not run a draft** (see [Starting a pipeline from the assistant](assistant-start.md)).

## Cards

These tools work as the board tools of the [OpenArtifact MCP](node-openartifact-tool.md) node and of the MCP server, with extra limits for the assistant.

| Tool | What it does |
|------|--------------|
| `create_artifact` | Creates a card (title, body, lane, parent, fields, state, labels). It does not start it. |
| `update_artifact` | Changes a card in one go: everything is checked first and done together, or nothing is done. |
| `add_comment` | Adds a comment under the name of the assistant. |
| `archive_artifact`, `unarchive_artifact` | Puts one card into the archive or back. |
| `move_artifacts` | Moves cards into a lane. |
| `archive_artifacts` | Archives several cards. |
| `set_parent` | Makes cards the children of a card, or takes them out of their parent. |
| `set_fields` | Sets the same field values on several cards. |
| `add_comments` | Adds the same comment to several cards. |

- **At most 10 cards in one call** (the MCP server takes 50). A longer call is refused: "at most 10 cards in one call (got 11); split the call into calls of 10 cards or fewer".
- Each card is done on its own; the answer says why one was refused. The tools take a `dry_run` that only reports. The instructions of the assistant ask it to preview with `dry_run` before it changes more than three cards, and to say what it changed afterwards.
- A card that a run works on cannot be moved or archived, as for you ([Board and cards](board-and-cards.md)).

## Drafts of pipelines and action definitions

Six tools build and change the draft of a **pipeline** or an **action definition**.

| Tool | What it does |
|------|--------------|
| `create_graph` | Creates a pipeline (trigger and complete node, connected) or an action definition (trigger and output, connected). The name is unique per kind. |
| `add_node` | Adds a node. `kind` is a kind from `list_node_types`; an action node needs `stage`, the name of a stage; `config` holds the settings by key and is checked as the editor checks them. |
| `update_node` | Changes the name, the place or the settings of a node. `config` is merged per key and `null` resets a key. A change that changes nothing is not logged. |
| `delete_node` | Deletes a node with its connections (a stage with its actions). The trigger and the ending stay. |
| `connect` | Connects an output port to an input port. An output has one connection: an earlier one from the same port is replaced, and the answer says so. |
| `disconnect` | Removes one connection by its id. |

The assistant works as you do in the [pipeline editor](pipelines-editor.md): the same checks apply, and an invalid node or connection is refused with the reason and **changes nothing**. After building, it can run `check_graph` (the check before publishing) and tell you what is left. You open the draft in the editor, try it, and publish it yourself.

Typical refusals: "A node called 'NAME' exists: names are unique in a graph", "A action called 'NAME' exists: names are unique per kind here", "Unknown node kind 'NAME'. Find the kinds with list_node_types", "An action needs a stage of this graph: say stage".

## Drafts of agents and guards

| Tool | What it does |
|------|--------------|
| `set_agent_draft` | Sets fields of an agent's draft. Only the fields you give are merged into the draft; the others stay. The draft is saved only if it is valid, else nothing changes. |
| `set_guard_draft` | Sets fields of a guard definition's draft. Attachments, switching on and off and publishing are not touched. |

The fields of an agent the assistant may set are `answer_format`, `bare`, `fallback_model`, `fallback_provider_id`, `inputs`, `inputs_enabled`, `limits_enabled`, `max_iterations`, `max_tokens`, `max_turns`, `model`, `on_limit`, `provider_id`, `repeat_hint_after`, `request_timeout_seconds`, `retries`, `system_prompt`, `system_prompt_enabled`, `temperature`, `timeout_seconds`, `token_budget`, `tool_result_chars`, `total_timeout_seconds` and `user_prompt`.

The fields that choose **where an agent runs and which systems it uses** are yours to set: `runtime`, `ext_provider`, `ext_secret`, `ext_gateway`, `git_secret`, `repo`, `base`, `branch`, `branch_missing`, `target`, `bring_in` and `push`. A call that names one is refused: "runtime cannot be set by the assistant: they choose where the agent runs and connect external systems and credentials, the user sets them in the agent's form". An unknown field is refused with the list of fields. The answer of a successful call lists `changed_fields`, the `problems` that still stop the agent from being published and the note "Only the draft changed. The user publishes it; nothing that runs uses it before."

## Secrets are refused

A secret never goes into a definition in plain text. Before anything is saved, the settings and texts the assistant writes are scanned for the shape of a known token, for the value of a stored credential and for lines like `password=...`. The message names the field and the kind, never the text:

- `'headers' looks like a GitHub token written in plain text and is not saved: keep it in the credential store (Settings, Credentials) and write ${secret:NAME} instead`
- `'KEY' contains the value of the stored credential 'NAME' and is not saved: write ${secret:NAME} instead`
- `'KEY' is a credential setting: the assistant does not set credentials. The user picks the stored credential in the editor`
- For agents and guards: `FIELD looks like it holds a GitHub token: a secret never goes into a definition in plain text, use a reference ${secret:NAME} to a stored credential instead`

The assistant may write the **reference** `${secret:NAME}`, the name of a stored credential, when a node needs a secret: the node then reads the value at run time. In prose fields such as a prompt, a line like `password=...` is not an error; a token shape is.

## The write limit

A conversation may make **at most 30 write calls**. Every call of a tool that changes something counts, also a call that was refused, so a loop of refused edits ends. At the limit the answer is "write limit: a session may make at most 30 write calls and this one has used them; tell the user what is done and what is left", and the assistant reports where it stopped. The count belongs to the conversation: a follow-up message continues it. To go on, start a **new conversation**.

## What is recorded

- **Change history.** Every change the assistant makes is recorded with the author **Assistant**, marked "Made by the assistant", in the change history of the card, the pipeline, the action definition, the agent or the guard. Entries name the nodes and fields concerned, never values ([Board and cards](board-and-cards.md), history of a card).
- **Security events.** The application keeps an internal record: each call of a tool that changed something (`assistant.tool_write`) and each refused call (`assistant.tool_refused`, with a reason such as `not_enabled`, `unknown_tool`, `invalid_arguments`, `needs_confirmation` or `write_limit`), with the id of the conversation, never a text or a key. There is no page for it.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| "there is no tool named NAME" for a tool that you want | The tool is off, or it writes and **Allow writes** is off. Switch it on in the settings. |
| The assistant says it cannot publish | That is by design. Open the pipeline, check it and publish it. |
| The write limit message | Start a new conversation and continue in smaller steps. |
| "at most 10 cards in one call" | The assistant splits the call by itself; ask it to work in groups. |

## Related pages

[The tools of the assistant](assistant-tools.md); [Typical messages of the assistant](assistant-mistakes.md); [Saving, drafts and the check](graph-editor-saving.md).
