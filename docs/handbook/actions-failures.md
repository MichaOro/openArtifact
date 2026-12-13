---
id: actions-failures
title: When a node or an action fails
summary: What the setting If the node fails does (Stop the run, Continue, Error output), how Retry on fail works, how the On Fail switch of the Output connects to the settings of an action in a pipeline, and what a failed action does to the run.
order: 730
since: 0.1.0
tags: [on_failure, if the node fails, retry on fail, on fail, error output, continue, failed action]
---

# When a node or an action fails

A failure happens on two levels. A **node** inside a definition fails (an HTTP request is refused, a reference cannot be read). Then the **action** that runs the definition may fail, and then the **pipeline** decides what to do. Each level has its own setting, and both are called by the same words so that you can find them.

## If the node fails

Most execution nodes have the setting **If the node fails** (stored as `on_failure`). It says what the node's failure means:

| Choice | Stored | What happens |
|--------|--------|--------------|
| **Stop the run** | `fail` | The default. The action ends as failed. The step of the node is the failed one. |
| **Continue** | `continue` | The run goes on through **On Pass**, as if the node had passed. The step still shows that it failed: its reason ends with `(continued through On Pass)`. |
| **Error output** | `error_output` | The node gets a second output, **On Fail**, and the run goes on through it. Connect it to what should happen after a failure. |

Whatever you choose, the failure is kept as data of the step: `data.error` holds `message`, `mode` (the choice above) and `node`. A later node reads the text as `${(Fill).data.error.message}`, where `Fill` is the name of the node. The step of a node that failed also carries an error kind (`error_kind`, for example `timeout`) that helps to tell the failures apart.

**Continue** is dangerous when the next node needs what the failed one should have made: the run goes on without it and fails later, further from the cause. Use it for nodes whose result is not needed. **Error output** is the right choice when something different should happen after a failure, such as a comment on the card.

### Example: continue after a failure

The node **Fill** reads a variable that nothing has set and is set to **Continue**. The run goes on to **Next**; the action passes.

```text example=continue
Trigger.out -> Fill.in
Fill.pass -> Next.in
Next.pass -> Output.pass
```

```text setting=continue.Fill.fields
msg = Hello ${var.who}
```

```text setting=continue.Next.fields
note = went on
```

The step **Fill** failed and says so:

```text expected-error=continue step=Fill
Field 'msg': ${var.who}: variable 'who' is not set (continued through On Pass)
```

The step **Next** ran:

```text expected=continue step=Next
{"note":"went on"}
```

## Retry on fail

Nodes that talk to something outside the run (Code, HTTP request, GitHub, Postgres, SQLite, Artifact, an agent, the list nodes and the Workbench) also have **Retry on fail**. When the node fails it is tried again, only the node, after a wait; the run does not start over. The window has two fields:

| Field | Meaning | Allowed |
|-------|---------|---------|
| **Max. tries** | How often the node is tried in all, the first try included. | A whole number from 2 to 10; 3 when you switch retry on. |
| **Wait between tries** | How long to wait after a failed try. | From 0 to 10 minutes; one second by default. All waits of one node together may be at most 30 minutes. |

The step shows how many tries it took (**attempts**) and the reasons of the failed tries before the last. Only the last try counts as the node's result. A node that ran into its own timeout is a failed try like any other; **Stop** by the user is never retried. A write that is tried again (HTTP, Postgres, GitHub) can happen twice: retry only nodes whose second try does no harm.

Retry comes first: **If the node fails** applies only when the last try has failed too.

## What a failed action does in the pipeline

When the Output of a definition is reached through **On Fail**, or a node fails with **Stop the run**, the action ends as failed. What the pipeline does then is the setting **If the action fails** of the action in the stage:

| Choice | What happens |
|--------|--------------|
| **Stop the run** | The run ends as failed, with the note `"Greet" failed: ` and the reason. |
| **Continue** | The run goes on through the action's **On Pass** as if it had passed. |
| **Error output** | The action gets a second output, **On Error**; the run goes on through it. |

An action also has **Retry on fail**: it runs the whole definition again, all its nodes. If the connector the run needs has no connection, the run fails: `"Greet" has no On Pass connection`, or the failure message of the action when the missing one is **On Error**.

### The On Fail switch of the Output and the actions that use it

The switch **On Fail** of the Output and the choice **Error output** of the actions that use the definition are one state, kept in step by the application:

- Switching **On Fail** on in the definition changes every action that used **Stop the run** to **Error output**. An action with an unconnected **On Error** fails the run exactly as before.
- Choosing **Error output** on an action switches **On Fail** on in the definition, and every other action that uses it gets **Error output** too.
- Switching **On Fail** off removes the connections at **On Fail** inside the definition and at **On Error** in the pipelines, and the actions that used **Error output** go back to **Stop the run**. The editor tells you how many connections were removed.

So one definition has one failure behaviour for all its places. If one pipeline needs a failed action to stop and another needs to go on, put the decision into the definition (its Output paths) and not into the pipelines.

## Failures that no setting catches

The step limit and a stop (by you, by a guard or by the time limit of the execution) are not failures of a node: the run ends with its own note. See [Typical mistakes and limits](actions-mistakes.md) for the step limit.

Related pages: [The action editor](actions-editor.md), [Inputs and outputs](actions-inputs-outputs.md).
