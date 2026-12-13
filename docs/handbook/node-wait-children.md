---
id: node-wait-children
title: Wait for children
summary: The short reference of the Wait for children node, which ends the run of a card until its children are done or a child wakes the card, and what it leaves for the nodes after it.
order: 880
since: 0.7.0
tags: [wait, children, wake, parent, flow]
---

# Wait for children

The **Wait for children** node (group Flow) makes a card wait for the cards below it. When the run reaches it and the children are not all done, **the run ends there**, as an ordinary finished run: the card is free, holds no place and can be started again or changed meanwhile. When a child tells the card that something changed, a new run starts at the same action and goes on from the node's **On Pass** connection, with the node's own result.

## When to use it

- Use it on a card that splits its work into child cards and must do something once they are done, for example write a summary of what they did.
- Use **At every wake** instead of **When all children are done** when the card should react to each child, not only to the last one. If every child is done already when the run reaches the node, it goes on at once in both settings.
- Do not use it to wait for time ([Timer](node-timer.md)) or for a person's answer ([The Artifact node](node-artifact.md), operation Ask the user).
- It works in the pipeline that was started. It is refused in a pipeline that another pipeline calls, in the branch of a [For Each](node-for-each.md) or a [Repeat](node-repeat.md) (the new run does not have the loop) and in the action a guard runs. A dry run skips it and says that it would have waited.

## Settings, ports and result

<!-- node-reference: wait_children -->
Ends the run here when the card has children that are not all done, and starts it again after this node when a child tells the card that it is. A card with no child yet waits for the first one. It works in the pipeline that was started, not in a called pipeline, in the branch of a loop or in the action of a guard.

Found in the + menu under Flow.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Go on | `go_on` | choice: When all children are done (`all_done`), At every wake (`every_wake`) | When all children are done | Core | When all children are done: the run goes on only when the card has children and every one is done; a wake before that only counts. At every wake: the run goes on each time a child wakes the card, whatever the others are doing, and at once when every child is done already. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `waited`, `woken_by`, `wakes`, `done`, `total`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## Related pages

[Timer](node-timer.md), [Failures and their kinds](execution-nodes-failures.md), [Execution nodes](execution-nodes.md).
