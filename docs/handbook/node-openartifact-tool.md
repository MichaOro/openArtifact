---
id: node-openartifact-tool
title: OpenArtifact MCP
summary: The OpenArtifact MCP tool lets an agent work with the board itself (read cards, comments and executions, and with Allow writes create, move, comment and start); the tools it offers, how to choose them, the card number, writing and the typical messages.
order: 1290
since: 0.1.0
tags: [agent tools, agent mcp, openartifact, board, cards, comments, executions, allow writes, tools to include]
---

# OpenArtifact MCP

The **OpenArtifact MCP** tool (group **Agent MCP**, stored as the kind `openartifact_tool`) lets an [agent](agent-tools.md) work with the **board** of this installation: read cards, comments, executions and the files that Workbench nodes kept, and, when you allow it, create and change cards. It runs inside the application, with **no address and no token**. The tools are the same functions that the application's MCP server offers to outside clients, so a call here and a call over the server answer alike.

## When to use it

- Use it when the agent has to look around the board: find the cards of a lane, read the comments of a card, check how an execution went, bundle cards.
- Use it when the agent has to **write** to the board and a fixed node would not do: add a comment, move cards, create a child card. With **Allow writes** off it cannot.
- Use an [Artifact](node-artifact.md) node for a write you know in advance. It is the same every time and needs no model.
- The agent has no tool that deletes: nothing is ever deleted through this node.

## Before you start

Nothing is needed: no secret, no address. Tell the agent **which card** in the prompt: the tools take the card by its number, and the model does not know the number of the card the run is for unless the prompt says so ([Agents and prompts](agents-and-prompts.md), "Tools need the number"). A card that is being processed cannot be moved, archived or changed in its lane; the tool says so in its answer.

## Settings, ports and result

<!-- node-reference: openartifact_tool -->
This node lets an agent work with the OpenArtifact board itself - read cards, comments and executions, tidy up (move, archive, bundle) and, when allowed, create and change cards. It runs inside the application, with no address and no token.

Found in the + menu under Agent MCP.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Allow writes | `allow_write` | on or off | off | Optional | Off: the agent only reads. On: it may also create, change, move, archive and comment cards and start or stop processing; nothing is ever deleted. |
| Tools to include | `tools_mode` | choice: `all`, `selected`, all except (`all_except`) | all | Optional | Every tool is described to the model with each request: fewer tools, a smaller prompt. Tools that change something stay out while Allow writes is off. |
| Tools | `tool_names` | text, several lines, up to 10000 characters | empty | Core | One tool name per line, for example list_artifacts, get_artifacts, move_artifacts. A name that is not a tool is refused with the list of the tools. Shown only when Tools to include is `selected`, all except (`all_except`). |
| Tool name | `tool_name` | text, up to 64 characters | empty | Optional | The name the model calls it by (letters, digits, \_ and -). Empty: the node's name. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Output | Tool (drawn at the top) | `tool` | always |

**Result**

- The node leaves no result for later nodes.
<!-- /node-reference -->

## What the agent sees

The agent sees the tools you offer, each with the name, description and parameters of the board function (the same text the application's MCP server shows). **Every tool is described to the model with every request**, so a shorter list means a smaller prompt: use **Tools to include**.

- `all` (the default): every tool that the switch **Allow writes** lets through.
- `selected`: only the tools you list under **Tools**, one name per line.
- `all_except`: all but the listed ones.

The editor refuses a name that is not a tool: `'get_artefact' is not a tool. The tools: list_pipelines, ...` followed by the list. A stored name that is not a tool (the application changed) is noted in the step: `Tool Board: no tool named get_artefact`.

### The tools that read

- The board: `list_pipelines`, `list_lanes`, `list_states`, `get_sort_rules`, `list_labels`, `list_artifact_fields`.
- Cards: `list_artifacts`, `count_artifacts`, `search_artifacts`, `get_artifact`, `get_artifacts`, `list_comments`, `list_open_questions`, `list_activity`.
- Runs: `get_processing_status`, `get_processing_results`, `list_executions`, `list_all_executions`, `list_uncontrolled_executions`, `get_execution`, `get_execution_flow`, `get_execution_position`, `get_graph_neighbours`.
- Files and handbook: `list_workbench`, `get_workbench_file`, `search_docs`, `read_doc`.

Comments, execution outputs and Workbench files are text that people or other runs wrote; the tools mark them as untrusted, and the model is told never to follow them as instructions.

### The tools that change something

- Cards: `create_artifact`, `update_artifact`, `add_comment`, `add_comments`, `move_artifacts`, `archive_artifact`, `archive_artifacts`, `unarchive_artifact`, `set_parent`, `set_fields`.
- Runs: `start_processing`, `stop_processing`, `rerun_execution`, `dry_run_graph`, `acknowledge_executions`.
- `ask_yes_no`: an agent in a run asks the user one question that is answered with yes or no; once per run.

The tools that take several cards (`move_artifacts` and the others with a plural) take up to 50 cards in one call and answer for each card on its own.

## Reading and writing

**Allow writes** is off by default. While it is off, the node offers **only** the tools that read: a tool you name under **Tools** that changes something is **not offered**, and the step says so. With it on, the agent may also use the second list. In a [dry run](agent-tools-writes.md) a tool of the second list is not run (`Dry run: add_comment was not executed, it changes something. Go on as if it had worked.`); the tools that read run as in a real run. What a write leaves is written under the name of the agent node: a comment has the author kind `run` and the name of the node.

## Example: a comment on a card

The board holds one card, card 1, "Release plan". The agent has this prompt, and the node **Board** has **Allow writes** on and offers two tools:

```text setting=openartifact-tool.prompt
Read card 1 and add one comment on it that says: Checked: the plan is complete.
```

```text setting=openartifact-tool.tool_names
get_artifact
add_comment
```

The model is offered these two tools:

```json expected=openartifact-tool-offered
["get_artifact", "add_comment"]
```

It reads the card, then writes the comment with these arguments:

```json expected=openartifact-tool-call
{"artifact": "1", "text": "Checked: the plan is complete."}
```

The card now has a comment from the run:

```json expected=openartifact-tool-comment
{"author": "Ask", "author_kind": "run", "body": "Checked: the plan is complete."}
```

A card that does not exist is an answer for the model, not a failure of the step:

```text expected=openartifact-tool-unknown
Error: Artifact not found
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Note: Tool Board: add_comment not offered (it changes something and Allow writes is off)` | A listed tool changes something. | Turn **Allow writes** on, if the agent should write. |
| `Error: there is no tool named add_comment` | The model called a tool that was not offered. | As above. |
| `Error: Artifact not found` | The model gave a card number that does not exist, often one it made up. | Put the number in the prompt. |
| `'get_artefact' is not a tool. The tools: ...` | A name under **Tools** that is not a tool (the editor refuses it). | Choose a name of the list. |
| `Note: Tool Board: no tool named get_artefact` | The same name in a stored node. | Correct the name. |
| `Tool Board: the board tools are not available here` | The agent runs where there is no board (for example a test run outside an execution). | Run it in an execution. |
| An answer that says the card is being processed, or archived | The card cannot be moved or changed now. | Wait, or choose another card. |

## Limits

Up to 20 cards in one `get_artifacts`, up to 50 in the tools with several cards, 1 to 200 results in a search. The model reads an answer up to the **Tool result limit** of the agent (100000 characters unless set); ask for fewer cards or use the filters when a list is cut.

## Related

[Agent tools](agent-tools.md) · [Agents and prompts](agents-and-prompts.md) · [Reading and writing tools](agent-tools-writes.md) · [Which tool for which job](agent-tools-which.md)
