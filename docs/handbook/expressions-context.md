---
id: expressions-context
title: The run context
summary: What the application keeps for a run (the card, the variables, the results of the nodes, the inputs of an action and the loop), which keys exist, what a Code node sees of it, how long each part lives and how large it may be.
order: 1430
since: 0.1.0
tags: [run context, context, card, vars, nodes, inputs, loop, limits, code node]
---

# The run context

Every reference reads from one place, the **run context**. It belongs to one **execution**, one start of a card, and it is empty again when the next start begins. This page lists exactly what it holds. A node does not have to know the context: a reference such as `${var.limit}` reads one key of it. Only a Code node or an Execute Command node can see the whole of it, as the file `context.json` or the dictionary `context`.

## The keys

| Key | What it holds | Exists |
|-----|---------------|--------|
| `card` | The card the run belongs to, read again before each node: `id`, `number`, `title`, `body` and every field you defined, by its name. The reference `${card.text}` is made from these. | Always. |
| `vars` | The variables, name to value. | Always, empty at the start. |
| `nodes` | The result of every node that has run, by the name of the node with every character other than letters, digits, `_` and `-` replaced by `_`. | Always, empty at the start. |
| `inputs` | The inputs of the action that is running, name to value. | Only inside an action whose Trigger declares inputs. |
| `loop` | One entry for each loop the run is inside of, the inner one last. | Only inside the branch of a For Each or a Repeat. |

That is all. There is no key for the id of the run or of the execution, for the stage, the pipeline or the user, and no reference reads them: the history of the execution shows them. The time is not stored either: `${now}` reads the clock each time ([Where references work and when](expressions-where.md)).

### The result of one node

Each entry of `nodes` has these keys:

| Key | Value |
|-----|-------|
| `name`, `kind`, `id` | The name of the node as the editor shows it, its kind (`set`, `script`, `http` and so on) and its id. |
| `outcome`, `success` | `pass` or `fail`, and `true` or `false`. |
| `port` | The output port the run left the node by (`pass`, `fail`, `each` and so on). |
| `output` | The text of the node, cut to 4 KiB here and in the file a Code node reads; a reference `${(NAME).output}` is the whole text. |
| `data` | The values the node hands over, or `null`. |
| `exit_code`, `reason`, `error_kind` | The exit code of a command, why the node failed or noted something, and a keyword for the kind of failure (the empty text after a success). |
| `attempts`, `duration_ms`, `at` | How many tries, how long, and when the result was recorded. |
| `truncated` | `true` only if the output was cut. |

A node that runs again (in a loop, or after a retry) replaces its entry: the context keeps the latest result. Two nodes with the same name keep both: the second one is stored under its name, a `~` and the first 8 characters of its id.

A node that **cannot** have a result has no entry: a Trigger, a stage, an Output, a Complete and the nodes an agent uses as tools. An action or a pipeline placed in a stage has a result of its own only when its definition declares inputs or outputs; the result then holds the outputs as `data` ([Inputs and outputs of an action](actions-inputs-outputs.md)). A reference to a node without a result fails, and the check before publishing says that the node leaves no result to read.

## What a script sees

A Code node reads the dictionary `context`; an Execute Command node reads the same text in the file `context.json`. It is a copy: changing it changes nothing in the run. It holds no secrets. This script prints the keys and the names of the nodes and the variables the run has at that moment:

```python example=peek app
print("keys:", sorted(context))
print("card:", sorted(context["card"]))
print("vars:", sorted(context["vars"]))
print("nodes:", sorted(context["nodes"]))
print("entry:", sorted(context["nodes"]["Fill"]))
```

Build `Trigger -> Fill -> Peek -> Output`. **Fill** is an Edit Fields node, **Peek** a Code node with the script above:

```text example=peek-run
Trigger.out -> Fill.in
Fill.pass -> Peek.in
Peek.pass -> Output.pass
```

```text setting=peek-run.Fill.fields
limit = 3
```

For a card without fields of its own, the step **Peek** shows:

```text expected=peek-run step=Peek
keys: ['card', 'nodes', 'vars']
card: ['body', 'id', 'number', 'title']
vars: ['limit']
nodes: ['Fill']
entry: ['at', 'attempts', 'data', 'duration_ms', 'error_kind', 'exit_code', 'id', 'kind', 'name', 'outcome', 'output', 'port', 'reason', 'success']
```

