---
id: recipes-several-agents
title: "Recipe: several agents, each with its own job"
summary: Three agents in three stages, one gathers facts and hands them over as a document, one writes a text from them, one checks the text and gives a verdict, and each gets only what it needs from the one before.
order: 2380
since: 0.1.0
tags: [recipe, agents, stage, action, hand over, answer format, inputs, outputs, comment]
---

# Recipe: several agents, each with its own job

## Problem

One agent that has to research, write and judge its own text does all three jobs badly, and its prompt grows with every wish. Three small agents, each with one job and a short prompt, are easier to write and to read. The question is how the second gets what the first found. In OpenArtifact an agent sees only its own prompt: what it needs must be handed to it on purpose, through the **Output** of one action and the **Inputs** of the next ([Agents and prompts](agents-and-prompts.md)).

Here the card has a topic. The first agent collects three facts about it, the second writes a short text from the facts, the third checks the text and says yes or no with remarks.

## Wanted result

After one start on a card with the title `Sorting photos by date` the card has one comment: the text, and under it the verdict of the third agent with its remarks. Each agent has its own step in the execution, with its own tokens and its own prompt.

## Prerequisites

- A model provider with a default model ([LLM providers and models](llm-providers.md)). The three agents name no model.
- The agents **Researcher**, **Writer** and **Checker**, published (the settings are below).
- Nothing else: no runner, no secret.

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| Agent | [The Agent node](node-agent.md) | one in each of the three actions |
| Hand Over Tool | [Hand Over tool](node-handover-tool.md) | the first agent hands its facts over as a document with a list |
| Artifact | [Comments and card fields](passing-data-card.md) | writes the result as a comment |
| Stage and Action | [The nodes of a pipeline](pipelines-nodes.md) | one stage with one action for each agent |

## The pipeline

Three action definitions. **Research** holds the first agent and its tool; the tool node hangs under the agent, on its port **Tools**:

```text example=team-research
Trigger.out -> Collect.in
Notes.tool -> Collect.tools
Collect.pass -> Output.pass
```

**Draft** holds the second agent:

```text example=team-draft
Trigger.out -> Write.in
Write.pass -> Output.pass
```

**Check** holds the third agent and writes the comment:

```text example=team-check
Trigger.out -> Judge.in
Judge.pass -> Note.in
Note.pass -> Output.pass
```

The pipeline has three stages, each with one action ([Getting started](getting-started.md)):

```text example=team
Trigger.out -> Gather.start
Gather.start -> Research.in
Research.pass -> Gather.end
Gather.end -> Compose.start
Compose.start -> Draft.in
Draft.pass -> Compose.end
Compose.end -> Verify.start
Verify.start -> Check.in
Check.pass -> Verify.end
Verify.end -> Complete.in
```

## Full configuration

### The three agents

Make them under **Pipeline > Agents** and publish them ([The agents page and the agent editor](agents-definitions.md)). **Researcher** has one input:

```json setting=team-research.Researcher.inputs
[
  {"name": "topic", "type": "string", "required": true}
]
```

```text setting=team-research.Researcher.user_prompt
Collect three short, true facts about this topic and hand them over with the tool Notes: ${input.topic}
```

**Writer** gets the facts as one input:

```json setting=team-draft.Writer.inputs
[
  {"name": "points", "type": "string", "required": true}
]
```

```text setting=team-draft.Writer.system_prompt
You write short texts for a newsletter. Use only the facts you are given. Write one paragraph of at most three sentences.
```

```text setting=team-draft.Writer.user_prompt
Facts, as a list:
${input.points}
```

**Checker** gets the text. Its answer is not free text: it has an **answer format** with two fields, and the agent hands it over by calling the tool `report_result` ([The answer of an agent](agents-answer.md)):

```json setting=team-check.Checker.inputs
[
  {"name": "draft", "type": "string", "required": true}
]
```

```text setting=team-check.Checker.user_prompt
Check this text. It must have at most three sentences and must not claim anything that is not a plain fact about the topic. Answer with your verdict and your remarks.

${input.draft}
```

```json setting=team-check.Checker.answer_format
[
  {"name": "ok", "type": "boolean", "required": true},
  {"name": "remarks", "type": "list"}
]
```

### Definition Research

The **Trigger** has one required input:

```json setting=team-research.Trigger.inputs
[
  {"name": "topic", "type": "text", "required": true}
]
```

**Collect** (Agent): the agent is **Researcher**; **Inputs**:

```text setting=team-research.Collect.inputs
topic = ${input.topic}
```

**Notes** (Hand Over Tool): the fields of the document. The tool is called `Notes` after its node:

```json setting=team-research.Notes.fields
[
  {"name": "points", "type": "list", "required": true, "description": "Three short facts"}
]
```

The **Output** hands the document on as text:

```json setting=team-research.Output.outputs
[
  {"name": "points", "type": "text", "value": "${(Notes).data.points}"}
]
```

### Definition Draft

```json setting=team-draft.Trigger.inputs
[
  {"name": "points", "type": "text", "required": true}
]
```

**Write** (Agent): the agent is **Writer**; **Inputs**:

```text setting=team-draft.Write.inputs
points = ${input.points}
```

```json setting=team-draft.Output.outputs
[
  {"name": "text", "type": "text", "value": "${(Write).output}"}
]
```

### Definition Check

