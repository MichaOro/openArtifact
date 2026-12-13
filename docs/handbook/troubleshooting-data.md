---
id: troubleshooting-data
title: A value is empty, wrong or missing
summary: What to do when a reference fails or gives an empty or wrong value, when JSON arrives as text, when a text is cut or a file is missing, with the causes in order and the page that has the cure.
order: 2440
since: 0.1.0
tags: [troubleshooting, reference, variable, json, text, truncated, file, data, output]
---

# A value is empty, wrong or missing

A node reads what an earlier node made, through a reference such as `${var.who}` or `${(Fill).output}` ([Variables and references](variables-and-references.md)). When the value is not what you expected, there are two cases that look alike and are not: the node **failed** and says so, or the node **passed** and the value is not the one you meant. Look at the step first ([Diagnosing a problem](troubleshooting-diagnose.md)).

## A reference fails

The step has the mark **Failed** and a reason that starts with the setting and the reference: `Field 'a': ${var.token}: variable 'token' is not set`. The reference that cannot be filled in is named; the words after the last colon say why.

| The reason says | Look at | Page |
|-----------------|---------|------|
| `variable 'NAME' is not set` | The name of the variable (the case counts) and whether a node that **passed** set it before this node | [Variables](expressions-variables.md) |
| `the artifact has no field "NAME"` | The field of the card, and the list of fields the message gives | [Comments and card fields](passing-data-card.md) |
| `no node is named "NAME"` | The name of the node; pick it from the list the editor offers after `${` | [Writing references in the editor](expressions-editor.md) |
| `node "NAME" has not run yet` | The node runs **after** this one: move it | [The way through a pipeline](pipelines-order.md) |
| `there is no input 'NAME' here` | The inputs the action declares on its Trigger | [Inputs and outputs of an action](actions-inputs-outputs.md) |
| `the variable 'NAME' has no 'KEY'` or `the data of node "NAME" has no 'KEY'` | The value in the step that made it: the key may be spelled differently, the list counts from 0, or the value was too large and went to a file (below) | [Errors of references and their cures](expressions-errors.md) |

The fastest way to see the cause is the register **Context** of the execution: it holds the variables and results the run had when it ended ([Following a failure](execution-trace-find.md)).

## A value is empty, but nothing failed

An empty value without a failure has these causes, in order:

1. **The earlier node made an empty text.** A card field that is defined but empty is the empty text (a field that does not exist fails instead). Look at the output of the node that made it.
2. **The reference reads the wrong part.** A node leaves an **output** (a text) and **data** (values). `${(Make).output}` is the text; `${(Make).data.count}` is a value. A node that only hands numbers on has little output ([Output text and data](passing-data-text.md)).
3. **The reference is not a reference.** A `${...}` that does not start with one of the words (`${card/title}`, `${HOME}`) is plain text and stays as written. The separator is a dot ([The syntax of a reference](expressions-syntax.md)).
4. **The node was skipped in a dry run.** A node that writes leaves no result there ([Repeat it with a dry run](troubleshooting-diagnose.md)).
5. **A Code node read a reference.** In the field **Code** a `${...}` is not filled in. The script reads the run through `context` ([The run context](expressions-context.md)).

## JSON arrives as text

A reference always makes **text**. A number is the text `2`, a list is a compact JSON text. Data keeps its types only for a script. So:

| What you see | Cause | Cure |
|--------------|-------|------|
| `${var.owner.name}` fails with `the variable 'owner' has no 'name'` | The variable is a text. The row of Edit Fields has no type **JSON**. | Give the row the type `json` ([Edit Fields in three modes](edit-fields.md)). |
| `${(Fetch).output.user}` does not work | The output of a node is a text, even when it looks like JSON. A path works on data, not on a text. | Turn the text into data with a Code node (`json.loads`) and hand it on as `data`, or read it with a `json` row ([Output text and data](passing-data-text.md)). |
| The body of an HTTP answer is not data | The HTTP node keeps the body as its output. It does not parse it. | Parse it in a Code node or a `json` row ([Carry one JSON object through several nodes](recipes-json-between-nodes.md)). |
| A comparison in an If node gives the wrong answer for numbers | `5` is a number under **Number** and a text under **String**. | Choose the condition type that matches the data ([Conditions in detail](execution-nodes-conditions.md)). |
| `The JSON is not valid (line 2, column 14): Expecting value` | The field **JSON** of an Edit Fields node has a mistake. The editor shows the line and the column. | Correct it. |

## A value is cut

The application never cuts quietly: it cuts with a mark, moves the content to a file, or fails with a message that names the limit ([Sizes and limits of data](passing-data-limits.md)).

| What you see | Cause | Cure |
|--------------|-------|------|
| The text ends with `[output truncated]` | The text comes from the context a Code node reads (`context["nodes"]`, 4 KiB), from a node that cuts its own output, or the step passed its limit (the size of a value kept whole, 960 Ki characters by default, or your lower **Longest stored output of a step**). A reference to an output is the whole output. | Read the output through a reference in a setting, not through `context["nodes"]` ([Files](passing-data-files.md) for a file). |
| The text ends with `[response truncated]` and `data.truncated` is `true` | The answer of an HTTP request was larger than the size limit of the instance (1 MiB by default). | Ask for less; the operator can raise the limit ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)). |
| `the variables would exceed the limit of 32 KiB` | All variables of a run are over 32 KiB. | Keep long text in a file. An Edit Fields node in the JSON or Markdown mode does that by itself and adds a note. |
| `The result of the script does not fit: 'data' is longer than 1048576 characters as JSON: put long text in a file or in 'output'` | The `data` of a Code node is too long. | Put the long part in `output` or in a file. |
| `the data of node "Make" has no 'doc'` after a large Edit Fields node | The content did not fit even as markers (more than 100 values in the JSON mode, or the variables of the run were already full), so it became the file `json.json` or `text.md` and no variable was set. A value that is only long keeps its variable ([Edit Fields in three modes](edit-fields.md)). | Read it as `${node:Make.file:json.json}`, or make fewer values. |
| An agent answer is a file | A text that does not fit the answer the run keeps becomes `answer_NAME.md`. | Read `${node:NAME.file:answer_NAME.md}` ([The answer of an agent](agents-answer.md)). |

## A file is missing

A file that a node hands over is read by name. These messages say which part is wrong ([Files](passing-data-files.md)):

| Message | Cause and cure |
|---------|----------------|
| `node "Writer" returned no file "hello.txt": it has none in this execution` | The node made no file of that name, or has not run. The message lists the names it did return. |
| `node "Read" returned no file "x" (it returned: ...). Hand over under a fixed name with 'Hand over as' (Workbench Read)` | Set **Hand over as** on the Read node and read that name. |

A file lasts until the execution ends; a later execution does not see it. The limits are 50 files and 1 MiB each for a node, 5 MiB together, and 50 MiB for an execution; beyond them the node fails.

## Related pages

- [Passing data between nodes](passing-data.md): the chapter.
- [Index of messages](troubleshooting-messages.md).
