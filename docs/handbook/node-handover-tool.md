---
id: node-handover-tool
title: Hand Over tool
summary: The Hand Over tool lets an agent hand over its result as a document with the fields you define; the server checks every call, a document that does not fit goes back with the exact reason, and a later node reads the accepted one.
order: 1260
since: 0.1.0
tags: [agent tools, hand over, handover, document, fields, schema, structured result]
---

# Hand Over tool

The **Hand Over Tool** (group **Agent tools**, stored as the kind `handover_tool`) lets an [agent](agent-tools.md) hand over a result as a **document with fields you define**: a verdict, a number, a list of reasons. The server checks every call against your fields. A document that does not fit goes back to the agent with the exact list of what is wrong, and the agent may try again. The accepted document becomes the result of the tool node, so a later node reads it as `${(Name of the tool node).data.field}`. The tool changes nothing outside the run.

## When to use it

- Use it when later nodes have to **work with the answer**: an [If](node-if.md) on a verdict, a number in an expression, a list to loop over. A free text answer would have to be parsed.
- Use it when the agent should deliver **several results in one step**, or when one agent has two documents (two Hand Over tools, each with its own fields).
- For one answer of a fixed shape at the **end** of the agent's work, the agent's own **Answer format** does the same without a tool node ([Catching a lazy agent](lazy-agent.md) shows one). The Hand Over tool is for a document that the agent hands over **while** it works or more than once, and that is a result of its own node.

## Before you start

Nothing is needed: no secret, no connection. Decide the fields first. The agent will fill exactly these.

## Settings, ports and result

<!-- node-reference: handover_tool -->
This tool lets an agent hand over a result as a document with the fields you define. The server checks every call; a document that does not fit goes back to the agent with the exact reason, and it may try again. A later node reads the accepted document as ${(Name of this node).data.field}.

Found in the + menu under Agent tools.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Tool name | `tool_name` | text, up to 64 characters | empty | Core | The name the model calls it by (letters, digits, \_ and -). Empty: the node's name. |
| Description | `description` | text, several lines, up to 100000 characters | Hand over the result as a document. Call it when you are do… | Core | Tells the model what the tool is for and when to use it. The fields below, with their descriptions, are what the model fills in. |
| Fields | `fields` | list of fields | empty list | Core | The fields of the document, flat (no field holds an object). The model hands over exactly these; a document with a missing, mistyped or unlisted field is refused with the reason. |
| Size limit | `max_bytes` | size in bytes, 1024 to 65536 | 16384 | Optional | The most one document takes in the run (bytes of UTF-8 JSON). A text or a list that does not fit is left in a file of this node (answer_NAME.md or .json, read as ${(Name).data.field} or ${node:ID.file:PATH}) and is never cut; a document that does not fit even then is refused with a message that says so. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Output | Tool (drawn at the top) | `tool` | always |

**Result**

- The node leaves an output and data that later nodes can refer to.
<!-- /node-reference -->

The **Fields** are a list. Each field has a **name** (lowercase letters, digits and `_`, up to 32 characters, starting with a letter), a **type**, **required** or not, and a **description** (up to 300 characters) that tells the model what to put there. The types are **Text**, **Number**, **True or false** (`boolean`), **Choice** (2 to 20 values of up to 60 characters; the model must pick one) and **List of texts** (up to 50 items). At most 30 fields, and no field holds an object. The default **Description** of the tool is: `Hand over the result as a document. Call it when you are done, with every required field filled in; if the answer says what is wrong, call it again with a corrected document.`

## What the agent sees

The parameters of the tool are exactly your fields, and nothing else is allowed (`additionalProperties` is false). A field marked required is in `required`. For the fields of the example below, named `report`:

```json expected=handover-offered
{
  "name": "report",
  "description": "Hand over the result as a document. Call it when you are done, with every required field filled in; if the answer says what is wrong, call it again with a corrected document.",
  "parameters": {
    "type": "object",
    "properties": {
      "verdict": {"type": "string", "enum": ["approve", "reject"], "description": "The decision"},
      "reasons": {"type": "array", "items": {"type": "string", "maxLength": 100000}, "maxItems": 50}
    },
    "required": ["verdict"],
    "additionalProperties": false
  }
}
```

