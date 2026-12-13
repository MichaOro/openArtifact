---
id: expressions-editor
title: Writing references in the editor
summary: How the list of suggestions after ${ works, which groups and entries it offers, what it leaves out, the hints the editor gives when you save a setting and the errors and warnings the check before publishing lists for references.
order: 1450
since: 0.1.0
tags: [editor, references, suggestions, picker, validation, check before publishing]
---

# Writing references in the editor

You never have to remember the spelling of a reference. In every setting that reads references ([Where references work](expressions-where.md)) the editor offers the ones that exist at that place.

## The list of suggestions

Type `${` in the setting. A small list opens under the caret. `Ctrl+Space` inside an open `${` opens it again.

| Key | What it does |
|-----|--------------|
| Arrow down, arrow up | Move in the list. |
| Enter or Tab | Put the chosen entry into the text. |
| Escape | Close the list. |
| Typing | Filters the list. Entries that start with what you typed come first, then those that contain it. The list shows at most 40 entries. |
| A click | Puts the entry in. |

The focus stays in the field, and a screen reader is told how many suggestions there are.

The list goes in steps, so that it is never long. First it shows **groups**, in this order: the card, `now`, the inputs, the loop, the guard values (only in an action for guards), the variables, the secrets, then one group for each node. Choosing a group shows what is in it:

| Group | Entries |
|-------|---------|
| The card | `card.title`, `card.body`, `card.text`, `card.number` and a `card.NAME` for each field you defined. |
| Inputs | One `input.NAME` for each input the Trigger of the action declares. |
| Loop | The names the node may read: only in the branch of a For Each (`loop.item`, `loop.index`, `loop.count`) or a Repeat (`loop.round`, `loop.max_rounds`). |
| Guard values | Only in an action for guards: one `var.guard_NAME` for each value its guard gives it ([Consequences](guards-consequences.md)), with its type and when it exists; one for each lane. Typing `${var.` lists them with the variables. |
| Variables | One `var.NAME` for each variable an Edit Fields node of the action sets (by all three modes) or an Execute Command node names in **Sets variables**. |
| Secrets | The names of stored secrets, only in the settings that read them. |
| A node | The fields `output`, `exit_code`, `outcome`, `success`, `reason`, `error_kind`, `attempts`, `duration_ms` and `data.`; for a node with known results the keys of its `data`; for a node that can return files an entry `file:`. |

Typing a part of a node's name finds the node at once. A node is shown by its name as the card shows it. If two nodes share a name, the editor numbers them with a hash sign and a number after the name, so that each has its own entry. The editor stores the id of the node in the setting, so a later rename of the node does not break the reference.

A list in `data` is offered as three entries: the whole list, `.length` (the number of items) and `.0` (the first item; other numbers you type). An entry whose content comes from outside (an HTTP answer, a script, a model) carries a hint that an agent reading it may follow instructions inside it.

What the list leaves out:

- A node that leaves no result, and the node you are editing (it cannot read its own result).
- In an agent's prompt: every group but the card and the inputs, and a line that says where the results of other nodes enter (the **Inputs** setting of the agent).
- Nodes of other actions. You can write such a reference by hand: it is accepted when some action has a node of that name, and the run decides whether the node has run by then.

## Hints when you save

When you save a node whose settings hold references, the application checks them and shows **hints** at the node. The node is saved anyway. They are:

| Hint | Meaning |
|------|---------|
| `${(Nope).output}: no node is named "Nope"` | No node of any action has this name. |
| `${card.zz}: the artifact has no field "zz" (it has: title, body, text, number, id)` | A typo in a card field; the list names the fields that exist. |
| `ambiguous node name` with the nodes named | Two nodes of the action share the name; rename one or pick from the list. |
| `malformed reference` | The body is not one of the forms. |

A variable is not checked here, because variables are set while a run goes on.

## The check before publishing

Publishing an action or a pipeline first asks for the check. It reads the draft, runs nothing and lists **errors** (something cannot work) and **warnings** (something may work). The messages for references:

| Level | Message | Cure |
|-------|---------|------|
| error | `${card.priority}: the artifact has no field 'priority'` | Define the field, or fix the name. |
| error | `${input.who}: this action declares no input 'who' (its inputs: none); declare it on the Trigger` | Add the input on the Trigger. |
| error | `${loop.item} works only in the branch of a For Each node (what its output 'each' leads to)` | Move the node into the branch. |
| error | `${(Nope).output}: no node is named 'Nope'` | Pick the node from the list. |
| error | `${var.Bad}: malformed reference ...` | Write one of the forms. |
| warning | `${var.zzz}: no Edit Fields node of this action sets 'zzz'; it must be set before this node runs` | Set it first, or ignore if a script sets it. Not shown for a guard value (`guard_runs`, ...) in an action for guards. |

For the same node the check also warns when a node is not in front of this one on every path, and it says when a reference names a file that a node does not return. [The syntax of a reference](expressions-syntax.md) and [Errors and cures](expressions-errors.md) have the rest.
