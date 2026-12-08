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

## Settings offered only for some choices

<!-- node-reference: artifact settings-conditional -->
**Settings offered only for some choices**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Resource | `resource` | choice: `Comment`, `Artifact` | Comment | Core | What the node works on: the comments of the run's own card, or a card itself. Shown only for some choices of Operation (the editor shows it when it applies). |
| Operation | `operation` | choice: `Get comments`, `Add comment`, `Ask the user`, `Ask yes or no`, Create (`Create artifact`), Update (`Update artifact`), Archive (`Archive artifact`), Delete (`Delete artifact`) | none | Core | Comments: read the newest, write one, ask the user or ask yes or no (a question ends the run, the answer goes on after the node). Artifact: create a card, update or archive this card or another one, delete this card. The choices depend on Resource. Shown only for some choices of Operation (the editor shows it when it applies). |
| Operator | `operator` | choice: `Get`, `Create`, `Update`, `Remove` | Get | Core | What the node does. One operation for each node. Shown only when Operation is not set. |
| Resource | `object` | choice: `Body`, `Title`, `Comment`, `Label`, `Status`, `Lane`, `Parent`, `Artifact field`, `Pin`, `Card` | Comment | Core | What the operation works on. Only what fits the operator is offered. The choices depend on Operator. Shown only when Operation is not set. |
| Comments | `range` | choice: `Newest`, `All` | Newest | Core | The newest comments or all of them. A long thread is cut by the limits below, the oldest first. Shown only when Resource is `Comment` and Operation is not set and Operator is `Get`. |
| How many | `count` | whole number, 1 to 100 | 20 | Core | How many of the newest comments are read (the oldest of them first). Shown only when Comments is `Newest` and Operation is not set and Operator is `Get` and Resource is `Comment`. |
| Characters per comment | `chars` | whole number, 20 to 4000 | 800 | Advanced | A longer comment is cut to this length (with a mark), so one long comment does not fill the run context. Shown only when Resource is `Comment` and Operation is not set and Operator is `Get`. |
| Characters in total | `total` | whole number, 100 to 4000 | 3500 | Advanced | The transcript is at most this long; older comments are left out first, and the output says how many. A node's output is limited to 4 KiB. Shown only when Resource is `Comment` and Operation is not set and Operator is `Get`. |
| Field | `field_name` | text, up to 64 characters | none | Core | The name of the artifact field to read or to update. An unset field reads as its default. Shown only when Resource is `Artifact field` and Operation is not set and Operator is `Get`, `Update`. May hold references. |
| Artifact | `which_card` | choice: `This artifact`, `Another artifact` | This artifact | Core | The card of this run, or another card. Get reads it, Update and Remove change it; one another run works on refuses. Shown only when Operator is `Get`, `Update`, `Remove` and Operation is not set. |
| Card number | `card_number` | text, up to 200 characters | none | Core | The number of the other card, for example 42, or the number a node before made: ${node.NAME.data.number}. Shown only when Artifact is `Another artifact` and Operation is not set and Operator is `Get`, `Update`, `Remove`. May hold references. |
| Write as | `write_as` | choice: `Comment`, `Question`, `Yes or no` | Comment | Core | A comment, a question the user answers with text, or a yes or no question. A question ends the run at this node; the answer goes on after it. Shown only when Resource is `Comment` and Operation is not set and Operator is `Create`. |
| Value | `value` | text, several lines, up to 100000 characters | empty | Core | What to write or set: a text, a label, a title, a status, a lane, a parent number or a field value; empty clears a text, parent or field. May hold ${node...}, ${var...} or ${card...}; no secrets. Shown only when Resource is not `Pin`, `Card` and Operation is not set and Operator is `Create`, `Update`, `Remove`. May hold references. |
| Pinned | `pinned` | on or off | on | Core | On pins the card at the top of its lane, off takes the pin off. Shown only when Resource is `Pin` and Operation is not set and Operator is `Update`. |
| New card | `new_card` | list of changes | empty list | Core | What the new card gets, checked first and made in one go; a title is needed. Values may hold ${node...}, ${var...} or ${card...}. Shown only when Resource is `Card` and Operation is not set and Operator is `Create`. May hold references. |
| Artifact | `target` | choice: `This artifact`, `Another artifact` | This artifact | Core | The card of this run, or another card. Another card can be updated and archived, never deleted; one another run works on refuses. Shown only when Operation is Update (`Update artifact`), Archive (`Archive artifact`). |
| Card number | `target_card` | text, up to 200 characters | empty | Core | The number of the other card, for example 42, or the number a node before made: ${node.NAME.data.number}. Shown only when Artifact is `Another artifact`. May hold references. |
| Changes | `changes` | list of changes | empty list | Core | What is changed, all in one go: everything is checked first, and a value that does not fit changes nothing. Values may hold ${node...}, ${var...} or ${card...}. Shown only when Operation is Create (`Create artifact`), Update (`Update artifact`). May hold references. |
| Allow deleting | `allow_delete` | on or off | off | Core | Delete removes the card of this run with its history when the run ends; there is no bin. Off: the node fails and nothing is deleted. Shown only when Operation is Delete (`Delete artifact`). |
| Newest comments | `limit` | whole number, 1 to 100 | 20 | Core | How many of the newest comments are read (oldest of them first). Shown only when Operation is `Get comments`. |
| Characters per comment | `max_chars` | whole number, 20 to 4000 | 800 | Core | A longer comment is cut to this length (with a mark), so one long comment does not fill the run context. Shown only when Operation is `Get comments`. |
| Characters in total | `max_total` | whole number, 100 to 4000 | 3500 | Core | The transcript is at most this long; older comments are left out first, and the output says how many. A node's output is limited to 4 KiB. Shown only when Operation is `Get comments`. |
| Comment | `text` | text, several lines, up to 100000 characters | empty | Core | The text (Markdown, line breaks are kept). May hold ${node...}, ${var...} or ${card...}, for example the question an agent worked out: ${node.NAME.data.question}; no secrets. Shown only when Operation is `Add comment`, `Ask the user`, `Ask yes or no`. May hold references. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.
<!-- /node-reference -->

