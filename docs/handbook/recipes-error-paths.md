---
id: recipes-error-paths
title: "Recipe: handle failures with retry, an error output and a fallback"
summary: Build an action that retries a flaky web service, branches on the kind of failure, falls back to stored values when the service is down, reports every other failure on the card and ends as failed, and read what the execution shows.
order: 2340
since: 0.1.0
tags: [recipe, failure, retry, error output, error_kind, fallback, if, on fail]
---

# Recipe: handle failures with retry, an error output and a fallback

## Problem

A web service is not always there. Sometimes it answers `503` for a minute and then works again. Sometimes your key is wrong or the address has changed, and no waiting helps. You want the pipeline to treat these differently:

- a short outage is tried again by itself;
- a longer outage is not a reason to stop: the pipeline goes on with the last known value and says so;
- every other failure is written on the card as a comment and ends the run as failed, so that a person looks at it.

## Wanted result

For the service that answers `503, 503, 200` the run is `done` and the value is the live one. For a service that is down, the run is `done` with the stored value (`source` is `cache`). For a refused key the card gets the comment `Rate lookup failed (permission_denied): HTTP 401 is not an accepted status (200-299)` and the run is `failed`.

## Prerequisites

- The HTTP request node and its address rules: see [Fetch JSON from an external API](recipes-external-api.md). The service of this recipe needs no key.
- The words of failure: [When a node or an action fails](actions-failures.md) (the settings **If the node fails** and **Retry on fail**) and [Failures and their kinds](execution-nodes-failures.md) (the `error_kind` list).

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| HTTP request | node page of the HTTP request (chapter 10) | asks the service, with **Retry on fail** and an error output |
| If | [If](node-if.md) | tells an outage from every other failure |
| Edit Fields | [Edit Fields in three modes](edit-fields.md) | sets the live value or the stored value |
| Artifact | [Comments and card fields](passing-data-card.md) | writes the report of a failure |
| Output with **On Fail** | [The action editor](actions-editor.md) | ends the action as failed |

## The pipeline

One definition **Lookup**:

```text example=lookup
Trigger.out -> Fetch.in
Fetch.pass -> Live.in
Live.pass -> Output.pass
Fetch.fail -> Kind.in
Kind.pass -> Fallback.in
Fallback.pass -> Output.pass
Kind.not_pass -> Report.in
Report.pass -> Output.fail
```

In words: when **Fetch** passes, **Live** sets the value and the action passes. When **Fetch** fails (after its tries) it leaves by its second output, **On Fail**, into **Kind**. If **Kind** finds an outage it goes on with **Fallback** and the action passes. In every other case **Report** writes the comment and the action leaves by **On Fail** of the Output.

The pipeline has one stage **Check** with one action that runs **Lookup**:

```text example=check-pipeline
Trigger.out -> Check.start
Check.start -> Lookup.in
Lookup.pass -> Check.end
Check.end -> Complete.in
```

## Full configuration

Settings that are not named stay at their defaults.

### The node Fetch (HTTP request)

The method stays **GET**.

```text setting=lookup.Fetch.url
https://api.example.org/v1/rates?base=EUR
```

```json setting=lookup.Fetch.timeout_seconds
5
```

**If the node fails** is `Error output` (stored as `error_output`): the node gets its second output **On Fail**, which the pipeline above connects.

```text setting=lookup.Fetch.on_failure
error_output
```

**Retry on fail** is on, **Max. tries** 3 (the first try counts), **Wait between tries** 0 seconds (the test does not wait; in a real pipeline leave the default of one second or more, so that the service has time to come back):

```json setting=lookup.Fetch.retry
{"enabled": true, "max_tries": 3, "wait_ms": 0}
```

### The node Live (Edit Fields, mode Mapping)

```text setting=lookup.Live.fields
source = live
answer = ${(Fetch).output}
```

### The node Kind (If)

One condition of the type **String**: the kind of failure of **Fetch** equals `unavailable`. The kinds are in [Failures and their kinds](execution-nodes-failures.md).

```text setting=lookup.Kind.conditions
all of
string | ${(Fetch).error_kind} | equals | unavailable
```

### The node Fallback (Edit Fields, mode Mapping)

```text setting=lookup.Fallback.fields
source = cache
answer = {"base":"EUR","rates":{"USD":1.08}}
```

### The node Report (Artifact)

Resource **Comment**, operation **Add comment**:

```text setting=lookup.Report.operation
Add comment
```

```text setting=lookup.Report.text
Rate lookup failed (${(Fetch).error_kind}): ${(Fetch).reason}
```

### The Output

The switch **On Fail** is on: the Output has the second input that **Report** is connected to. The only output of the action is `source`:

```json setting=lookup.Output.outputs
[
  {"name": "source", "type": "text", "value": "${var.source}"}
]
```

### The action in the pipeline

The action keeps **If the action fails** at **Stop the run**: when **Lookup** ends at **On Fail**, the run ends as failed.

## Example values

The service is told what to answer, one case at a time. The first block is what it answers (the status of the first try, of the second, of the third; the last one is repeated), the body of a good answer is `{"base":"EUR","rates":{"USD":1.0832}}`:

```text example=flaky app
503, 503, 200
```

```text example=down app
503
```

```text example=refused app
401
```

```text example=moved app
404
```

| Case | The service answers | Meaning |
|------|---------------------|---------|
| `flaky` | `503`, `503`, then `200` | a short outage |
| `down` | `503` every time | a longer outage |
| `refused` | `401` every time | the key is refused |
| `moved` | `404` every time | the address is wrong |

## Expected result

### Flaky: the third try works

The run is `done`. The step **Fetch** passed, and it took 3 tries (**attempts** 3); the reasons of the two failed tries before the last, `HTTP 503 is not an accepted status (200-299)`, are in the detail of the step. The step **Live** has the live value:

