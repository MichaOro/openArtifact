---
id: node-artifact-operations
title: "The Artifact node: Operator and Resource"
summary: Read, create, update and remove parts of a card (body, title, comments, labels, status, lane, parent, fields, pin), archive or delete a card, with one operation per node, the settings each needs and what it leaves.
order: 922
since: 0.7.0
tags: [artifact, get, create, update, remove, archive, delete, operator, resource, body, label, status, lane, parent, field, pin, data nodes]
---

# The Artifact node: Operator and Resource

A new [Artifact node](node-artifact.md) first asks for an **Operator** and then for a **Resource**. One node does one thing: it reads or changes one part of one card, on the card of the run or on another card by number. The older operations of the node (**Get comments**, **Add comment**, **Ask the user**, **Ask yes or no**, and the list of changes of [create, change, archive and delete cards](node-artifact-cards.md)) keep working in nodes that were made with them; a node made before this page runs as it always did.

Use it to read the body of a card, change it in a node such as [Code](code-node.md) or an agent, and write it back; to leave a comment; to set a label, a status or a lane; and to archive or delete a card.

## What each operator does

| Operator | Resources | What it does |
|---|---|---|
| **Get** | Body, Title, Comment, Label, Status, Lane, Parent, Field, Pin, Children | Reads the value. The result is in `output` as text and in `data`; a long body is handed over as the file `card_body.md`, never cut. **Children** gives how many children the card has, how many are done (they lie in a done lane), and the children that are not archived. |
| **Create** | Comment, Question, Yes or no, Label, Card | Writes a comment, asks a question (the run ends at the node, the answer goes on after it), attaches an existing label to the card of the run, or makes a new card. |
| **Update** | Body, Title, Status, Lane, Parent, Field, Pin | Sets one value. An empty value is a value: an empty body or field is cleared, an empty parent removes the parent. A title, a status and a lane cannot be empty. |
| **Remove** | Label | Takes a label off the card. A label the card does not carry is no error. |
| **Archive** | Card | Puts the card away; it can only be read until it is taken out of the archive by hand. |
| **Delete** | Card | Removes the card with its history, for good. Needs **Allow deleting**. |
| **Start** | Processing | Starts another card with the pipeline, stage and action it has, as the button on the card does; never the card of the run or a card above it. A limit of runs at the same time queues the start (`data.queued`). |
| **Wake** | Parent | Tells the parent of the card of the run that something changed, so that a parent that waits ([Wait for children](node-wait-children.md)) can go on. What the wake did is in `data.outcome`; a wake that finds nothing to wake is no error. The settings *Parent pipeline*, *stage* and *action* name where the parent goes on. Move the card to a done lane first and make that move the last thing it writes, then wake (`data.counted`; [the example](node-wait-children.md)). |

A status, a lane or a label has to exist: the node refuses a name that does not, and nothing is created. Everything is checked first; a value that does not fit changes nothing. A card in the archive refuses changes.

## Archive and Delete

Both work on the card of the run or on another card by its number (a reference such as `${node.Make.data.number}` works). The card of the run is archived or deleted **when the run ends**, and until then it takes no other change; another card is archived or deleted **at once**. There is no confirmation in an action: the user who builds it decides.

**Delete** has its own switch, **Allow deleting**, off by default. While it is off the node fails with the words `Deleting is off: switch on Allow deleting to delete a card` and nothing is deleted. A deleted card is gone with its history and there is no bin; its children stay and lose their parent. The node refuses, in plain words and with the usual failure (what **If the node fails** decides), a card that a run works on, a card whose start waits in the queue, an archived card and a card that does not exist. The result holds the `number` and the `title` of the card; the rest of it cannot be read any more.

The assistant does not set an Artifact node to Delete or switch **Allow deleting** on: it refuses and says so, and you set it yourself in the editor. It may archive.

## In a dry run

Every **Get** really reads. **Create**, **Update**, **Remove**, **Archive**, **Delete**, **Start** and **Wake** are skipped and say in words what they would have done, for example `cleared the text of ...` or `deleted the artifact of this run when the run ends`. A **Delete** whose switch is off fails in a dry run as it would in a real one.

