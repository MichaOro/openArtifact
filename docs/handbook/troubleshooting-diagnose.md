---
id: troubleshooting-diagnose
title: Diagnosing a problem
summary: The order in which to look at a problem (card, executions, step, trace), how to read a reason and an error kind, how to repeat a problem with a dry run, how to narrow it down one node at a time, and what to collect before asking for help.
order: 2410
since: 0.1.0
tags: [troubleshooting, diagnose, reason, error_kind, dry run, trace, narrow down, collect]
---

# Diagnosing a problem

Most problems in OpenArtifact leave a trace, and the trace is read from the whole to the single node. This page gives the order, then three tools for a problem that does not show its cause at once: the dry run, the Continue setting and the context. The symptom pages that follow ([The pipeline does not start](troubleshooting-starting.md) and the others) take you from what you see to the cause; use this page when none of them fits.

## Look in this order

1. **The card.** Open it and look at the tab **History**: is there an execution at all? A start that was refused leaves none ([The pipeline does not start](troubleshooting-starting.md)). If there is one, its state tells where to go on.
2. **The list of executions.** The page **Executions** lists the runs of all cards, newest first, with filters. The tile **Failed in the last 24 h** shows only the failures of the last day. The column **Note** names the action and the reason. For many failures this is the whole answer ([The list of executions](executions-list.md)).
3. **The execution.** Open it. The header has the state as a chip. A bar says `The run failed: ...` with the reason; a text longer than 100 characters is a short line with **Show error**, which opens the whole text. The picture of the flow marks every node: **Passed**, **Failed**, **Running**, **Stopped here**, **Skipped** or **Not run** ([The states of an execution](executions-states.md)). The mark says **where**; the reason says **why**.
4. **The step.** Select the failed node. **Details** shows the port it left by, the **Reason**, the **Data** and a label with the **error kind**. The register **Overview** lists the whole path in the order the nodes ran.
5. **The context.** The register **Context** holds the variables and results of the run at its end. A variable that a node could not read is not there, and the context shows the ones that are ([Following a failure](execution-trace-find.md) walks through one example).
6. **The trace of an agent.** For an Agent node open its register **Trace**: the prompt it was sent and every round ([The rounds of an agent in the trace](execution-trace-rounds.md)).

A run that is `done` is not always a run in which every node passed: a node set to **Continue** or **Error output** can fail inside a run that is `done` ([The states of an execution](executions-states.md), "What `done` does not say"). When the result is not what you expected, open the flow even then.

## Read a failure

A failed step carries two things that say what went wrong, and they have different jobs.

| | Reason | Error kind |
|--|--------|------------|
| What it is | A sentence for people | One keyword |
| Changes with the wording | Yes | Never |
| Use it to | Find the setting or the reference that is wrong | Decide what sort of problem it is, and branch on it in an If node |
| Read in a pipeline as | `${(Name).reason}` | `${(Name).error_kind}` |

The kind tells where to look first:

| Kind | Look first at |
|------|---------------|
| `invalid_input` | A setting or a reference of the node: empty, malformed, out of range, not resolved |
| `credentials_missing` | **Settings, Credentials**: the secret or credential the node names |
| `permission_denied` | The key or token (HTTP 401, 403), a switched-off kind of node, a refused login |
| `not_found` | The file, the table, the card, the address or the repository the node points at |
| `refused` | What the service said; an address the node may not reach ([A call to the outside fails](troubleshooting-connections.md)) |
| `unavailable` | The service or the network: try again later, set **Retry on fail** |
| `timeout` | The time limit of the node or of its request |
| `script_failed` | The command or script: its exit code and its output |
| `limit_reached` | A limit of a list, a loop or a text |
| `result_missing`, `result_invalid`, `budget_tokens`, `budget_time`, `iterations_limit`, `stalled` | An agent ([An agent does not do what it should](troubleshooting-agents.md)) |
| `unknown` | The reason only; it fits no other keyword |

