---
id: execution-nodes-failures
title: Failures and their kinds
summary: What a failed node leaves behind, the one list of failure kinds (error_kind) with what each keyword means, and how to branch on a kind with an If node.
order: 802
since: 0.1.0
tags: [error_kind, failure, reason, timeout, not_found, permission_denied, limit_reached]
---

# Failures and their kinds

[When a node or an action fails](actions-failures.md) explains what the settings **If the node fails** and **Retry on fail** do. This page is about what the failure itself says: a **reason** for people and a **kind** for conditions.

## What a failed node leaves behind

A node that failed leaves a result like a node that passed, with these facts:

| Field | Meaning | Read as |
|-------|---------|---------|
| `outcome` | `fail` | `${(Name).outcome}` |
| `reason` | A sentence for people. It changes with the wording and with the node; do not compare it in a condition. | `${(Name).reason}` |
| `error_kind` | One keyword from the list below. It never changes its meaning and is never translated; it is the empty text on a success. | `${(Name).error_kind}` |
| `data.error` | `message`, `mode` (the choice of **If the node fails**) and `node` | `${(Name).data.error.message}` |

A failure always has a kind: a failure that fits none of the other keywords gets `unknown`. A step in the history shows the kind as a label next to the reason.

**A condition that is not met is not a failure.** An If node whose conditions do not hold passes and leaves by **Not pass**. It fails only when it cannot decide, for example because a text is not a number. The same holds for a Switch with no matching case.

## The failure kinds

This is the whole list. A new keyword is added only when a failure that really exists fits none of these.

| Keyword | Label in the history | Meaning |
|---------|----------------------|---------|
| `result_missing` | No result | An agent did not report its result: it answered in text although its answer format asks for the report tool. |
| `result_invalid` | Result does not fit | The result does not fit the answer format, also after the one correction. |
| `script_failed` | Script failed | A command or script ran and reported failure: a non-zero exit code, or its result line said `ok` false. |
| `invalid_input` | Invalid input | A setting or a value the node was given cannot be used: empty, malformed, out of range, a reference that does not resolve. |
| `credentials_missing` | Credentials missing | A secret or a credential the node needs is not set or cannot be read. |
| `permission_denied` | Permission denied | The node or the service it called is not allowed to do this: HTTP 401 or 403, a switched-off kind, a refused login. |
| `not_found` | Not found | What the node was pointed at is not there: a file, a data source, a card, an HTTP 404 or 410. |
| `refused` | Refused | The service or the application said no for another reason: an HTTP 4xx, a SQL error, an address the node may not reach, a card that is archived. |
| `unavailable` | Not available | The service could not be reached or failed on its side: no connection, a network error, HTTP 5xx, 408 or 429. |
| `timeout` | Timeout | A time limit of the node or of its request was reached. |
| `budget_tokens` | Token budget used up | An agent used up its token budget (only with the agent setting On limit: Fail). |
| `budget_time` | Time limit reached | An agent used up the time of its node (only with the agent setting On limit: Fail). |
| `iterations_limit` | Round limit reached | An agent reached its limit of rounds (only with the agent setting On limit: Fail). |
| `stalled` | No progress | An agent made no progress: the same call with the same result again and again (only with the agent setting On limit: Fail). |
| `limit_reached` | Limit reached | A limit of a list or a loop was reached: too many items or rounds, a joined or collected text too long. |
| `unknown` | Unknown | A failure that fits no other keyword. |

## Branch on a kind

Because the kind is a plain text, an If node can read it. The node **Fill** below reads a variable that nothing has set and is set to **Continue**, so the run goes on. **Check** asks what kind of failure it was, and **Note** writes it down.

```text example=kind-branch
Trigger.out -> Fill.in
Fill.pass -> Check.in
Check.pass -> Note.in
Note.pass -> Output.pass
```

```text setting=kind-branch.Fill.fields
msg = Hello ${var.who}
```

```text setting=kind-branch.Check.conditions
all of
string | ${(Fill).error_kind} | equals | invalid_input
```

```text setting=kind-branch.Note.fields
kind = ${(Fill).error_kind}
```

The step **Note** ran, so **Check** left by **Pass**:

```text expected=kind-branch step=Note
{"kind":"invalid_input"}
```

When you type `${(Fill).error_kind}` into the value of a condition, the editor offers the keywords of this list for the other side of the comparison.

## Which keyword a node uses

- A command that exits with a code other than 0 is `script_failed`; one that runs too long is `timeout` ([Execute Command](node-code.md)).
- A setting that cannot be used, an empty command or an unreadable reference is `invalid_input`.
- A node that a switch of the instance has turned off, or a run that the operator forbids, is `permission_denied`.
- The **Postgres** node reports every failed connection as `unavailable`, a refused user or password too, although the table above names a refused login under `permission_denied`.
- A For Each or Repeat that reaches a limit of the list, the rounds or a text is `limit_reached`; a For Each that runs out of time is `timeout` ([For Each](node-for-each.md), [Repeat](node-repeat.md)).

Other kinds are described with the nodes that produce them (HTTP, Postgres, GitHub, agents).

Related pages: [When a node or an action fails](actions-failures.md), [If](node-if.md), [Typical mistakes and limits](actions-mistakes.md).
