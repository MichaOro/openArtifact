---
id: llm-providers-errors
title: When a request fails
summary: What an Agent node does when the model server fails (retries, waits, time limits), the messages of the provider with their cures, the tokens a run counts, and what OpenArtifact does not do (no fallback, no prices).
order: 1330
since: 0.1.0
tags: [error, retry, rate limit, timeout, tokens, usage, fallback]
---

# When a request fails

An Agent node asks the model server one or more times (one request for every round of its loop, see [The loop of an agent](agents-loop.md)). This page says what happens when a request does not succeed, which messages you can read and what they mean, and which numbers are kept.

## Retries

A request is **tried again** after a failure that can pass, and **not** after one that cannot.

| What went wrong | Tried again? |
|---|---|
| A network error (the connection failed or broke) | Yes |
| A timeout of the request | Yes |
| HTTP `408`, `429` and every `5xx` | Yes |
| HTTP `400`, `401`, `403`, `404` and every other `4xx` | No: the node fails at once |
| An answer that is not an OpenAI chat answer | No |

- The number of **Retries** is a setting of the agent and of the node: 0 to 4, default 3. So a request is made at most 4 times.
- The waits before the retries are **3, 10, 30 and 60 seconds**. A `Retry-After` header of a `429` (seconds or a date, at most one hour) replaces the wait.
- The **Request timeout** (1 to 300 seconds, default 60) is for one attempt. After a timeout the next attempt gets **1.5 times as long** (at most 300 seconds): a model that did not answer a long prompt in 60 seconds will not in the same time again.
- The **Time limit** of the node (1 to 1800 seconds, default none) covers all attempts and waits. An attempt gets at most what is left, and a wait that does not fit is not started.
- Stopping the run ends a request or a wait at once.

When the last attempt fails, the node fails with the message of the last one. Every attempt is kept in the step (**Attempts**: number, duration, HTTP status, error, the wait that followed).

## The messages

The node fails with `HTTP STATUS: ` and a short text, followed by the words of the provider when it sent any. These are the texts OpenArtifact adds:

| Status | Text | Usual cause |
|---|---|---|
| 400 | `the provider rejected the request` | The request is too long, a setting the model does not accept, a tool the model cannot use. |
| 401 | `the provider did not accept the API key` | A wrong or revoked key. |
| 403 | `the provider refused the request (the key has no access)` | The key may not use this model. |
| 404 | `not found (check the address and the model)` | A wrong address or a model id the server does not know. |
| 408 | `the provider timed out` | The server gave up. |
| 429 | `rate limited` | Too many requests or tokens in a time, or a limit of the account. |
| 5xx | `the provider failed` | The server is down or overloaded. |
| any other 4xx | `the provider rejected the request` | Whatever the provider says after it. |

```text expected=err-401
HTTP 401: the provider did not accept the API key: bad key
```

```text expected=err-404
HTTP 404: not found (check the address and the model): model not found
```

```text expected=err-400
HTTP 400: the provider rejected the request: context too long
```

A request that fails again and again says so at its end:

```text expected=err-429-gave-up
HTTP 429: rate limited: Rate limit reached (gave up after 4 attempts)
```

A server that answers too slowly:

```text expected=err-timeout
Timeout after 1 s
```

When a wait would not fit the time limit of the node, the request is not tried again:

```text expected=err-wait-too-long
Timeout after 1 s; not tried again: the wait of 3 s does not fit the time limit of 1 s
```

Other messages of this family: `The request failed (NAME)` (a network error), `The address of the provider is not valid`, `The answer of the provider is larger than the limit`, and, when the server answers 200 with something that is not a chat completion:

```text expected=err-no-choices
The answer is not an OpenAI-compatible chat completion (no choices)
```

A key that does not exist in the secret store fails the node **before** any request:

```text expected=err-secret
Secret LLM_KEY does not exist
```

**Cures.** `401` and `403`: change the key (under the credentials, then **Test** on the provider). `404`: check the model id on the model list. `429`: wait, use a model with a larger limit, give the agent fewer or smaller tool results, or raise **Retries** so that the waits grow. `400` with a long prompt: fewer tools, a lower **Tool result limit**, a model with a larger window. `5xx` and timeouts: try again later, raise the **Request timeout**.

## What the run does with a failure

- The step fails with the reason above and an **error kind** that a later node can test with `${(Agent).error_kind}`: `permission_denied` (401, 403), `not_found` (404), `unavailable` (408, 429, 5xx, no connection), `timeout`, `refused` (every other 4xx and an answer that is not a chat answer).
- **If the node fails** decides what follows: **Stop the run** (default), **Continue** through On Pass with the error as data, or **Error output** through On Fail ([The agent node](node-agent.md)). **Retry on fail** repeats the whole node, not only the request.
- When the failure comes **after tools ran** (a request that fails for good in a later round), the agent gets one more request from a shorter conversation to write its answer from what it found; only when that fails too does the node fail, with both reasons ([The loop of an agent](agents-loop.md)).

## What OpenArtifact does not do

- **No switch to another model yet.** A **Fallback model** can be set ([Models and how one is chosen](llm-providers-models.md)), but a run does not use it after a failure yet: it never tries another model or another provider. A node that cannot use its model fails; so you see the problem instead of an answer from a model you did not choose.
- **No rate limit of its own.** Requests are sent when the run asks for them. Waiting is only the retry after a `429` or `5xx`.
- **No prices.** It does not know what a token costs and records no costs, balances or credit of a provider.
- **No streaming.** The answer arrives as a whole.

## Tokens

The step of an Agent node shows the tokens the **provider reported**:

```text expected-data=usage
{"completion_tokens": 7, "prompt_tokens": 11, "total_tokens": 18}
```

- With tools, every round is one request: the step lists each one (`detail.turns`: the prompt tokens, the completion tokens and, only when the provider says, the **cached** tokens), and the total is their sum.
- A server that reports no usage leaves the numbers empty (`null`), never 0.
- The **Token budget** of the agent (1000 to 10000000, default none) stops a run that uses more: see [The loop of an agent](agents-loop.md).
- A later node reads them as `${(Agent).data.usage.total_tokens}`.

An answer that the model had to cut because of its own token limit (**Max tokens**, or the limit of the model) is a success with a note in the step:

```text expected=note-length
Note: the model stopped at its token limit, the answer may be incomplete
```

## Limits

- At most 4 retries, waits of 3 to 60 seconds, a request timeout of at most 300 seconds, a time limit of at most 1800 seconds.
- A provider answer is read up to a size limit (`The answer of the provider is larger than the limit`).
- Only the OpenAI chat format is understood.

## Related pages

- [Adding a provider](llm-providers-setup.md) and [Models and how one is chosen](llm-providers-models.md).
- [Agents and prompts](agents-and-prompts.md), section "Limits and cost".
