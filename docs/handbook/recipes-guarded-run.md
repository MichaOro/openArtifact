---
id: recipes-guarded-run
title: "Recipe: protect an automatic run with guards"
summary: Let an agent work without you, hold the run to a limit of its own, ask you before the next stage when the agent needed many rounds, and tell you when a run fails, with two guards and the limits of the agent.
order: 2395
since: 0.6.0
tags: [recipe, guard, agent, ask the user, notify, limit, rounds, automatic run]
---

# Recipe: protect an automatic run with guards

## Problem

A pipeline with an agent runs without you watching. An agent may go round and round with its tools; its second stage may write to the card, to GitHub or somewhere else that you do not want to see written on a bad day. You want three protections: the agent has a limit on its rounds, the run stops and asks you before the next stage when the agent needed more rounds than usual, and you are told when a run fails.

## Wanted result

- A normal run (the agent needs two rounds) goes through: the card has the comment `Summary: ...` and no question.
- A run in which the agent needs four rounds stops after the first stage. A question stands on the card, `Guard "Ask after many rounds" stopped the run at Look: Agent rounds is 4 (limit: at least 4). ... Go on?`, and nothing is written yet. **Approve** goes on with the second stage.
- A run in which the agent does not stop asking for tools ends as failed at its limit, and a short green box says `Rule "Tell me when a run fails" was executed`.

## Prerequisites

- A model provider with a default model ([LLM providers and models](llm-providers.md)).
- The agent **Reader**, published (the settings are below).
- The two guards, made in the library (**Pipeline > Guards**) and published ([The guard editor](guards-editor.md)). A new guard is a draft and watches nothing until it is published.
- To see the box, keep the page of the board open while the run goes: a box is not stored ([Consequences](guards-consequences.md), section "Notify").

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| Agent | [The Agent node](node-agent.md) | reads the card with a tool and summarises it |
| OpenArtifact MCP | [OpenArtifact MCP](node-openartifact-tool.md) | the tool of the agent, held to reading |
| Artifact | [Comments and card fields](passing-data-card.md) | writes the summary as a comment |
| A guard (not a node) | [What a guard is](guards-basics.md) | watches a place of the pipeline and acts when its condition holds |

## The pipeline

Two action definitions. **Look** holds the agent and its tool; the tool hangs under the agent, on its port **Tools**:

```text example=guarded-look
Trigger.out -> Read.in
Board.tool -> Read.tools
Read.pass -> Output.pass
```

**Report** writes the comment:

```text example=guarded-report
Trigger.out -> Note.in
Note.pass -> Output.pass
```

The pipeline has two stages with one action each:

```text example=guarded
Trigger.out -> Gather.start
Gather.start -> Look.in
Look.pass -> Gather.end
Gather.end -> Publish.start
Publish.start -> Report.in
Report.pass -> Publish.end
Publish.end -> Complete.in
```

## Full configuration

### The agent Reader, with its own limit

The first protection is not a guard but a limit of the agent: **Max iterations** is the most requests one run of the node makes to its model, and **On limit** says what happens at the limit ([The loop of an agent](agents-loop.md)). Here the agent may ask at most 6 times, and at the limit its step **fails** instead of writing an answer from what it has. Both settings are on the tab **Runtime & Limits**.

```json setting=guarded-look.Reader.inputs
[
  {"name": "card", "type": "string", "required": true}
]
```

```text setting=guarded-look.Reader.user_prompt
Read card ${input.card} with the tool get_artifact and summarise it in one sentence.
```

```json setting=guarded-look.Reader.max_iterations
6
```

```text setting=guarded-look.Reader.on_limit
fail
```

### Definition Look

```text setting=guarded-look.Read.inputs
card = ${card.number}
```

**Read** (Agent): the agent is **Reader**. **Board** (OpenArtifact MCP): **Allow writes** stays off, and **Tools to include** is **selected** with one tool:

```text setting=guarded-look.Board.tools_mode
selected
```

```text setting=guarded-look.Board.tool_names
get_artifact
```

The **Output** hands the sentence on:

```json setting=guarded-look.Output.outputs
[
  {"name": "summary", "type": "text", "value": "${(Read).output}"}
]
```

### Definition Report

```json setting=guarded-report.Trigger.inputs
[
  {"name": "summary", "type": "text", "required": true}
]
```

**Note** (Artifact): resource **Comment**, operation **Add comment**:

```text setting=guarded-report.Note.operation
Add comment
```

```text setting=guarded-report.Note.text
Summary: ${input.summary}
```

### Pipeline

```json setting=guarded.Report.input_values
{"summary": "${node:Look.data.summary}"}
```

### The guard Ask after many rounds

In the editor: **Trigger** On an event, **Events** An action passed; **Condition** Agent rounds is at least 4; **Consequence** Ask the user. Stored as:

```json setting=guarded.AskGuard.definition
{
  "name": "Ask after many rounds",
  "description": "The agent needed four rounds or more: ask before the next stage.",
  "trigger": {"type": "event", "events": ["pass"]},
  "when": {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "agent.turns", "op": "at_least", "value": 4}]
  },
  "consequence": "handover"
}
```

