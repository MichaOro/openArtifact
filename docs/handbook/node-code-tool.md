---
id: node-code-tool
title: Execute Command tool
summary: The Execute Command tool lets an agent run your shell script or Python program with arguments it chooses; how the arguments arrive, what comes back, when it is allowed, the Read only switch and the typical messages.
order: 1220
since: 0.1.0
tags: [agent tools, execute command, code, sh, python, parameters, container, runner, read only]
---

# Execute Command tool

The **Execute Command** tool (group **Agent tools**, stored as the kind `code_tool`) gives an [agent](agent-tools.md) one function that you write. You write the program and name the parameters; the agent decides when to call it and with which values. What the program prints is the answer the agent reads. It runs exactly like an [Execute Command node](node-code.md): in a container of its own, started by the runner, with no network unless you allow it.

## When to use it

- Use it for a calculation, a conversion or a check that a model does badly or must not guess: a sum, a date, a checksum, a format check, a call of a small program that the image holds.
- Use an [Execute Command node](node-code.md) when the step is always the same and needs no decision; the agent adds nothing to it.
- Use a tool of your own kind when one exists: [Postgres tool](node-postgres-tool.md) for a database, [HTTP Request tool](node-http-tool.md) for web pages.
- The plain [Code node](code-node.md) is not available as a tool: an agent can only call this one.

## Before you start

The tool follows the rules of the Execute Command node ([When it is allowed](node-code.md)): the operator must have switched Execute Command on (`OPENARTIFACT_CODE_NODES_ENABLED=true`), the instance must have an access token, and a runner must be reachable. A secret the program needs is a stored secret named under **Secrets**; its value reaches the program as an environment variable of that name and is replaced by `***` in every answer. Where to store secrets: [Variables and references](variables-and-references.md), section "Secrets".

## Settings, ports and result

<!-- node-reference: code_tool -->
Found in the + menu under Agent tools.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Tool name | `tool_name` | text, up to 64 characters | empty | Core | The name the model calls it by (letters, digits, \_ and -). Empty: the node's name. |
| Description | `description` | text, several lines, up to the [content length](references-limits.md) | empty | Core | Tells the model what the tool does and when to use it. Name the parameters it takes below. |
| Language | `language` | choice: `sh`, `python` | python | Core | — |
| Code | `code` | code, up to the [content length](references-limits.md) | empty | Core | The model's arguments are 'input' in context.json; what the code prints is the answer. It runs in a container of its own, like an Execute Command node (ADR-113). |
| Secrets | `secrets` | text, several lines, up to 2000 characters | empty | Core | One secret name per line, available as environment variables. |
| Parameters | `parameters` | text, several lines, up to 5000 characters | empty | Core | One 'name: description' per line; the model fills them. Names: lowercase letters, digits and \_. |
| Network access | `network` | on or off | off | Advanced | Off: the code has no network interface at all. On: it joins the network the operator gives jobs; the instance must allow it (OPENARTIFACT_CODE_NETWORK_ALLOWED), else the node fails. |
| Workspace | `workspace` | text, up to 32 characters | empty | Advanced | Optional: the name of a directory the operator gave the runner (OPENARTIFACT_RUNNER_WORKSPACES); it is /workspace in the job. A name, never a path. |
| Workspace access | `workspace_access` | choice: Read only (`read`), Read and write (`write`) | Read only | Advanced | Write is refused when the operator gave the workspace read only. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 600 | 30 | Core | — |
| Read only | `read_only` | on or off | off | Optional | Tick it when this code only reads and changes nothing. A dry run then runs it; otherwise it skips it as a change. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Output | Tool (drawn at the top) | `tool` | always |

**Result**

- The node leaves no result for later nodes.
<!-- /node-reference -->

The **Parameters** are lines `name: description`. A name has lowercase letters, digits and `_`, at most 30 parameters. They become the parameters of the tool, and all of them are **required** and of the type `string`: the model is told so, and the program converts the text itself.

