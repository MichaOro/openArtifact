---
id: node-artifact-cards
title: "Artifact node: create, change, archive and delete cards"
summary: Create a card, change this card or another one in one go, archive it or delete the card of the run from a pipeline, with the list of changes, the refusals and the messages.
order: 925
since: 0.1.0
tags: [artifact, create, update, archive, delete, lane, state, labels, parent, fields, data nodes]
---

# Artifact node: create, change, archive and delete cards

A node made now chooses an **Operator** first, see [The Artifact node: Operator and Resource](node-artifact-operations.md); this page is about the older operations. With the setting **Resource** set to `Artifact`, the [Artifact node](node-artifact.md) works on cards instead of comments. The operations are **Create** (`Create artifact`), **Update** (`Update artifact`), **Archive** (`Archive artifact`) and **Delete** (`Delete artifact`). A card is called an artifact in the editor; this page says card where it means the thing on the board.

Use it when a run should move a card to a lane, set its state, add a label, set a field, make a follow-up card or tidy up. Do not use it to write messages (that is the resource **Comment**), and do not use it for work an agent should decide on its own: an agent can use the tools of the board instead (see [Agents and prompts](agents-and-prompts.md)).

## Settings, ports and result

The settings table is on [the page of the comments](node-artifact.md); the settings of this page are **Resource**, **Operation**, **Artifact** (the target), **Card number**, **Changes** and **Allow deleting**. The ports are **Input**, **On Pass** and, with **If the node fails** set to **Error output**, **On Fail**.

| **Operation** | What it does | Output | Data |
|---------------|--------------|--------|------|
| **Create** | Makes a card from the list of changes. The list must contain **Set title**. | `Created #<number> <title>` | `number`, `title`, `url`, `lane`, `visit` |
| **Update** | Applies the list of changes to this card or to another card, checked first and done together. | `Updated #<number> <title>` | `number`, `title`, `url`, `lane` |
| **Archive** | Archives this card or another card. | `Archived #<number> <title>` | the same |
| **Delete** | Deletes the card of this run. | `Deleted when the run ends: #<number> <title>` | the same |

`number` is the number of the card, `url` its address (`/?artifact=NUMBER` after the address of your instance) and `lane` the **name** of its lane. A later node reads the number as `${(NAME).data.number}`. When a change gives a warning, the output ends with it in brackets.

## The list of changes

**Changes** is a list of at most 40 rows, each one change. Everything is checked first: one value that does not fit changes nothing. Values may hold `${node...}`, `${var...}` and `${card...}`; what they name (a lane, a state, a label) is looked up when the node runs, by its name (not case-sensitive).

| Change | Value | Notes |
|--------|-------|-------|
| **Set title** (`title`) | One line, up to 2000 characters | Needed to create a card. |
| **Set text** (`body`) | Markdown, up to the content length (100,000 characters by default) | Empty clears the text. |
| **Move to lane** (`lane`) | The name of a lane | The card goes to the top of the lane. |
| **Set state** (`state`) | The name of a state | |
| **Add label** (`add_label`) | The name of a label | Many allowed; the others stay. The label must exist. |
| **Remove label** (`remove_label`) | The name of a label | Not on Create. A label the card does not carry is no error. |
| **Set parent** (`parent`) | The number of the parent card | `42` or `${(Make).data.number}`. |
| **Remove parent** (`no_parent`) | none | Not on Create. Not together with **Set parent**. |
| **Set pipeline** (`pipeline`) | The name of a pipeline | Where the card starts next time, at its first stage and action. A run never changes where it is. |
| **Set stage** (`stage`), **Set action** (`action`) | A stage, an action of the stage | Need **Set pipeline** in the list; an action needs a stage. |
| **Set field** (`field`) | The name of a field and its value | Many allowed. Empty clears it. The field must exist; the value is read as what the field holds. |
| **Pin** (`pin`) | none | Pins at the top of its lane. |
| **Unpin** (`unpin`) | none | Not on Create; not together with Pin. |
| **Archive** (`archive`) | none | Not on Create. Archives after the other changes. |

A value is one line, except the text. A label cannot be added and removed in one list, and a field can be set once per list.

## Another card

