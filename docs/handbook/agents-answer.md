---
id: agents-answer
title: The answer of an agent
summary: What an Agent node leaves (the answer as text, the data), how to get a checked answer with fields instead of text, what happens to a long answer or a long field, and why an agent cannot ask a person.
order: 1130
since: 0.1.0
tags: [agent, answer, output, answer format, fields, structured, data, long answer, spill]
---

# The answer of an agent

An agent ends when the model gives a final answer. What the Agent node leaves for later nodes depends on whether the agent has an **answer format**. Without one the answer is free text. With one it is a checked document with named fields, which is the better choice whenever a later node has to decide something from it.

## Free text

The final text of the model is the **output** of the node: `${(Ask).output}` in a later node. A reference reads the **whole** answer, short or long (up to what the step keeps, the size of a value kept whole: 960 Ki characters by default). The answer is also the file `output.md` of the node, to hand over to the Workbench ([Agents and prompts](agents-and-prompts.md), section "The answer as a file: handing a report over to the Workbench").

The **data** of the node are always there: `model`, `provider`, `usage` (the tokens), `finish_reason`, `iterations`, `max_iterations`, `limit_reached`, `attempts`, `agent_id`, `agent_version`; and `tools` when tools were attached. A later node reads one as `${(Ask).data.model}`.

An answer cut by the token limit of the model (`finish_reason` `length`) still passes, with the note `the model stopped at its token limit, the answer may be incomplete`. A text a later node must parse (a yes, a number, a list) is better asked for with an answer format.

## An answer format

An **answer format** is a flat list of fields: a name, a type, whether it is required and a description the model reads. The types are **Text**, **Number**, **True or false**, **Choice** (with its allowed values) and **List of texts**. At most 30 fields, none inside another. It is the editor of the Hand Over Tool, and you set it:

- in the agent, on the tab **Prompts**, under the prompts (**Answer format**), or
- in one node, as the setting **Answer format**; an empty list on the node switches the agent's format off for that node.

With a format the model does not write its answer as text. It **gives it by calling a tool**, `report_result`, whose parameters are exactly your fields. The server checks the call:

1. A call that fits is the answer and ends the loop. No request follows it.
2. A call that does not fit (a required field missing, a wrong type, a value that is not one of the choices, a field that is not in the list) comes back to the model with **everything** that is wrong, and the model may **correct it once**. A list field that comes as one text is not a wrong type: a JSON list (`["a", "b"]`) or one entry per line is read as the list.
3. A second call that does not fit fails the node. So does a model that answers in text twice.

The other tools of the agent stay available: it may look things up first and report when it has the answer.

### Example: a verdict

The agent **Judge** has the user prompt `Judge the text of the card and report your verdict.` and the answer format:

```json setting=agents-answer.Judge.answer_format
[{"name": "passed", "type": "boolean", "required": true}, {"name": "verdict", "type": "choice", "required": true, "choices": ["ship", "fix"]}, {"name": "reasons", "type": "list"}]
```

In the editor these are three rows: `passed` of the type **True or false**, required; `verdict`, a **Choice** of `ship` and `fix`, required; `reasons`, a **List of texts**. The action is Trigger, **Judge**, an Edit Fields node **Use**, Output; **Use** sets one variable:

```text setting=agents-answer.Use.fields
line = ${(Judge).data.verdict}: ${(Judge).data.passed}
```

The model reports `{"passed": true, "verdict": "ship", "reasons": ["clear", "short"]}`. The fields are the **data** of the node, and the **output** is the same document as readable JSON:

```json expected-data=answer-fields step=Judge
{"passed": true, "reasons": ["clear", "short"], "verdict": "ship"}
```

```text expected=answer-output step=Judge
{
  "passed": true,
  "verdict": "ship",
  "reasons": [
    "clear",
    "short"
  ]
}
```

and the variable of **Use** is:

```text expected=answer-line
ship: true
```

