---
id: recipes-code-check
title: "Recipe: an automatic code check for a pull request"
summary: Fetch the diff of a pull request, let an agent check it against rules you wrote, and write the result as a comment on the pull request, a short one when all is well and the list of problems when not.
order: 2390
since: 0.3.0
tags: [recipe, github, pull request, diff, agent, rules, answer format, if, comment]
---

# Recipe: an automatic code check for a pull request

## Problem

Every pull request of your repository should be held against the same few rules before a person looks at it: no debugging output left in the code, no change without a test, no secret in the text. A person gets tired of writing the same remark. You want the pull request to get a comment by itself: a short one when the rules hold, and the list of what does not hold when they do not.

## Wanted result

After one start with the pull request number `9`, that pull request has one new comment. When the agent finds a rule broken, the comment begins `The automatic check has remarks:` and lists the problems, one per line. When it finds none, the comment is `The automatic check found no problem in the changes.` Nothing is merged, approved or closed.

## Prerequisites

- A **credential** of the type GitHub access token, named `GITHUB_TOKEN`, with a token that may read the repository and write comments ([GitHub](node-github.md), section "Before you start").
- A model provider with a default model ([LLM providers and models](llm-providers.md)).
- The agent **Checker**, published (the settings are below).
- Nothing else: no runner is needed.

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| GitHub (Get PR diff) | [GitHub, reading operations](node-github-read.md) | fetches the changes of the pull request as text |
| Agent | [The Agent node](node-agent.md) | holds the changes against the rules and gives a verdict with fields |
| If | [If](node-if.md) | chooses between the two comments |
| GitHub (Create comment) | [GitHub, writing operations](node-github-write.md) | writes the comment, two nodes, one for each way |

## The pipeline

One action definition **Inspect** with one input, the number of the pull request. The two ways of the **If** node end in the same Output:

```text example=check
Trigger.out -> Diff.in
Diff.pass -> Judge.in
Judge.pass -> Verdict.in
Verdict.pass -> Clean.in
Verdict.not_pass -> Problems.in
Clean.pass -> Output.pass
Problems.pass -> Output.pass
```

A pipeline with one stage and one action that runs **Inspect** (see [Getting started](getting-started.md)):

```text example=check-pipeline
Trigger.out -> Examine.start
Examine.start -> Inspect.in
Inspect.pass -> Examine.end
Examine.end -> Complete.in
```

## Full configuration

### The agent Checker

Make it under **Pipeline > Agents** and publish it ([The agents page and the agent editor](agents-definitions.md)). One input, the changes:

```json setting=check.Checker.inputs
[
  {"name": "diff", "type": "string", "required": true}
]
```

The rules are the system prompt. Write them as short, separate sentences: the model then names the number of the rule it means.

```text setting=check.Checker.system_prompt
You check the changes of a pull request against these rules and nothing else.
Rule 1: no debugging output (print calls, console logs) is left in the code.
Rule 2: a change of code in a folder src or of a function comes with a change of a test.
Rule 3: no password, key or token is written in the text.
Name the file and the rule for every problem. Do not praise. Do not suggest other changes.
```

```text setting=check.Checker.user_prompt
Here are the changes as a diff:

${input.diff}
```

The answer is a document with two fields, not free text ([The answer of an agent](agents-answer.md)). The node **Verdict** reads `ok`, the comment reads `problems`:

```json setting=check.Checker.answer_format
[
  {"name": "ok", "type": "boolean", "required": true, "description": "true when no rule is broken"},
  {"name": "problems", "type": "list", "description": "One text per broken rule: file, rule, what"}
]
```

### Definition Inspect

The **Trigger** has one required input:

```json setting=check.Trigger.inputs
[
  {"name": "number", "type": "text", "required": true, "description": "The number of the pull request"}
]
```

**Diff** (GitHub): resource **Pull request**, operation **Get PR diff** (stored as `Get pull request diff`). The output of the step is the diff as text.

```text setting=check.Diff.secret
GITHUB_TOKEN
```

```text setting=check.Diff.resource
Pull request
```

```text setting=check.Diff.operation
Get pull request diff
```

```text setting=check.Diff.repository
acme/tool
```

```text setting=check.Diff.number
${input.number}
```

**Judge** (Agent): the agent is **Checker**; **Inputs**. The value is the data `diff` of **Diff**, not its output: the output is kept in the run only up to 4 KiB, the data up to 48 KiB (see "When it fails"):

```text setting=check.Judge.inputs
diff = ${(Diff).data.diff}
```

**Verdict** (If): one condition of the type **String**. The agent's `ok` is `true` or `false`, and the reference gives that word ([If](node-if.md), [Conditions in detail](execution-nodes-conditions.md)):

```text setting=check.Verdict.conditions
all of
string | ${(Judge).data.ok} | equals | true
```