## Ports and result

<!-- node-reference: artifact ports -->
**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |
<!-- /node-reference -->

<!-- node-reference: artifact result -->
**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `comments`, `count`, `left_out`, `id`, `visit`, `number`, `title`, `url`, `lane`, `body`, `labels`, `status`, `parent`, `pinned`, `field`, `value`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- It can return text files that later nodes refer to.
- Files it leaves under a fixed name: `card_body.md`, `card_value.md`.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## The operations

| **Operation** | What it does | Output | Data |
|---------------|--------------|--------|------|
| **Get comments** | Reads the newest comments as a transcript, oldest of them first. | The transcript, or `No comments yet`. | `comments` (a list of `author`, `kind`, `type`, `body`, `at`), `count`, `left_out` |
| **Add comment** | Writes the text of **Comment** as a comment of the card, marked as written by a run, under the name of the node. | `Comment added as NAME` | `id` |
| **Ask the user** | Writes a question as a comment of the kind `question` and **ends the run at this node**. The text of the answer starts a new run that goes on after the node. | `Question asked as NAME: the run ends here until it is answered` | `id`, `waiting` |
| **Ask yes or no** | The same, with a yes or no answer. | `Question asked as NAME: the run ends here until it is answered` | `id`, `waiting` |

**Comment** takes Markdown; line breaks are kept; `${...}` references are filled in, for example the question an agent worked out: `${(Agent).data.question}`. No secrets. A comment is at most 100,000 characters.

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
- **Characters per comment** (800, 20 to 4000): a longer comment is cut to this length and marked `…[cut]`.
- **Characters in total** (3500, 100 to 4000): the transcript is at most this long. Older comments are left out first and the newest is kept before an older one. The output then begins with a line such as `(2 older comments left out)`, and `data.left_out` says how many.
- The output of a node is kept at 4 KiB for the references of later nodes; the transcript stays below that.

## Asking a question and waiting for the answer

**Ask the user** and **Ask yes or no** only work in the pipeline that was started, not in a pipeline it calls (the step fails with `Ask yes or no works in the pipeline that was started, not in a pipeline it calls`, or the same with **Ask the user**). They are not allowed inside a loop. The run ends as an ordinary finished run right after the step; the nodes connected after the question node run when somebody answers it on the card, with the answer as the output of the node (the text for **Ask the user**, `true` or `false` for **Ask yes or no**). Before that, nothing waits and nothing runs.

## Typical mistakes

| Mistake | Reason shown (kind) | Cure |
|---------|---------------------|------|
| **Comment** is empty (after the references are filled in) | `The comment is empty`, or `The question is empty` (`invalid_input`) | Write a text. |
| The text is too long | `The comment is too long (at most 100000 characters)` | Shorten it. |
| The card of the run was deleted by an earlier node | `The artifact of this run is deleted: it goes when the run ends` (`not_found`) | Do not delete the card before the comment. |

## Limits

| Limit | Value |
|-------|-------|
| One comment | 100,000 characters |

## Related pages

- [Artifact node: create, change, archive and delete cards](node-artifact-cards.md)
- [Board and cards](board-and-cards.md): where the comments appear.
- [Build Context](node-context.md): the comments as part of a package for an agent.
- [Data and transformation nodes](data-nodes.md)