## What the agent sees

For the node of the example below (tool name `add`, two parameters) the provider receives this tool:

```json expected=code-tool-offered
{
  "name": "add",
  "description": "Adds two whole numbers.",
  "parameters": {
    "type": "object",
    "properties": {
      "a": {"type": "string", "description": "first number"},
      "b": {"type": "string", "description": "second number"}
    },
    "required": ["a", "b"]
  }
}
```

A tool without parameters takes an empty object. The **Description** is empty by default: write it, because it is the only thing that tells the model when to call the tool.

## What the program gets and returns

The program runs in a directory of its own. The file `context.json` holds the run (`card`, `vars`, `nodes`, as for an [Execute Command node](node-code.md)) and, in addition, the key `input`: the arguments of the call as JSON. The program reads `data["input"]["a"]`. It does **not** read the arguments from a `${...}` reference in the code.

What the program prints is the answer, without the last line break. When the program ends with a code other than 0, the answer is `Error: ` and the reason of the failure, then what the program printed (and for a crash the text of its error output). The step does not fail: the model reads the error and may try again.

## Example: add two numbers

The agent has this prompt:

```text setting=code-tool.prompt
What is 2 plus 3? Use the tool add and answer with the number only.
```

The code of the tool (language Python):

```python setting=code-tool.code
import json
import sys

data = json.load(open("context.json"))
try:
    print(int(data["input"]["a"]) + int(data["input"]["b"]))
except ValueError:
    print("a and b must be whole numbers")
    sys.exit(2)
```

The model calls the tool, and the answer is a text:

```json expected=code-tool-call
{"a": "2", "b": "3"}
```

```text expected=code-tool-result
5
```

With `{"a": "two", "b": "3"}` the program ends with the code 2, and the model reads:

```text expected=code-tool-failure
Error: Exit code 2
a and b must be whole numbers
```

## Reading and writing

An Execute Command tool counts as one that **changes something**, because a program can do anything. In a [dry run](agent-tools-writes.md) it is not run: the model reads `Dry run: add was not executed, it changes something. Go on as if it had worked.` Tick **Read only** (an optional setting) when the program only reads: a dry run then runs it. The switch is your word; the container does not check it.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Tool Adder: Execute Command nodes are switched off on this instance: set OPENARTIFACT_CODE_NODES_ENABLED=true in the environment and restart to switch them on` | The operator has not switched Execute Command on. This is the reason of the step; the model is not asked. | The operator sets the switch. |
| `Tool Adder: Execute Command nodes need OPENARTIFACT_API_TOKEN: the application is open without it` | The instance has no access token. | Set a token. |
| `Tool Adder: This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)` | **Network access** is on, the operator did not allow it. | Switch it off or ask the operator. |
| `Error: Exit code 1` and a traceback | The program crashed, usually because the model left out a parameter (`KeyError`). | Read `data["input"].get("a")` and print a clear message, then exit with a code other than 0. |
| `Error: the arguments are not valid JSON` | The model sent text that is no JSON object. | The model calls again; describe the parameters better. |
| `Error: Timeout after 30 s` | The program ran longer than **Timeout (seconds)**. | Make the program faster, or raise the timeout (up to 600). |
| `Error: the tool add did not answer within 300 s` | One call of any tool may take 300 seconds at most (less when the time limit of the agent is nearer). | Make the program faster. |

## Limits

- **Timeout (seconds)**: 1 to 600, default 30. No call of any tool may take longer than 300 seconds.
- The model reads an answer up to the **Tool result limit** of the agent (100000 characters unless set); a longer one is cut with a note.
- A tool name is the node's name or **Tool name** (letters, digits, `_`, `-`).

## Related

[Agent tools](agent-tools.md) · [Execute Command](node-code.md) · [Agent runtimes](agent-tools-runtime.md) · [What the agent sees and how often it may call](agent-tools-calls.md)
