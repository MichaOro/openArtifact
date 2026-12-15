---
id: actions-inputs-outputs
title: Inputs and outputs of an action
summary: How an action definition declares inputs on its Trigger and outputs on its Output, how the action in a stage gives the inputs their values, what types and limits apply, and how a later action reads what an earlier one handed back.
order: 740
since: 0.1.0
tags: [inputs, outputs, input, trigger, output, mapping, contract, data]
---

# Inputs and outputs of an action

A definition may say what it needs and what it gives. Both are optional: a definition that declares nothing reads the card and the run as before. Declaring them has a use: the definition does not depend on the pipeline around it, and every pipeline that uses it fills the same named slots. [Variables and references](variables-and-references.md) shows the basic use of an input. This page goes through the whole contract.

## Inputs

Open the window of the **Trigger** and use the tab **Inputs**. Each input is a row:

| Column | Meaning |
|--------|---------|
| **Name** | Letters of either case, digits and `_`, starting with a letter or `_`, at most 32 characters (`who`, `itCount`). A name may appear once. |
| **Type** | **Text**, **Number**, **True or false**, **Choice** or **List of texts**. |
| **Required** | If it is on, the action fails when the pipeline gives no value and the input has no default. |
| **Description** | Optional, at most 300 characters. |
| **Default** | Optional. It is used when the pipeline gives nothing. |

A definition has at most 30 inputs. A **Choice** needs 2 to 20 values of at most 60 characters each, and the value must be one of them.

Inside the definition a node reads an input as `${input.NAME}`. An optional input that has neither a value nor a default is empty. An optional input whose mapping reads a node that has not run yet (a loop that goes back to a node before it, in its first round) takes its default, or is empty; a required one fails, unless it has a default: then it takes the default, as it does when it is not mapped.

### How the pipeline gives values

The action in a stage shows one row for every input under **Inputs**. A row takes a text, a card field such as `${card.title}`, or something an earlier action handed back. A row left empty uses the default. A value is read as the type of the input:

| Type | The text must be | Stored as |
|------|------------------|-----------|
| Text | anything, up to 100,000 characters by default (the content length) | the text |
| Number | a whole or decimal number | a number |
| True or false | `true` or `false`, in any case | a boolean |
| Choice | one of the values | the text |
| List of texts | a JSON list of texts, or one text per line; at most 50 entries | a list |

All inputs of one call together may hold at most 8 MiB (the operator can change it). An input the definition no longer declares is ignored when the action runs; the check before publishing warns about it.

## Outputs

Open the window of the **Output** and use the field **Outputs**. Each output has a **Name** (the same rule as for inputs), a **Type** (the same list but without **Choice**) and a **Value**: a text with `${...}` references, for example `${(Say).data.msg}` or `${input.n}`. The values are worked out when the action ends at **On Pass**, read as their type, and become the **data** of the action: what a later node reads as `data.NAME`. An action that ends at **On Fail** hands back nothing.

An action hands back its outputs and nothing else. The comments, the card changes and the files that its nodes made were done by those nodes while the action ran; they are not part of what the action hands back.

### Reading the outputs in the next action

The next action maps the outputs to its own inputs. In the row of its input you pick the earlier action from the list the editor offers, and the row then holds `${node:Greet.data.greeting}`. The **Mapping** tab of the pipeline editor does the same with a drag and a picker, and draws the references as lines ([The Mapping tab](graph-editor-mapping.md#in-a-pipeline)). `Greet` is the name of the action as the stage shows it. If the same definition is used twice in one pipeline the two actions are told apart by a number after the name (a space, a hash sign and the number), and each has its own outputs. Inside the second definition a node reads the value as `${input.NAME}`.

### Example: two actions in a row

The definition **Greet** has the inputs `who` (Text, required) and `n` (Number, default `3`), and the outputs `greeting` (Text, `${(Say).data.msg}`) and `count` (Number, `${input.n}`):

```text example=greet
Trigger.out -> Say.in
Say.pass -> Output.pass
```

```text setting=greet.Say.fields
msg = Hi ${input.who}
```

The definition **Show** has the inputs `text` (Text) and `count` (Number) and one node **Use**:

```text example=show
Trigger.out -> Use.in
Use.pass -> Output.pass
```

```text setting=show.Use.fields
line = ${input.text} / ${input.count}
```

In stage 1 the action runs **Greet** with the row **who** set to `${card.title}`; `n` stays empty. In stage 2 the action runs **Show** with the row **text** set to `${node:Greet.data.greeting}` and the row **count** set to `${node:Greet.data.count}`. For a card with the title `Item`, the step **Use** shows:

```text expected=show step=Use
{"line":"Hi Item / 3"}
```

The `3` came from the default of `n`, through the output `count`, through the row, into the second definition.

An action that declares no outputs leaves nothing to read, whatever its nodes made: a definition with inputs only has no `data`, and one that declares nothing leaves no result at all. The lists of the editor offer no value of it, and the Mapping tab says where to declare outputs (the **Output** node) when you start a mapping from it. A reference typed by hand is marked as not fitting: "declares no output NAME. Its outputs: ..." for a definition that declares others, "declares no outputs, so it has no value NAME to read" for one that declares inputs only, and "declares no inputs and no outputs, so it leaves no result to read" for one that declares neither.

## Long outputs

A value that is a text or a list may be long. The run keeps all outputs together as long as they fit 16 KiB. Above that the longest texts and lists are taken out of the data and left in a file of the action: `output_NAME.md` for a text, `output_NAME.json` for a list (since 0.6.0). The output then holds `{"spilled_to_file": "output_NAME.md", "characters": 20000}`, and the data of the action also lists the files. A node that reads a text output as a value gets the whole text from the file. Nothing is cut: the file has the whole text.

## What changes when you edit the contract

The pipelines see the inputs and outputs of the version that runs, that is the published one ([Versions](actions-versions.md)). A new input appears in the stages when you publish, not when you add it. The check before publishing warns when a stage gives a value to an input that the new version no longer declares, when a stage has no value for a new required input, and when outputs disappear that a pipeline may read.

A guard action is filled where its guard is attached ([The guard editor](guards-editor.md)). Publishing it with other inputs warns in the same words about each such place: `Guard 'Logic health' at node 'Summarise' of action 'Analyze' has no value for the new required input 'rounds'`.

Related pages: [Actions and action definitions](actions.md), [The action editor](actions-editor.md), [Typical mistakes and limits](actions-mistakes.md).