**Clean** and **Problems** (GitHub): resource **Issue**, operation **Create comment**, and the switch **Allow comments** on. A pull request is an issue to the comment operation of GitHub, so the number is the number of the pull request.

```text setting=check.Clean.secret
GITHUB_TOKEN
```

```text setting=check.Clean.resource
Issue
```

```text setting=check.Clean.operation
Create comment
```

```text setting=check.Clean.repository
acme/tool
```

```text setting=check.Clean.number
${input.number}
```

```json setting=check.Clean.allow_comments
true
```

```text setting=check.Clean.comment
The automatic check found no problem in the changes.
```

**Problems** has the same settings, with this text:

```text setting=check.Problems.secret
GITHUB_TOKEN
```

```text setting=check.Problems.resource
Issue
```

```text setting=check.Problems.operation
Create comment
```

```text setting=check.Problems.repository
acme/tool
```

```text setting=check.Problems.number
${input.number}
```

```json setting=check.Problems.allow_comments
true
```

```text setting=check.Problems.comment
The automatic check has remarks:

${(Judge).data.problems}
```

### Pipeline

```json setting=check-pipeline.Inspect.input_values
{"number": "9"}
```

## Example values

The pull request 9 of `acme/tool` changes one file:

```text example=check-diff app
diff --git a/src/sorter.py b/src/sorter.py
--- a/src/sorter.py
+++ b/src/sorter.py
@@ -10,3 +10,5 @@ def sort_photos(folder):
-    return sorted(files)
+    print("sorting", folder)
+    return sorted(files, key=taken_at)
```

The test runs it twice. In the first run the model gives this verdict:

```json example=check-verdict app
{"ok": false, "problems": ["src/sorter.py: rule 1, a print call is left in sort_photos.", "src/sorter.py: rule 2, the function changed and no test did."]}
```

In the second run it gives `{"ok": true, "problems": []}`.

## Expected result

The step **Diff** leaves the diff as its output and in its data. The agent's prompt holds it after the rules, which are the system prompt:

```text example=check-prompt app
Here are the changes as a diff:

diff --git a/src/sorter.py b/src/sorter.py
--- a/src/sorter.py
+++ b/src/sorter.py
@@ -10,3 +10,5 @@ def sort_photos(folder):
-    return sorted(files)
+    print("sorting", folder)
+    return sorted(files, key=taken_at)
```

The step **Judge** has the data `ok` and `problems`; **Verdict** leaves by **Not pass**. The comment that **Problems** wrote on the pull request:

```text example=check-comment app
The automatic check has remarks:

["src/sorter.py: rule 1, a print call is left in sort_photos.","src/sorter.py: rule 2, the function changed and no test did."]
```

A list in a reference is written as JSON text. In the second run **Verdict** leaves by **Pass** and **Clean** writes `The automatic check found no problem in the changes.`

## When it fails

The note of a failed run reads `"Inspect" failed: ` and the reason of the step ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `Create comment is off: turn on 'Allow comments' on the node` | The switch of **Clean** or **Problems** is off. | Turn it on in both nodes. |
| `Not found, or the token has no access: acme/tool` | The pull request number does not exist, or the token cannot see the repository. | Check the number and the rights of the token. |
| `The answer did not fit the answer format, also after one correction: 'ok' must be true or false` | The model gave `ok` as a word that is not true or false, twice. | Make the rules shorter; try a stronger model. |
| `"Inspect" failed: not_pass` | **Verdict** left by **Not pass** and that output is not connected. | Connect both outputs of the **If** node. |

**A big pull request is cut.** `${(Diff).data.diff}` holds at most 48 KiB of the diff, and `${(Diff).data.truncated}` is `true` when the rest was left out; the agent then checks only the start. `${(Diff).output}` would be worse: a reference to an output reads only its first 4 KiB and ends with the line `[output truncated]`. For a pull request over 48 KiB use one of the other ways below.

## Another way

**One file at a time.** **List PR files** gives the files of the pull request, each with its own changes, and a For Each node can run the agent once for each file ([GitHub, reading operations](node-github-read.md), [For Each](node-for-each.md)). The rules are then held against a small text each time, and the problems of every file carry their file name. It costs more model calls and is the better way for large pull requests.

**A rule that a program can check.** Rule 1 (no print call) does not need a model: a Code node can search the diff for it and an If node can decide, with no cost and the same answer every time ([The Code node](code-node.md)). Keep the agent for the rules that need understanding, such as "a change of a function comes with a test".

**The agent reads the repository itself.** With the [GitHub MCP tool](node-github-tool.md) the agent can open the files the diff names. Use it when the diff alone is not enough to judge a change.

## Related pages

[GitHub](node-github.md), [The answer of an agent](agents-answer.md), [Read GitHub issues and answer them](recipes-github-issues.md), [Worked examples and solution recipes](recipes.md).
