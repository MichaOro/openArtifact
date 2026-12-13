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

## Example: a parent and two children

A card named **Report** has two children, **Part A** and **Part B**. Each child has a pipeline of its own that makes its part. **Report** hands out the work, rests, and writes one summary when both parts are done.

**The pipeline of Report**, in one action:

1. An Artifact node with the operation **Get Children** reads the children.
2. A [For Each](node-for-each.md) node goes through the `children` of that result. In its branch an Artifact node with the operation **Start Processing** starts the child whose number is `${loop.item.number}` (the setting **Card number**, with **Artifact** set to **Another artifact**).
3. **Wait for children**, set to **When all children are done**. The run of **Report** ends here; the card is free.
4. An Artifact node with the operation **Create Comment** writes the summary. It runs in a new run, started when the last child has woken the card.

**The pipeline of each child**, at its end:

1. An Artifact node with the operation **Update Lane** moves the card to a lane that means done.
2. An Artifact node with the operation **Wake Parent**, connected after the first, tells **Report** that something changed.

When **Part A** wakes **Report** while **Part B** is still open, the wake only counts and **Report** keeps waiting. When **Part B** wakes it, **Report** goes on at once. The same two pipelines work for any other parent and children: nothing in them names a card.

### The order in the child

Move the card to the done lane first and wake after it, and let the move be the last thing the child writes. In **When all children are done** the done lane is the signal: the parent counts the children that lie in a done lane whenever it looks, and the wake only makes it look at once. A child that is in the done lane and still writes to its card afterwards can be counted before it is finished. A wake from a child that is not in a done lane yet is counted as not done, and the step of the child says so.

If a child's wake never comes (the card was moved to the done lane by hand, or its run was interrupted), a parent that is parked still goes on within half a minute once every child is done, in both settings of **Go on**, and its history says that every child is done. A parent at **At every wake** with a child that is still open goes on only when a child wakes it.

### When a child fails

A child that fails wakes nobody. **Report** keeps waiting and shows how many children are done. To tell the parent anyway, set **If the action fails** of the child's action to **Error output** and connect **On Error** to another action of the child's pipeline that wakes the parent ([When a node or an action fails](actions-failures.md)). Give that Wake node the settings **Parent pipeline**, **Parent stage** and **Parent action**, naming an action of **Report** that deals with the failure, for example one that moves **Report** to a lane for cards that need a look.

### What a wake does in each case

| The parent is | What the wake does |
|---|---|
| waiting and not every child is done | It is counted. The parent keeps waiting. |
| waiting, every child is done | The parent goes on. |
| running, or its start waits in the queue | One wake is kept and delivered when the parent is free. |
| stopped by the emergency stop | It is kept and delivered when the stop is off. |
| free and waiting for nothing | Nothing happens; it is not kept. |
| archived | It is refused and not kept. A parent goes on once it is out of the archive and every child is done. |
| its pipeline, stage or action was deleted, or its waiting node is gone from the published pipeline | The waiting ends once, the history of the parent says why, and nobody tries again. |

Every wake leaves a line in the history of the parent, and the step of the child says what happened in `data.outcome`. The board shows a chip **waiting for children** on a card that waits, and the card window says how many children are done.

## Related pages

[The Artifact node, operations](node-artifact-operations.md), [Timer](node-timer.md), [Failures and their kinds](execution-nodes-failures.md), [When a node or an action fails](actions-failures.md), [Execution nodes](execution-nodes.md).