## What comes back

- A document that fits: the answer `handed over`. The tool does not end the step; the agent decides when it is done.
- A document that does not fit: `Error: the document was not accepted: ` followed by every problem, then `. Call the tool again with a corrected document.`
- The **last** accepted document counts. A refused call changes nothing. The step keeps every call, and shows the accepted documents in its data under `handovers`.

After the step the document is the result of the tool node: `${(Verdict).data.verdict}` reads one field, `${(Verdict).output}` the whole document as JSON. If the agent never hands over an accepted document, the node has no result and a reference to it is unresolved.

## Example: a verdict for a later node

```text setting=handover.prompt
Judge the ticket "The login button does nothing" and hand over your verdict with the tool report.
```

The fields of the tool node **Verdict** as they are stored (the editor of **Fields** writes this):

```json setting=handover.fields
[
  {"name": "verdict", "type": "choice", "required": true, "choices": ["approve", "reject"], "description": "The decision"},
  {"name": "reasons", "type": "list"}
]
```

A node **Use** of the type Edit Fields after the agent sets a variable from the document:

```text setting=handover.line
${(Verdict).data.verdict}: ${(Verdict).data.reasons}
```

The model first hands over a verdict that is not one of the choices, and the answer it reads is:

```json expected=handover-first-call
{"verdict": "maybe"}
```

```text expected=handover-first-result
Error: the document was not accepted: 'verdict' must be one of: approve, reject. Call the tool again with a corrected document.
```

The second call is accepted, and the answer is `handed over`:

```json expected=handover-second-call
{"verdict": "approve", "reasons": ["steps are clear"]}
```

Then the node **Use** gets the document through the reference (a list is written as JSON text). The variable `line` of the run is:

```text expected=handover-line
approve: ["steps are clear"]
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Error: the document was not accepted: 'verdict' is required. Call the tool again with a corrected document.` | A required field is missing or `null`. | None: the model reads it and calls again. Describe the fields better if it keeps failing. |
| `Error: the document was not accepted: unknown field 'extra' (the fields are: verdict, reasons). Call ...` | The model added a field. | As above. |
| `Error: the document was not accepted: 'score' must be a number` | A value of the wrong type. Also `must be true or false`, `must be a text`, `must be a list of texts`. | As above. |
| `Error: the document was not accepted: the document is 20000 bytes, more than the limit of 16384 bytes, also with its long texts left in files. Call ...` | The document is larger than **Size limit** even though its long texts and lists were taken out into files: it is made of many short fields. | Raise **Size limit** (up to 64 KiB) or ask for fewer fields. |
| `Tool Verdict: No fields are defined: the model would have nothing to hand over` | The node has no fields (the reason of the step; the model is never asked). | Add at least one field. |
| The later reference `${(Verdict).data.verdict}` is unresolved | The agent never handed over an accepted document. | Say in the prompt that the agent must call the tool; read how many calls were made in the step. |

## Limits

**Size limit**: 1 KiB to 64 KiB of JSON, default 16 KiB: what the document takes in the run. At most 30 fields. A text field may hold as many characters as a card body (100,000), and a list may hold 100,000 characters in each entry. **A long text or list is never refused for its size and never cut:** when the document is over **Size limit**, its longest texts and lists are taken out one by one into files of this node (`answer_FIELD.md` for a text, `answer_FIELD.json` for a list), and the document holds a marker `{"spilled_to_file": "answer_FIELD.md", "characters": N}` in their place. A later node reads the field as before: `${(Verdict).data.field}` gives the whole text, read back from the file; `${node:ID.file:answer_FIELD.md}` reads the file. The step of the agent names each file, its size and its checksum. A text that looks like a reference (`${var.x}`) stays text in the document; it is never replaced.

## Related

[Agent tools](agent-tools.md) · [What a tool call leaves in the run](agent-tools-calls.md) · [Passing data between nodes](passing-data.md) · [Catching a lazy agent](lazy-agent.md)