```json expected-data=flaky step=Live
{"source": "live", "answer": "{\"base\":\"EUR\",\"rates\":{\"USD\":1.0832}}"}
```

### Down: the fallback

The run is `done`, and the step **Fetch** is red: it failed after 3 tries with the kind `unavailable`. **Kind** left by **Pass** and **Fallback** set the stored value:

```json expected-data=down step=Fallback
{"source": "cache", "answer": "{\"base\":\"EUR\",\"rates\":{\"USD\":1.08}}"}
```

The data of the failed step still holds what the service said and the failure, for a later node to read (`${(Fetch).data.error.message}`):

```json expected-data=down step=Fetch
{"status": 503, "content_type": "application/json", "truncated": false, "error": {"message": "HTTP 503 is not an accepted status (200-299)", "mode": "error_output", "node": "Fetch"}}
```

### Refused: a comment and a failed run

**Kind** left by **Not pass**, **Report** wrote the comment, and the action ended at **On Fail** of the Output:

```text expected=refused comments
Rate lookup failed (permission_denied): HTTP 401 is not an accepted status (200-299)
```

The run is `failed`. Its note names the action and quotes what the last node said, which is the output of **Report** and not the cause. The cause is in the comment, and in the step **Fetch**:

```text expected=refused note
"Lookup" failed: Comment added as Report
```

### Moved: the same path with another kind

```text expected=moved comments
Rate lookup failed (not_found): HTTP 404 is not an accepted status (200-299)
```

The 404 was tried three times as well. Retry does not look at the kind of failure: every failure is tried again until the tries are used up.

## When it fails

The note of a failed run reads `"Name" failed: ` and then a text, where `Name` is the action that failed. Open the execution to see the step that failed and its kind ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `"Lookup" failed: HTTP 503 is not an accepted status (200-299)` | **Fetch** failed and its output **On Fail** has no connection (or **If the node fails** is **Stop the run**), so the action ends as failed. | Connect **On Fail** of the node, and choose **Error output**. |
| `"Lookup" failed: not_pass` | **Kind** left by **Not pass** and that output has no connection. The text is the name of the port. | Connect both outputs of an If node ([If](node-if.md)). |
| `"Lookup" failed: Condition items[0]: ${(Fetsh).error_kind}: no node is named "Fetsh"` | A condition reads a node that does not exist (here a typo). **Kind** failed with the kind `invalid_input`. | Correct the name, or pick the node from the list the editor offers after `${`. |
| `Max. tries must be a whole number from 2 to 10 (the first try counts)` | **Retry on fail** was given 1 try. The editor refuses to save it. | Give it 2 to 10 tries, or switch retry off. |
| `HTTP 503 is not an accepted status (200-299) (continued through On Pass)` as the reason of **Fetch**, and the run `done` | **If the node fails** is **Continue**: the run goes on as if the node had passed, and **Live** then sets the value from an error text. | Use **Error output** for a node whose result the next node needs ([When a node or an action fails](actions-failures.md)). |

Three things to know about retry:

- **Every failure is tried again**, also the ones that cannot get better, such as a refused key or a wrong address: the cases `refused` and `moved` took three requests each. Keep the number of tries and the wait small.
- **A write can happen twice.** Retrying a request that changes something at the service (POST, PUT, DELETE) can do it twice if the first try was done but its answer was lost. Retry reads, not writes.
- **The wait is a real wait.** The test waits 0 seconds; the default is one second, and all waits of one node together may be at most 30 minutes.

## Another way

**The pipeline decides, not the definition.** Instead of branching inside the definition, let the action fail and let the pipeline take another path. The definition **Ask** only asks the service (retry on, **If the node fails** left at **Stop the run**):

```text example=ask
Trigger.out -> Fetch.in
Fetch.pass -> Output.pass
```

The node **Fetch** has the url and the **Retry on fail** of **Lookup**. The definition **Notify** takes the reason as an input and writes it on the card:

```text example=notify
Trigger.out -> Say.in
Say.pass -> Output.pass
```

```json setting=notify.Trigger.inputs
[
  {"name": "reason", "type": "text", "required": true}
]
```

```text setting=notify.Say.operation
Add comment
```

```text setting=notify.Say.text
The rate service did not answer: ${input.reason}
```

In the stage, the action **Ask** has **If the action fails** set to **Error output**: it gets a second output **On Error**, which leads to the action **Notify**. Both actions then go on to the end of the stage:

```text example=two-actions
Trigger.out -> Check.start
Check.start -> Ask.in
Ask.pass -> Check.end
Ask.error -> Notify.in
Notify.pass -> Check.end
Check.end -> Complete.in
```

```text setting=two-actions.Ask.on_failure
error_output
```

The action **Notify** reads the message of the failed action:

```json setting=two-actions.Notify.input_values
{"reason": "${node:Ask.data.error.message}"}
```

For a service that answers `503` every time the run is `done` and the card has the comment:

```text expected=two-actions comments
The rate service did not answer: HTTP 503 is not an accepted status (200-299)
```

The retry belongs to the node: the service got three requests before the action failed, and the action takes the reason of the node that failed.

Use this form when the same failure has to be handled in the same way after several definitions, or when the recovery is itself an action that other pipelines use ([When a node or an action fails](actions-failures.md)). Use the first form (the branch inside the definition) when the recovery depends on what the node said, as here on the kind of failure, because only inside the definition do you have an If node between the failure and the next step.

## Related pages

[When a node or an action fails](actions-failures.md), [Failures and their kinds](execution-nodes-failures.md), [If](node-if.md), [Fetch JSON from an external API](recipes-external-api.md), [Worked examples and solution recipes](recipes.md).