## Settings offered only for some choices

<!-- node-reference: artifact settings-conditional -->
**Settings offered only for some choices**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Resource | `resource` | choice: `Comment`, `Artifact` | Comment | Core | What the node works on: the comments of the run's own card, or a card itself. Shown only for some choices of Operation (the editor shows it when it applies). |
| Operation | `operation` | choice: `Get comments`, `Add comment`, `Ask the user`, `Ask yes or no`, Create (`Create artifact`), Update (`Update artifact`), Archive (`Archive artifact`), Delete (`Delete artifact`) | none | Core | Comments: read the newest, write one, ask the user or ask yes or no (a question ends the run, the answer goes on after the node). Artifact: create a card, update or archive this card or another one, delete this card. The choices depend on Resource. Shown only for some choices of Operation (the editor shows it when it applies). |
| Operator | `operator` | choice: `Get`, `Create`, `Update`, `Remove`, `Archive`, `Delete`, `Start`, `Wake` | Get | Core | What the node does. One operation for each node. Shown only when Operation is not set. |
| Resource | `object` | choice: `Body`, `Title`, `Comment`, `Label`, `Status`, `Lane`, `Parent`, `Artifact field`, `Pin`, `Card`, `Children`, `Processing` | Comment | Core | What the operation works on. Only what fits the operator is offered. The choices depend on Operator. Shown only when Operation is not set. |
| Comments | `range` | choice: `Newest`, `All` | Newest | Core | The newest comments or all of them. A long thread is cut by the limits below, the oldest first. Shown only when Resource is `Comment` and Operation is not set and Operator is `Get`. |
| How many | `count` | whole number, 1 to 100 | 20 | Core | How many of the newest comments are read (the oldest of them first). Shown only when Comments is `Newest` and Operation is not set and Operator is `Get` and Resource is `Comment`. |
| Characters per comment | `chars` | whole number, 20 to the [content length](references-limits.md) | the [content length](references-limits.md) | Advanced | A longer comment is cut to this length (with a mark) when you set it lower. By default it is the content length, so a comment is read whole. Shown only when Resource is `Comment` and Operation is not set and Operator is `Get`. |
| Characters in total | `total` | whole number, 100 to the [size of a value kept whole](references-limits.md) | the [size of a value kept whole](references-limits.md) | Advanced | The transcript is at most this long; older comments are left out first, and the output says how many. The run keeps the whole transcript, so a later node reads all of it. Shown only when Resource is `Comment` and Operation is not set and Operator is `Get`. |
| Field | `field_name` | text, up to 64 characters | none | Core | The name of the artifact field to read or to update. An unset field reads as its default. Shown only when Resource is `Artifact field` and Operation is not set and Operator is `Get`, `Update`. May hold references. |
| Artifact | `which_card` | choice: `This artifact`, `Another artifact` | This artifact | Core | The card of this run or another card. Get reads it, Update and Remove change it, Archive and Delete put it away; a card another run works on is refused. Shown only when Operator is not `Create`, `Wake` and Operation is not set. |
| Card number | `card_number` | text, up to 200 characters | none | Core | The number of the other card, for example 42, or the number a node before made: ${node.NAME.data.number}. Shown only when Artifact is `Another artifact` and Operation is not set and Operator is not `Create`, `Wake`. May hold references. |
| Write as | `write_as` | choice: `Comment`, `Question`, `Yes or no` | Comment | Core | A comment, a question the user answers with text, or a yes or no question. A question ends the run at this node; the answer goes on after it. Shown only when Resource is `Comment` and Operation is not set and Operator is `Create`. |
| Value | `value` | text, several lines, up to the [content length](references-limits.md) | empty | Core | What to write or set: a text, a label, a title, a status, a lane, a parent number or a field value; empty clears a text, parent or field. May hold ${node...}, ${var...} or ${card...}; no secrets. Shown only when Resource is not `Pin`, `Card`, `Children`, `Processing` and Operation is not set and Operator is `Create`, `Update`, `Remove`. May hold references. |
| Pinned | `pinned` | on or off | on | Core | On pins the card at the top of its lane, off takes the pin off. Shown only when Resource is `Pin` and Operation is not set and Operator is `Update`. |
| New card | `new_card` | list of changes | empty list | Core | What the new card gets, checked first and made in one go; a title is needed. Values may hold ${node...}, ${var...} or ${card...}. Shown only when Resource is `Card` and Operation is not set and Operator is `Create`. May hold references. |
| Parent pipeline | `place_pipeline` | text | none | Core | Optional: where the parent goes on. Shown only when Operator is `Wake`. |
| Parent stage | `place_stage` | text | none | Core | Optional: its stage. Shown only when Operator is `Wake`. |
| Parent action | `place_action` | text | none | Core | Optional: its action. Shown only when Operator is `Wake`. |
| Allow deleting | `allow_deleting` | on or off | off | Core | Delete removes the card with its history, there is no bin; off: the node fails and nothing is deleted. A card a run works on, one whose start waits in the queue and an archived card are never deleted. Shown only when Operator is `Delete` and Operation is not set. |
| Artifact | `target` | choice: `This artifact`, `Another artifact` | This artifact | Core | The card of this run, or another card. Another card can be updated and archived, never deleted; one another run works on refuses. Shown only when Operation is Update (`Update artifact`), Archive (`Archive artifact`). |
| Card number | `target_card` | text, up to 200 characters | empty | Core | The number of the other card, for example 42, or the number a node before made: ${node.NAME.data.number}. Shown only when Artifact is `Another artifact`. May hold references. |
| Changes | `changes` | list of changes | empty list | Core | What is changed, all in one go: everything is checked first, and a value that does not fit changes nothing. Values may hold ${node...}, ${var...} or ${card...}. Shown only when Operation is Create (`Create artifact`), Update (`Update artifact`). May hold references. |
| Allow deleting | `allow_delete` | on or off | off | Core | Delete removes the card of this run with its history when the run ends; there is no bin. Off: the node fails and nothing is deleted. Shown only when Operation is Delete (`Delete artifact`). |
| Newest comments | `limit` | whole number, 1 to 100 | 20 | Core | How many of the newest comments are read (oldest of them first). Shown only when Operation is `Get comments`. |
| Characters per comment | `max_chars` | whole number, 20 to the [content length](references-limits.md) | the [content length](references-limits.md) | Core | A longer comment is cut to this length (with a mark) when you set it lower. By default it is the content length, so a comment is read whole. Shown only when Operation is `Get comments`. |
| Characters in total | `max_total` | whole number, 100 to the [size of a value kept whole](references-limits.md) | the [size of a value kept whole](references-limits.md) | Core | The transcript is at most this long; older comments are left out first, and the output says how many. The run keeps the whole transcript, so a later node reads all of it. Shown only when Operation is `Get comments`. |
| Comment | `text` | text, several lines, up to the [content length](references-limits.md) | empty | Core | The text (Markdown, line breaks are kept). May hold ${node...}, ${var...} or ${card...}, for example the question an agent worked out: ${node.NAME.data.question}; no secrets. Shown only when Operation is `Add comment`, `Ask the user`, `Ask yes or no`. May hold references. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.
<!-- /node-reference -->

## The result

<!-- node-reference: artifact result -->
**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `comments`, `count`, `left_out`, `id`, `visit`, `number`, `title`, `url`, `lane`, `body`, `labels`, `status`, `parent`, `pinned`, `field`, `value`, `children_total`, `children_done`, `all_children_done`, `children`, `outcome`, `counted`, `queued`, `run`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- It can return text files that later nodes refer to.
- Files it leaves under a fixed name: `card_body.md`, `card_value.md`.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## Related pages

- [The Artifact node and the comments of a card](node-artifact.md)
- [Artifact node: create, change, archive and delete cards](node-artifact-cards.md)
- [Data and transformation nodes](data-nodes.md)