An If or Switch node can test `${(Judge).data.passed}` directly. The data also say how it went: `repaired` is `true` when the model needed its one correction, `answer_calls` is the number of calls it made.

### The messages of a refused answer

The model reads the first refusal as a tool answer:

```text expected=answer-refusal
Error: the answer was not accepted: 'passed' must be true or false; 'verdict' is required. Call report_result again with a corrected answer (this is your only repair).
```

When the second call fails too, the node fails with the error kind `result_invalid`:

```text expected=err-result-invalid
The answer did not fit the answer format, also after one correction: 'passed' must be true or false; 'verdict' is required
```

When the model answers in text although a format is set (it is reminded once), the error kind is `result_missing`:

```text expected=err-result-missing
The agent did not report a result: it answered in text although its answer format asks for the tool report_result
```

**Cures.** A model that does not call tools well cannot give a structured answer: choose a stronger one. Say in the prompt what each field means, or put it into the **description** of the field. Keep the list short, and use **Choice** for what is one of a few words.

### Rules of the format

- A field may not be named like the data the node leaves anyway: `agent_id`, `agent_version`, `provider`, `model`, `usage`, `finish_reason`, `attempts`, `status`, `iterations`, `max_iterations`, `limit_reached`, `fallback`, `fallback_used`, `tools`, `repaired` and `answer_calls`.
- What the model reports is text from outside: it is stored and pasted as it is, never read for references, never executed.
- A **model without tool calling** cannot give a structured answer.

## A long field is a file

This part is new in 0.6.0. A text field, or an entry of a list, may have up to the **content length** (100,000 characters by default, [Numeric limits](references-limits.md)). The whole document must fit what the run context keeps (16 KiB). A document that is larger is not refused: its longest texts become **files of the node**, named `answer_NAME.md` (a list, `answer_NAME.json`). The field in the data says so:

```json expected-data=answer-spill step=Ask
{"characters": 30000, "spilled_to_file": "answer_summary.md"}
```

The step passes with a note that names the file:

```text expected=note-spill step=Ask
Note: a text does not fit the answer the run keeps, so it is the file answer_summary.md (${node:Ask.file:answer_summary.md}) of this node and the field names the file; the answer is also the file output.md of this node, to hand over as ${node:Ask.file:output.md}
```

A later node reads the whole text as `${node:Ask.file:answer_summary.md}`. Reading `${(Ask).data.summary}` of a field that went to a file gives the same whole text; if the file cannot be read, the reading fails and says so, so that the marker never passes for the text. A text of more than 100,000 characters is refused like any other mistake of a field: `'summary' is longer than 100000 characters`.

**The output is whole in every case.** `${(Ask).output}` (and the file `output.md`) is the text of the whole document, and a field that went to a file is written **with its text** there (a list as a list), not as the marker. So a later agent or a judge that reads `${(Ask).output}` gets the whole answer, whatever the size of a field, and nobody has to choose between `.output`, `.data.summary` and the file by size. The data of the node and the files `answer_NAME.md` stay as they are; the output, being long, is also the file `output.md`, listed after them. Beyond the 256 Ki characters the step keeps, the output ends with the mark of a cut text (the files hold the whole text).

## An agent cannot ask a person

An agent has no way to stop and wait for a person. The loop runs to its answer or to a limit; it has no "ask the user" among its abilities, and no approval step before a tool call.

What you can do is make the question the **answer**: let the agent report a field such as `question` through an answer format, and add an **Artifact** node after it with the operation **Ask the user** (or **Ask yes or no**), whose text is `${(Ask).data.question}` ([The Artifact node](node-artifact.md)). The question stands on the card; Both operations end the run, and the answer on the card starts a new one that goes on after the node.

## Related pages

- [The Agent node](node-agent.md), [The loop of an agent](agents-loop.md).
- [Catching a lazy agent](lazy-agent.md): checking that an answer was worked out.