The full list with the labels of the history is in [Failures and their kinds](execution-nodes-failures.md).

## Repeat it with a dry run

A **dry run** goes the same way as a real run, with the same order, the same references and the same checks, but it skips every node that writes ([Dry run and observe mode](pipelines-dry-run.md)). It is the safe way to try again:

1. Open the Trigger of the pipeline, register **Dry run**, give the inputs, choose the **Version** (**Draft** is the default) and press **Start dry run**.
2. Read the line under the form first. **This would not start:** followed by reasons is the same check that runs before publishing, so a mistake in a setting or a reference is found before anything runs.
3. Open the execution it made. It is marked **Dry run** and left out of the counters of real runs.

A dry run reproduces what depends on settings, references and data that it reads. It does **not** reproduce a failure that only a write can cause (a refused POST, a failed insert), because the node is skipped and its step says what it would have done. A node that was skipped leaves no result: a later node that reads it fails; give the skipped node a **Mock** to see the rest.

A dry run uses the draft; a real run uses the published version. When the two differ, choose **Published** in the dry run, or publish.

## Narrow it down, one node at a time

When the reason is not enough, shrink the problem until one node is left.

- **Start later.** A start can name a stage and an action; everything before counts as done ([Starting a pipeline](pipelines-starting.md)). Those nodes left no results, so a reference to them fails: use this only for what does not depend on them.
- **Make the failure readable.** Set the suspicious node to **Continue** under **If the node fails**. The run goes on, and the next node can write down what happened, as in the example below.
- **Mock a node.** In the register **Mock** a node hands over a result you wrote instead of running, in a dry run.
- **Test one node alone.** Make a new action definition with a Trigger, the one node and the Output, and run that in a pipeline with one stage ([Actions and action definitions](actions.md)).
- **Look at the context.** After each change, the register **Context** shows which variable the next node would read.

### Example: write down what a node did

The node **Probe** reads a variable that nothing has set. It is set to **Continue**, so the run goes on, and **Note** writes down the reason and the kind:

```text example=probe
Trigger.out -> Probe.in
Probe.pass -> Note.in
Note.pass -> Output.pass
```

```text setting=probe.Probe.fields
msg = Hello ${var.who}
```

```text setting=probe.Note.fields
kind = ${(Probe).error_kind}
```

The step **Note** ran, and the kind is a plain keyword:

```text expected=probe step=Note
{"kind":"invalid_input"}
```

The reason of **Probe** itself, as the failed step shows it:

```text expected-error=probe step=Probe
Field 'msg': ${var.who}: variable 'who' is not set (continued through On Pass)
```

Read it as the cure says: the node asked for a variable that was never made. Set **If the node fails** back to **Stop the run** when you have found the cause.

## What to collect

Before you ask someone for help, or write it down for later, collect these. Nothing here needs a support channel; it is what the person who looks needs to see the same thing you see.

- **The version** of the application: `v` and a number at the foot of the sidebar, or `version` in the answer of `GET /health` (it needs no token).
- **The execution**: its number and the name of the pipeline, the state and the **Note**.
- **The failing step**: the node name, the **Reason** (use **Show error** and copy the whole text for a long one), the **error kind** and the **Port** it left by.
- **Whether a dry run shows it too**, and whether the draft and the published version differ.
- **What changed since it last worked**: the tab **Changes** of the pipeline and of the action definitions it uses.
- **For an agent**: the model and provider, the **User prompt** and the last rounds of the register **Trace**.

Secrets are shown as `***` in the trace, but text that a person or a model typed is not masked: look over what you copy before you share it ([What the trace keeps and hides](execution-trace-limits.md)).

## Related pages

- [Following a failure](execution-trace-find.md): one failure from the list to the fix.
- [When a node or an action fails](actions-failures.md): **If the node fails** and **Retry on fail**.
- [Index of messages](troubleshooting-messages.md): look up a message.