The variable `limit` has the type it was given (a number when the row says so, see [Variables](expressions-variables.md)); a script reads it as it is, not as the text a reference would make of it.

### Inside an action with inputs, and inside a loop

The keys `inputs` and `loop` appear only where they apply. The action `Greet` declares the input `who` (text, required) on its Trigger and has a Code node **Peek**:

```python example=peek-inputs app
print("keys:", sorted(context))
print("inputs:", context["inputs"])
```

```text example=inputs-run
Trigger.out -> Peek.in
Peek.pass -> Output.pass
```

The action in the stage gives `who` the value `${card.title}`. The step shows:

```text expected=inputs-run step=Peek
keys: ['card', 'inputs', 'nodes', 'vars']
inputs: {'who': 'Item'}
```

Inside the branch of a For Each, `context["loop"]` is a list with one entry for the loop; the entry has the keys `kind`, `node_id`, `index`, `count` and `item`. For a Repeat the entry has `kind`, `node_id`, `round` and `max_rounds` instead. The script below runs in a For Each:

```python example=peek-loop app
frame = context["loop"][0]
print("keys:", sorted(frame))
print(frame["kind"], frame["index"], "of", frame["count"], frame["item"])
```

```text example=loop-run
Trigger.out -> Names.in
Names.pass -> Each.in
Each.each -> Peek.in
Peek.pass -> Each.next
Each.done -> Output.pass
```

```text setting=loop-run.Names.source
["Anna", "Ben"]
```

```text setting=loop-run.Each.list
${node:Names.data.items}
```

After the last item the step **Peek** shows the last visit:

```text expected=loop-run step=Peek
keys: ['count', 'index', 'item', 'kind', 'node_id']
each 2 of 2 Ben
```

## How long each part lives

| Part | Lives |
|------|-------|
| `card` | The whole execution. It is a copy that is read again from the card before each node, so a node sees the card as it is when it starts. |
| `vars` | The whole execution: the later actions and the later stages of the pipeline see them. Nothing is kept for the next start. |
| `nodes` | The whole execution, across actions and stages, as long as the size limit allows. |
| `inputs` | The one action that was given them. The next action sees its own inputs, or none. |
| `loop` | The branch of the loop. It is gone where the loop ends and where an action definition ends. |

The pages [Passing data between nodes](passing-data.md) and [Inputs and outputs of an action](actions-inputs-outputs.md) say what this means for building actions that do not depend on each other.

## Sizes

The context is kept in one piece, so every part has a limit. A limit that is reached is an error or a cut with a mark, never a silent loss, except where the table says the oldest result is dropped.

| What | Limit | When it is reached |
|------|-------|--------------------|
| The card (title, body, fields) | 2 MiB | The run is not started: `The artifact is too large to run`. A body of 100,000 characters, the default content length, takes at most 400,000 bytes, and the limit grows with a raised content length (twenty bytes a character), so every artifact you can save runs. |
| The output of one node in the context | 4 KiB | The text is cut and ends with `[output truncated]`. A reference to `.output` and the step in the history have all of it (up to the limit of the node). |
| All variables together | 32 KiB | The node that sets them fails: `the variables would exceed the limit of 32 KiB`. |
| Variables one node sets | 100 | The node fails (Edit Fields in the JSON mode leaves the content in the file `json.json` instead). A value that is too long for the 32 KiB is no case of it: it is kept in a file and the variable is still the whole value. |
| Nesting of a variable | 3 levels | The node fails and names the variable. |
| The inputs of the action that runs | 8 MiB together | The action does not start. |
| The context as a whole | 64 KiB, card and inputs not counted | The oldest results lose their output first, then their data, then the whole entry. The newest result and the variables stay. |

A result that has lost its output in the context reads `[output removed: the context is limited]` there (in `context["nodes"]` of a Code node); a reference to its `.output` still reads the whole text, as long as the run holds it (up to 1 MiB of such outputs for the whole run, the oldest are let go first and then read as the cut text). Keep what a Code node needs in a variable or a file. [Limits for data](passing-data-limits.md) lists the limits of the ways data travels.

## Related pages

[The syntax of a reference](expressions-syntax.md), [Variables](expressions-variables.md), [The Code node](code-node.md).
