---
id: passing-data-card
title: Comments and card fields
summary: How a node leaves data on the card, as comments a person reads and a later node reads back, and as a card field the next run reads, and that a run sees a change of the card before its next node.
order: 1530
since: 0.1.0
tags: [comments, card fields, artifact node, update artifact, next run]
---

# Comments and card fields

The card outlives the run. Data on the card is how a run talks to people and to the next run.

## Comments

An Artifact node with the resource **Comment** has the operations **Add comment** (the text of **Comment**), and **Get comments** (the newest ones, oldest of them first). A later node reads the result: its `output` is a transcript, its `data` holds `comments` (each with `author`, `kind`, `type`, `body`, `at`), `count` and `left_out`.

Build `Trigger -> Say -> Get -> Use -> Output`. **Say** is an Artifact node with the operation `Add comment`, **Get** one with `Get comments`, **Use** an Edit Fields node:

```text example=comments
Trigger.out -> Say.in
Say.pass -> Get.in
Get.pass -> Use.in
Use.pass -> Output.pass
```

```text setting=comments.Say.text
Draft ready for ${card.title}
```

```text setting=comments.Use.fields
count = ${node:Get.data.count}
first = ${node:Get.data.comments.0.body}
```

```text expected=comments step=Use
{"count":"1","first":"Draft ready for Item"}
```

```text expected=comments comments
Draft ready for Item
```

The settings **Newest comments** (1 to 100, default 20), **Characters per comment** (20 to 100000, default 100000) and **Characters in total** (100 to 983040, default 983040) take the comments whole by default (the most and the default of the last two are the content length and the size of a value kept whole: [Numeric limits](references-limits.md)); set them lower to keep the result small: a longer comment is then cut with a mark and older comments are left out first. The comment you write may be as long as the content length.

## Card fields

A field you define (**Artifact fields** in the board menu) is read as `${card.NAME}`. An Artifact node with the resource **Artifact** and the operation **Update**, on **This artifact**, has a list **Changes**; the change **Set field** takes the name of a field and a value. An empty value clears the field.

**The card of the run is read again before each node.** The change reaches the card at once, and `${card.NAME}` of the next node of the running execution shows it: a node sees the card as it is when it starts. Build `Trigger -> Before -> Set -> After -> Output` with the field `score` (a number):

```text example=field
Trigger.out -> Before.in
Before.pass -> Set.in
Set.pass -> After.in
After.pass -> Output.pass
```

```text setting=field.Before.fields
before = ${card.score}
```

```text setting=field.After.fields
after = ${card.score}
```

**Set** has one change, **Set field** `score` with the value `7`. The first run shows an empty text in **Before**, which ran first, and the new value in **After**:

```text expected=field step=Before
{"before":""}
```

```text expected=field step=After
{"after":"7"}
```

The card has `score` 7. The next run starts with it, and **Before** shows `{"before":"7"}` too. A value read through the field is text, and an empty field is the empty text, not an error.

## Related pages

[Board and cards](board-and-cards.md), [Where references work](expressions-where.md) for when the card is read.
