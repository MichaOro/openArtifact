---
id: recipes-github-issues
title: "Recipe: read GitHub issues and answer them"
summary: Read an issue with the GitHub node, let an agent sort it, and write the answer back as a comment on the issue, with the switch the writing operation needs.
order: 2360
since: 0.1.0
tags: [recipe, github, issue, agent, comment, allow comments, credential]
---

# Recipe: read GitHub issues and answer them

## Problem

Reports come in as issues of a GitHub repository. For every one you want a first answer within seconds: what kind of report it is, how urgent it looks and the first thing to check. A person reads the answer and goes on from there. The pipeline reads the issue, gives its title and text to an agent, and writes what the agent says as a comment on the issue.

## Wanted result

After one start with the issue number `7`, the issue `acme/tool` number 7 has a new comment that begins with `A first look by the triage pipeline:` and then holds the three lines of the agent. The step **Reply** leaves the address of the comment as its output.

## Prerequisites

- A **credential** of the type GitHub access token, named `GITHUB_TOKEN`, with a token that may write comments on the repository: **Settings > Credentials**, the type **GitHub access token** ([GitHub](node-github.md), section "Before you start"). A credential can only be stored on an instance that has an access token and a key for the secret store; without them the application answers `Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first`. Ask the person who runs the instance.
- A model provider with a default model and its key ([LLM providers and models](llm-providers.md)). The agent below names no model, so it uses the default one.
- The agent **Analyst**, published (the settings are below).
- Nothing else: no runner is needed.

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| GitHub (Get issue) | [GitHub, reading operations](node-github-read.md) | reads the issue |
| Agent | [The Agent node](node-agent.md) | reads the title and the text and writes the answer |
| GitHub (Create comment) | [GitHub, writing operations](node-github-write.md) | writes the answer on the issue |

## The pipeline

One action definition **Answer** with one input, the number of the issue:

```text example=issues
Trigger.out -> Read.in
Read.pass -> Analyse.in
Analyse.pass -> Reply.in
Reply.pass -> Output.pass
```

A pipeline with one stage and one action that runs **Answer** (see [Getting started](getting-started.md)):

```text example=issues-pipeline
Trigger.out -> Triage.start
Triage.start -> Answer.in
Answer.pass -> Triage.end
Triage.end -> Complete.in
```

## Full configuration

### The agent Analyst

Make it under **Pipeline > Agents** and publish it ([The agents page and the agent editor](agents-definitions.md)). It has two inputs, the title and the text of the issue ([Inputs of an agent](agents-inputs.md)):

```json setting=issues.Analyst.inputs
[
  {"name": "title", "type": "string", "required": true},
  {"name": "text", "type": "string", "required": true}
]
```

```text setting=issues.Analyst.system_prompt
You sort the issues of a software project. Answer in English, in plain text, without a greeting.
```

```text setting=issues.Analyst.user_prompt
Read this issue and answer in exactly three lines: the kind (bug, question or request), the urgency (low, normal or high) and the first thing to check.

Title: ${input.title}
Text: ${input.text}
```

### Definition Answer

The **Trigger** has one required input:

```json setting=issues.Trigger.inputs
[
  {"name": "number", "type": "text", "required": true, "description": "The number of the issue"}
]
```

**Read** (GitHub): resource **Issue**, operation **Get issue**. The setting **If the node fails** stays **Stop the run**.

```text setting=issues.Read.secret
GITHUB_TOKEN
```

```text setting=issues.Read.resource
Issue
```

```text setting=issues.Read.operation
Get issue
```

```text setting=issues.Read.repository
acme/tool
```

```text setting=issues.Read.number
${input.number}
```

**Analyse** (Agent). The setting **Agent** is **Analyst**; the setting **Inputs** gives the two inputs their values from the result of **Read**:

```text setting=issues.Analyse.inputs
title = ${(Read).data.title}
text = ${(Read).data.body}
```

**Reply** (GitHub): resource **Issue**, operation **Create comment**, and the switch **Allow comments** on. Without the switch the node writes nothing ([GitHub, writing operations](node-github-write.md)).

```text setting=issues.Reply.secret
GITHUB_TOKEN
```

```text setting=issues.Reply.resource
Issue
```

```text setting=issues.Reply.operation
Create comment
```

```text setting=issues.Reply.repository
acme/tool
```