**Update** and **Archive** have the setting **Artifact**: `This artifact` (the card of the run) or `Another artifact`. For another card, **Card number** is the number (`42`) or a reference such as `${(Make).data.number}`. **Delete** has no target: it is always the card of the run, and it works only with **Allow deleting** on. There is no bin: the card is gone with its history. It is deleted when the run ends, not at the node; every later operation of the run on that card fails.

A run may change its own card although the card is locked for everyone else. A card another run is working on is refused: `The artifact is being processed`.

## Example: make a card, change it, archive it

```text example=art-cards
Trigger.out -> Make.in
Make.pass -> Edit.in
Edit.pass -> Tidy.in
Tidy.pass -> Output.pass
```

**Make** is an Artifact node with the resource `Artifact`, the operation **Create** and these changes:

| Change | Value |
|--------|-------|
| **Set title** | `Follow-up for ${card.title}` |
| **Set text** | `Check the numbers` |

**Edit** has the operation **Update**, the target `Another artifact`, **Card number** `${(Make).data.number}` and the changes **Set text** `Numbers checked` and **Pin**. **Tidy** has the operation **Archive**, the target `Another artifact` and the same card number. For a card titled `Item` the steps show:

```text expected=art-cards step=Make match=true
Created #\d+ Follow-up for Item
```

```text expected=art-cards step=Edit match=true
Updated #\d+ Follow-up for Item
```

```text expected=art-cards step=Tidy match=true
Archived #\d+ Follow-up for Item
```

The new card has the text `Numbers checked`, is pinned and is archived.

## Example: move the card of the run

```text example=art-own
Trigger.out -> Move.in
Move.pass -> Output.pass
```

**Move** has the operation **Update** and the target `This artifact`, with the changes **Set title** `Renamed by the run` and **Move to lane** `Done`. The step shows `Updated #<number> Renamed by the run` and `data.lane` is `Done`.

```text expected=art-own step=Move match=true
Updated #\d+ Renamed by the run
```

## Typical mistakes

| Mistake | Reason shown (kind) | Cure |
|---------|---------------------|------|
| **Delete** without **Allow deleting** | `Deleting is off: switch on Allow deleting to delete the card of this run` (`permission_denied`) | Switch **Allow deleting** on if you mean it. |
| An empty list | `There is no change in the list` | Add a row. |
| Create without a title | `A new card needs 'Set title' in the list` | Add **Set title**. |
| A change that Create cannot use | `Change 2: 'Archive' cannot be used when a card is created` | Create, then Update. |
| A row without a value | `Change 1: 'Set title' needs a value` | Fill it. |
| A lane, state, label, pipeline that does not exist | `Unknown lane 'nolane'. Lanes: Backlog, In Progress, Done` (the names of your board) | Use a name from the list. |
| A field that does not exist | `Unknown field 'nofield'. Fields: none` | Define the field first. |
| A parent that does not exist | `Parent #<number>: Artifact not found` | Check the number. |
| A stage without a pipeline | `'Set stage' and 'Set action' need 'Set pipeline' in the list too` | Add **Set pipeline**. |
| No card number for another card | `Name the other card by its number` | Fill **Card number**. |
| The number is not a number | `'abc' is not the number of a card` | Digits only. |
| A card that is not there | `Artifact not found` (`not_found`) | Check the number. |
| A card another run works on | `The artifact is being processed` | Try again after that run. |
| The card of the run was deleted earlier | `The artifact of this run is deleted: it goes when the run ends` (`not_found`) | |

```text example=art-delete-off
Trigger.out -> Remove.in
Remove.pass -> Output.pass
```

```text expected-error=art-delete-off step=Remove
Deleting is off: switch on Allow deleting to delete the card of this run
```

**Remove** is an Artifact node (resource `Artifact`, operation **Delete**, **Allow deleting** off).

## Dry run, limits

A dry run changes nothing: the step says what it would have done (`would_have`). A retry of a **Create** in the same run makes no second card; a new visit to the node (in a loop) or a new run makes a new one.

| Limit | Value |
|-------|-------|
| Changes in a list | 40 |
| A value | 2000 characters; the text and the value of a text field 100,000 |
| A field name | 64 characters |
| **Card number** | 200 characters |

## Related pages

- [The comments of a card](node-artifact.md)
- [Board and cards](board-and-cards.md): lanes, states, labels, parents, pins and the archive.
- [Pipelines](pipelines.md): where a card starts, and the dry run.
- [Data and transformation nodes](data-nodes.md)