```json setting=team-check.Trigger.inputs
[
  {"name": "text", "type": "text", "required": true}
]
```

**Judge** (Agent): the agent is **Checker**; **Inputs**:

```text setting=team-check.Judge.inputs
draft = ${input.text}
```

**Note** (Artifact): resource **Comment**, operation **Add comment**:

```text setting=team-check.Note.operation
Add comment
```

```text setting=team-check.Note.text
${input.text}

Verdict ok: ${(Judge).data.ok}
Remarks: ${(Judge).data.remarks}
```

### Pipeline

The first action gets the topic from the card. Each later action reads what the one before handed over: `${node:NAME.data.KEY}` is the output value `KEY` of the action `NAME` ([Passing data between nodes](passing-data.md)):

```json setting=team.Research.input_values
{"topic": "${card.title}"}
```

```json setting=team.Draft.input_values
{"points": "${node:Research.data.points}"}
```

```json setting=team.Check.input_values
{"text": "${node:Draft.data.text}"}
```

## Example values

The card has the title `Sorting photos by date`. The model of the test answers four times, in this order: the first agent calls its tool with three facts and then says it is done; the second writes the text; the third gives its verdict.

```json example=team-notes app
{"points": ["Photos carry the time they were taken in their metadata.", "Sorting by that time puts them in the order they were taken.", "A photo without a camera clock needs another date."]}
```

```text example=team-text app
Photos carry the time they were taken in their metadata, so sorting by that time puts them in the order they were taken. A photo without a camera clock needs another date.
```

```json example=team-verdict app
{"ok": true, "remarks": ["Two sentences.", "Only plain facts."]}
```

## Expected result

What the second agent got in its prompt, the facts as the JSON text of the list:

```text example=team-prompt app
Facts, as a list:
["Photos carry the time they were taken in their metadata.","Sorting by that time puts them in the order they were taken.","A photo without a camera clock needs another date."]
```

What the third agent was asked: its prompt holds the text of the second, and the model was offered the tool `report_result` with the two fields. The comment on the card:

```text expected=team comments
Photos carry the time they were taken in their metadata, so sorting by that time puts them in the order they were taken. A photo without a camera clock needs another date.

Verdict ok: true
Remarks: ["Two sentences.","Only plain facts."]
```

In the execution each agent has its own step with its own prompt, its own tokens and its own tool calls ([What the execution shows of an agent](agents-run.md)).

## When it fails

The note of a failed run reads `"NAME" failed: ` with the name of the action and the reason ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `Research: input 'topic' is required and has no value` | The first action got no topic: its **Inputs** are empty. | Fill the input, for example with `${card.title}`. |
| `... the data of node "Action" has no 'pointz'` (the note starts `"Draft" failed: Draft: input 'points': ${node:` and an id) | The reference of the second action names a value that the first action did not hand over. | Check the name in the **Output** of the first action and in the reference. |
| `Error: the document was not accepted: 'points' is required. Call the tool again with a corrected document.` | The first agent called **Notes** without the field. The model reads this and calls again. | None needed; describe the field better if it keeps failing. |
| `The answer did not fit the answer format, also after one correction: 'ok' must be true or false` | The third agent gave a verdict that is not a yes or no, twice. The step fails with the kind `result_invalid`. | Say in the prompt what the verdict looks like; try a stronger model. |

A step of an agent that fails stops the whole run: the later stages do not start. Start the card again after the cause is cured; the earlier agents run again and are paid again.

## Another way

**One action with all three agents.** The three agents can also stand one after the other in one action, and each reads the node before it ([Passing data between nodes](passing-data.md)):

```text example=team-one
Trigger.out -> Collect.in
Notes.tool -> Collect.tools
Collect.pass -> Write.in
Write.pass -> Judge.in
Judge.pass -> Note.in
Note.pass -> Output.pass
```

The agents, the **Trigger**, **Collect**, **Notes** and the **Note** operation are as above. The definition is called **Team** and runs in a pipeline of one stage:

```text example=team-one-pipeline
Trigger.out -> Gather.start
Gather.start -> Team.in
Team.pass -> Gather.end
Gather.end -> Complete.in
```

```json setting=team-one-pipeline.Team.input_values
{"topic": "${card.title}"}
```

The three nodes that change:

```text setting=team-one.Write.inputs
points = ${(Notes).data.points}
```

```text setting=team-one.Judge.inputs
draft = ${(Write).output}
```

```text setting=team-one.Note.text
${(Write).output}

Verdict ok: ${(Judge).data.ok}
Remarks: ${(Judge).data.remarks}
```

The comment is the same as above. This is shorter and good when the three jobs always belong together. Separate stages are better when you want to see each agent as a stage of the card, when a stage may be repeated alone, or when you want to put a [guard](guards.md) on one of them.

**One agent with the same job.** A single agent with a longer prompt costs one model call, not three. It is the better choice while the job is small. Split it when its prompt has grown to several jobs, or when one job needs a different model, a different tool or a stricter answer format.

**A check by rule.** The third agent may be too much when the check is a rule such as "at most three sentences". A Code node counts sentences for free and an If node decides ([The Code node](code-node.md), [The If node](node-if.md)).

## Related pages

[Agents and artificial intelligence](agents.md), [Hand Over tool](node-handover-tool.md), [Passing data between nodes](passing-data.md), [Worked examples and solution recipes](recipes.md).
