---
id: node-artifact
title: The Artifact node and the comments of a card
summary: Read the comments of the run's own card, add a comment, ask the user a question or a yes or no question from a pipeline, with the result, limits and messages.
order: 920
since: 0.1.0
tags: [artifact, comments, ask, question, data nodes]
---

# The Artifact node and the comments of a card

The **Artifact** node (kind `artifact`, group **Data**) works on the board from inside a run. It has two resources: **Comment** (this page) and **Artifact**, which creates, changes, archives and deletes cards ([Artifact node: create, change, archive and delete cards](node-artifact-cards.md)). The setting **Resource** chooses.

With the resource **Comment** the node reads and writes the comments **of the card the run belongs to**, never those of another card. The operations are **Get comments**, **Add comment**, **Ask the user** and **Ask yes or no**.

Use it to let a run leave a message for people, to read what people wrote back, or to stop a run until a person answers. Do not use it to keep long texts or files (that is the [Workbench](node-workbench.md)) or to pass a value to the next node (that is [Edit Fields](node-set.md)). To put the comments into the prompt of an agent, [Build Context](node-context.md) is usually better, because it keeps to a size.

## Settings offered for every choice

<!-- node-reference: artifact settings-always -->
**Settings offered for every choice**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.
<!-- /node-reference -->

## Settings of the other shape

The settings that only some operators use, and the result of the operators **Get**, **Create**, **Update** and **Remove**, are on [The Artifact node: Operator and Resource](node-artifact-operations.md).

## Ports

<!-- node-reference: artifact ports -->
**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |
<!-- /node-reference -->


## The operations

| **Operation** | What it does | Output | Data |
|---------------|--------------|--------|------|
| **Get comments** | Reads the newest comments as a transcript, oldest of them first. | The transcript, or `No comments yet`. | `comments` (a list of `author`, `kind`, `type`, `body`, `at`), `count`, `left_out` |
| **Add comment** | Writes the text of **Comment** as a comment of the card, marked as written by a run, under the name of the node. | `Comment added as NAME` | `id` |
| **Ask the user** | Writes a question as a comment of the kind `question` and **ends the run at this node**. The text of the answer starts a new run that goes on after the node. | `Question asked as NAME: the run ends here until it is answered` | `id`, `waiting` |
| **Ask yes or no** | The same, with a yes or no answer. | `Question asked as NAME: the run ends here until it is answered` | `id`, `waiting` |

**Comment** takes Markdown; line breaks are kept; `${...}` references are filled in, for example the question an agent worked out: `${(Agent).data.question}`. No secrets. A comment is at most the content length (100,000 characters by default, a setting: [Numeric limits](references-limits.md)).

## Example: write two comments and read them

```text example=art-comments
Trigger.out -> First.in
First.pass -> Second.in
Second.pass -> Read.in
Read.pass -> Output.pass
```

```text setting=art-comments.First.text
First note
```

```text setting=art-comments.Second.text
Second note
```

**First** and **Second** are Artifact nodes with the operation **Add comment**; **Read** has the operation **Get comments** and its defaults. The step **First** shows

```text expected=art-comments step=First
Comment added as First
```

The card now has two comments:

```text expected=art-comments comments
First note
Second note
```

and the step **Read** shows the transcript. Each block starts with the time in brackets, the author (the name of the node) and, in brackets, the kind of author; the time changes at every run:

```text expected=art-comments step=Read match=true
\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\] First \(run\):\nFirst note\n\n\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\] Second \(run\):\nSecond note
```

A comment of a person shows `(user)`, a question `(run, question)` or `(user, answer)` and so on. `data.comments` has the same comments as a list; the first is `{"author": "First", "kind": "run", "type": "comment", "body": "First note", "at": "..."}`.

## Reading comments within limits

- **Newest comments** (default 20, 1 to 100): how many of the newest comments are read.
- **Characters per comment** (20 to the content length, which is also its default): a longer comment is cut to this length and marked `…[cut]` when you set it lower; by default a comment of the longest length is whole.
- **Characters in total** (100 to the size of a value kept whole, which is also its default, 983040 bytes by default): the transcript is at most this long. Older comments are left out first and the newest is kept before an older one. The output then begins with a line such as `(2 older comments left out)`, and `data.left_out` says how many.
- The stored context of the run holds 4 KiB of an output; the node keeps the whole transcript beside it (up to the size of a value kept whole), and a reference reads all of it.

## Asking a question and waiting for the answer

**Ask the user** and **Ask yes or no** only work in the pipeline that was started, not in a pipeline it calls (the step fails with `Ask yes or no works in the pipeline that was started, not in a pipeline it calls`, or the same with **Ask the user**). They are not allowed inside a loop. The run ends as an ordinary finished run right after the step; the nodes connected after the question node run when somebody answers it on the card, with the answer as the output of the node (the text for **Ask the user**, `true` or `false` for **Ask yes or no**). Before that, nothing waits and nothing runs.

## Typical mistakes

| Mistake | Reason shown (kind) | Cure |
|---------|---------------------|------|
| **Comment** is empty (after the references are filled in) | `The comment is empty`, or `The question is empty` (`invalid_input`) | Write a text. |
| The text is too long | `The comment is too long: at most 100000 characters (the content length, Settings > Personal > Execution, Content length)` | Shorten it, or raise the content length. |
| The card of the run was deleted by an earlier node | `The artifact of this run is deleted: it goes when the run ends` (`not_found`) | Do not delete the card before the comment. |

## Limits

| Limit | Value |
|-------|-------|
| One comment | the content length |

## Related pages

- [Artifact node: create, change, archive and delete cards](node-artifact-cards.md)
- [Board and cards](board-and-cards.md): where the comments appear.
- [Build Context](node-context.md): the comments as part of a package for an agent.
- [Data and transformation nodes](data-nodes.md)