Attach it to the **action** `Look` of the stage **Gather**: in the pipeline editor open the menu of the action and choose **Add guard**, then **Attach guard** ([What a guard is](guards-basics.md), section "Attach a guard"). The action has to be the place: the event **An action passed** is the moment the action ended by **On Pass**, and the facts of the agent are those of the run so far.

### The guard Tell me when a run fails

In the editor: **Trigger** On an event, **Events** The run fails; **Condition** Rounds of the scope is at least 1 (the condition is always true; an empty condition never fires); **Consequence** Notify.

```json setting=guarded.TellGuard.definition
{
  "name": "Tell me when a run fails",
  "description": "A short box when a run of this pipeline fails.",
  "trigger": {"type": "event", "events": ["fail"]},
  "when": {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 1}]
  },
  "consequence": "notify"
}
```

Attach it to the **pipeline**: the `+` of the canvas, then **Guard**. A guard on the pipeline watches every stage.

## Example values

The card is the first card of the board and has the title `Update the license file`. The agent calls the tool `get_artifact` with the card number and answers. In the normal run it needs two requests (one tool call and the answer), in the second run four (three tool calls and the answer), in the third it asks for the tool again and again.

```text example=guarded-answer app
The card asks for the license file to be updated.
```

## Expected result

**A normal run.** The agent made two requests, `agent.turns` is 2, the condition of **Ask after many rounds** does not hold and the run goes through. The comment on the card:

```text expected=guarded comments
Summary: The card asks for the license file to be updated.
```

**An agent that needs four rounds.** After the action **Look** passed, the guard fires. The execution ends as `stopped`, with this note, and the card has one question:

```text example=guarded-stopped app
Stopped by guard Ask after many rounds fired at Look: round 1, the same tool call 3 times in a row: waiting for your answer
```

```text example=guarded-question app
Guard "Ask after many rounds" stopped the run at Look: Agent rounds is 4 (limit: at least 4). Now: round 1, the same tool call 3 times in a row. Go on?
```

The first stage has done its work, and the comment of the second stage is not written yet. **Approve** starts a new run that goes on after the last node that finished: the second stage runs, **Look** does not run again, and the comment is written. **Reject** stores your answer and starts nothing ([Consequences](guards-consequences.md), section "Ask the user").

**An agent that does not stop.** The agent asks for its tool six times and, at the limit, its step fails. The guard on the pipeline fires on the failure; the activity of the card has an entry of the kind `guard` with the consequence `notify` and the detail `notified`. The box says:

```text example=guarded-box app
Rule "Tell me when a run fails" was executed
```

## When it fails

Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `The limit of 6 iterations was reached` (the reason of the step **Read**, kind `iterations_limit`) | The agent made its sixth request and **On limit** is `fail`. The note of the run is `"Look" failed: ` and this text. | Look at the calls in the step of the agent. Raise **Max iterations** if the job needs more, or make the prompt more exact. With **On limit** `wrap_up` (the default) the step would pass with a note that the answer may be incomplete. |
| The run is `stopped` and the note ends `waiting for your answer` | The guard asked. | Answer on the card: **Approve** or **Reject**. |
| The guard never fires | The guard is a draft (it watches nothing until published), it is not attached to the action, its attachment is switched off, or the agent made fewer rounds than the condition says. | Publish it, attach it to the action, and read the facts of the run under **What the guards did** in the flow of the execution ([How a guard works in a run](guards-runs.md)). |
| `a question of this run is still open` (in the record of the guard) | A question of this run was not answered yet. | Answer the first one. |

A guard that is **broken** never makes a run worse: it is recorded as failed and the run goes on ([How a guard works in a run](guards-runs.md), section "Fail open").

## Another way

**A guard that stops the agent while it works.** An event guard acts when an action passed; it cannot stop an agent that is still asking. A guard with the trigger **Every few seconds** looks at the action while it runs and pauses it, which stops the node. It is the guard for an agent that must not run on for minutes:

```json setting=guarded.StopGuard.definition
{
  "name": "Stop a long agent",
  "description": "Pause the run when the agent has asked its model 5 times.",
  "trigger": {"type": "interval", "every_seconds": 30},
  "when": {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "agent.turns", "op": "at_least", "value": 5}]
  },
  "consequence": "pause"
}
```

The run is `stopped` at once and its note reads `Paused by guard Stop a long agent fired at Look: round 1, ...` followed by the facts of the moment (the time without progress, the failed tool calls). The test of this page runs this guard with a check every second, and a minimum that is lowered for the test.

The operator's minimum for **Check every** is 30 seconds unless it was changed, so such a guard fits an agent that runs for minutes (with 5 rounds, as here, it fires only after a check has seen them). For an agent that makes its rounds within seconds, the limit of the agent itself (above) is the better way: it stops at the request, not at the next check.

**Both limits.** Use the limit of the agent as the hard stop (it ends the loop), the guard **Ask after many rounds** as the soft one (a person decides), and the guard **Tell me when a run fails** for the news. The guards watch; the limits of the agent decide what the agent does.

**Run limits.** A run that does not end at all, or too many runs at once, is held by the limits of the instance, not by a guard ([Notifications and limits](automation-notifications.md)).

## Related pages

[What a guard is](guards-basics.md), [Conditions and facts](guards-conditions.md), [Consequences](guards-consequences.md), [How a guard works in a run](guards-runs.md), [The loop of an agent](agents-loop.md), [Worked examples and solution recipes](recipes.md).