```text setting=issues.Reply.number
${input.number}
```

```json setting=issues.Reply.allow_comments
true
```

```text setting=issues.Reply.comment
A first look by the triage pipeline:

${(Analyse).output}
```

### Pipeline

The action of the stage **Triage** gets its input from the card:

```json setting=issues-pipeline.Answer.input_values
{"number": "7"}
```

For a card of your own, put the number of the issue into a card field and write `${card.number}` here ([Variables and references](variables-and-references.md)).

## Example values

The issue 7 of `acme/tool` has the title `Login button does nothing` and the text `Since the update the login button does nothing when I click it.` The model answers:

```text example=issues-answer app
Kind: bug
Urgency: high
First check: whether the click handler of the login button still runs after the update.
```

## Expected result

The step **Read** leaves the facts of the issue as data, and **Analyse** puts the title and the text into the prompt. The prompt the model got:

```text example=issues-prompt app
Read this issue and answer in exactly three lines: the kind (bug, question or request), the urgency (low, normal or high) and the first thing to check.

Title: Login button does nothing
Text: Since the update the login button does nothing when I click it.
```

The step **Reply** wrote one comment to GitHub:

```text example=issues-sent app
A first look by the triage pipeline:

Kind: bug
Urgency: high
First check: whether the click handler of the login button still runs after the update.
```

The output of **Reply** is the address of the comment:

```text expected=issues step=Reply
https://github.example/acme/tool/issues/7#issuecomment-101
```

## When it fails

The note of a failed run reads `"Answer" failed: ` and the reason of the step; open the execution to see the step ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `Create comment is off: turn on 'Allow comments' on the node` | The switch of **Reply** is off. Nothing was sent. | Turn on **Allow comments**. |
| `Secret GITHUB_TOKEN does not exist` | The credential is not stored under that name. | Store it, or write its real name in **Credential**. |
| `GitHub refused the token (HTTP 401)` | The token is wrong, expired or revoked. | Make a new token and store it in the credential. |
| `Not found, or the token has no access: acme/nothing` | The repository or the issue does not exist, or the token cannot see it. | Check the name and the number. |
| `Answer: input 'number' is required and has no value` | The action got no number. | Fill **Inputs** of the action. |
| `HTTP 401: the provider did not accept the API key: Invalid API key` | The step **Analyse** failed: the key of the model provider is wrong. Nothing was written to GitHub. | Fix the key of the provider ([When a request fails](llm-providers-errors.md)). |

A comment is written once the step passed. **Retry on fail** on the node **Reply** can therefore write a comment twice when the first call reached GitHub and only the answer was lost ([GitHub, writing operations](node-github-write.md), section "Typical mistakes").

## Another way

**Fixed nodes instead of an agent.** When the sorting is a rule, not a judgement, an Edit Fields node builds the comment from the facts of the issue, for free and the same every time ([Edit Fields in three modes](edit-fields.md)):

```text example=issues-fixed
Trigger.out -> Read.in
Read.pass -> Words.in
Words.pass -> Reply.in
Reply.pass -> Output.pass
```

```text setting=issues-fixed.Words.fields
answer = Thank you for the report "${(Read).data.title}". It has ${(Read).data.comments} comments so far. A person will look at it.
```

```text setting=issues-fixed.Reply.comment
${var.answer}
```

The other settings of **Read** and **Reply** are those above. The comment is:

```text example=issues-fixed-sent app
Thank you for the report "Login button does nothing". It has 2 comments so far. A person will look at it.
```

Fixed nodes are better when the text depends only on fields of the issue (the labels, the author, the number of comments) or when you cannot pay for a model call per issue. The agent is better when the answer depends on what the text says.

**Many issues.** Replace **Get issue** by **List issues** (resource **Repository**) and the list is in `${(List).data.items}`, and a For Each node runs a branch once for every entry ([The For Each node](node-for-each.md)). Take care that the pipeline does not answer the same issue again at the next start: one comment is written per issue and per start.

**The agent reads GitHub itself.** An agent with the [GitHub MCP tool](node-github-tool.md) decides what to read. Use it when the question is open ("which issues belong together"); the node used here is better for one known call.

## Related pages

[GitHub](node-github.md), [Agents and artificial intelligence](agents.md), [Fetch JSON from an external API](recipes-external-api.md), [Worked examples and solution recipes](recipes.md).
