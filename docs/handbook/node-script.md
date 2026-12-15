---
id: node-script
title: Code
summary: The short reference of the Code node, a small Python script that hands back text, values and files, when it is allowed to run and which page explains it in depth.
order: 810
since: 0.1.0
tags: [code, script, python, sandbox, runner, files]
---

# Code

The **Code** node (group Core, stored as the kind `script`) runs a small Python script and hands back a text, some values and files. It is the node for changing a text, counting, building a report or writing a file where no other node does what you need. It has no shell, no network, no secrets and no access to the data of the application.

This page is the reference. The page [The Code node](code-node.md) teaches it in small examples, step by step, and [Lists and loops](lists-and-loops.md) shows it next to lists.

## When to use it

- Use Code for work on data that is already in the run: text, numbers, dates, JSON, a report from the results of earlier nodes.
- Use [Execute Command](node-code.md) when you need a command, a program of the image or a network. It is off by default.
- Use [Edit Fields](edit-fields.md) when you only set a few values from references: it needs no script.

## Settings, ports and result

<!-- node-reference: script -->
Found in the + menu under Core.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Code | `code` | code, up to the [content length](references-limits.md) (python) | empty | Core | The (i) next to it opens a help text. |
| Input files | `input_files` | text, several lines, up to 10000 characters | empty | Optional | Files of other nodes the script opens under in/ (read only): the name it finds a file under and the reference to the file; pick a file after ${node:, or draw a line to the row in the Mapping tab. Without a name the file keeps its own path. Up to 50 files and 2 MiB; never trust what a file holds. May hold references. |
| Input values | `input_values` | list of fields | empty list | Optional | Values the code takes in: a name, a type and a value (text or references like ${(Names).data.count} or ${card.title}). They are worked out before the code runs and it reads them as context\["values"\]\["name"\], typed. A value that does not fit its type fails the node. |
| Output values | `output_values` | list of fields | empty list | Optional | Values the code hands back in result\["data"\]: the name a later node reads (${(Name).data.value}), a type and, when the value is a variable of the code, that variable (iteration -\> it_count). A required one that is missing fails the node. Other keys of data still work. |
| Output files | `output_files` | list of fields | empty list | Optional | Files the code promises to return in result\["files"\]: the file (its path), the name a later node reads it under (empty: the path; ${node:Name.file:NAME}) and whether it is required. A required file that is missing fails the node. |
| Description | `description` | text, several lines, up to 1000 characters | empty | Optional | What this code does, for the people who read the pipeline. It does not change how the code runs. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 600 | 30 | Optional | — |
| Output limit | `output_limit_bytes` | size in bytes, 1024 to 67108864 | none | Optional | The most this node keeps of what the code prints; the rest is cut off. Never above the instance limit (64 KiB unless changed); files and data have their own. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `files`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- It can return text files that later nodes refer to.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## What the script hands back

A script ends by setting `result`, a dictionary with up to three keys, all optional:

| Key | What it is | Read in a later node as |
|-----|------------|-------------------------|
| `output` | The text of the node | `${(Code).output}` |
| `data` | Values, at most 1048576 characters (1 Mi) as JSON | `${(Code).data.count}` |
| `files` | A list of text files, each `{"path": ..., "content": ...}` | `${node:Code.file:names.txt}` |

Without `result`, what the script prints is the output. The run is available to the script as `context` (`card`, `vars`, `nodes`). References such as `${card.title}` are filled in only in the settings of nodes, not inside the code.

## When it is allowed

| Condition | If it is not met | Message of the step | Kind |
|-----------|------------------|---------------------|------|
| `OPENARTIFACT_CODE_SCRIPTS_ENABLED` is not `false` (it is on by default) | The node does not run. | `Code nodes are switched off on this instance (OPENARTIFACT_CODE_SCRIPTS_ENABLED=false): set it to true and restart to switch them on` | `permission_denied` |
| An access token is set, or `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN=true` | The node does not run. | `Code nodes need OPENARTIFACT_API_TOKEN: the application is open without it` | `permission_denied` |
| The runner is the runtime (`OPENARTIFACT_CODE_RUNTIME=sandbox`) and reachable | The node fails. A script never runs inside the application. | `The Code node runs only in the sandbox: it needs the runner (OPENARTIFACT_CODE_RUNTIME=sandbox and a reachable runner, see the security guide)` | `unavailable` |

Unlike Execute Command, the Code node needs no consent beyond these: it runs in a container without network, secrets or application data.

## Step by step

1. Add **Code** from the group Core and connect it between two nodes.
2. Write the script in **Code**. Imports are limited to a list of standard modules; `os`, `sys`, `subprocess` and packages from outside are refused ([The Code node](code-node.md)).
3. To read a file of another node, list it under **Input files**; the script opens it as `in/NAME`.
4. Connect **On Pass**, and choose **If the node fails** for the failing case.

## Example: count the words of the card title

```python example=words
title = context["card"]["title"]
words = title.split()
result = {
    "output": f"{len(words)} words",
    "data": {"count": len(words), "first": words[0]},
}
```

```json context=words
{"card": {"id": "00000000-0000-4000-8000-000000000000", "number": 1, "title": "Write the release notes", "body": ""}}
```

The output of the node:

```text expected=words
4 words
```

Its data, read in a later node as `${(Code).data.count}`:

```json expected-data=words
{"count": 4, "first": "Write"}
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `NameError: name 'x' is not defined` and similar errors of Python | The script has a mistake. The step shows the error and the line. | Fix the script. |
| `ImportError` for a module such as `os` | Only a list of standard modules may be imported. | Use another way, or use Execute Command. |
| The messages of the table above | The instance does not allow the node. | Ask the operator. |
| A result that is not accepted, a path with `..`, a file that is too large | The result must follow the contract. | The cures are in [The Code node](code-node.md), section "Typical errors". |

## Limits

The script is up to the content length (100000 characters by default). **Timeout (seconds)** is 1 to 600, 30 by default; the printed output is cut at **Output limit** and ends with `[output truncated]`. Input files: up to 50 files and 2 MiB together. `data` is at most 1048576 characters (1 Mi) as JSON. Files and data have their own limits ([The Code node](code-node.md)).

Related pages: [The Code node](code-node.md), [Execute Command](node-code.md), [Lists and loops](lists-and-loops.md), [Failures and their kinds](execution-nodes-failures.md).
