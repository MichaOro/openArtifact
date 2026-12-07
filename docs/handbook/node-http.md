---
id: node-http
title: HTTP request
summary: The HTTP request node sends one request to a web address and hands back the status and the body; settings, secrets in headers, the guard against internal addresses, limits and typical messages.
order: 1020
since: 0.1.0
tags: [http, request, api, webhook, secret, header, body, status, timeout]
---

# HTTP request

The **HTTP request** node sends one request to a web address and hands back what the answer said: the status, the type of the content and the body. It is in the group **Core** of the + menu and is stored as the kind `http`. It is the general way for an action to talk to a web service: read a price list, post a message to a hook, call an API that has a plain address.

## When to use it

- Use **HTTP request** for any service that has an address and no node of its own: a REST API, a webhook, a status page.
- Use the [GitHub](node-github.md) node for GitHub. It knows the operations, builds the address for you, checks the values and keeps the useful facts of GitHub's large answers; with HTTP request you would do all that yourself.
- Give an **agent** a tool when the agent should decide whether and how to call the service. An HTTP request node always makes the request you wrote, once.
- Use a database node ([Postgres](node-postgres.md)) for a database: a web address does not reach one.

## Before you start

Nothing is needed for a public address. For a service that wants a token, store the token once as a secret and write `${secret:NAME}` in the headers, the body or the path or query of the address ([Variables and references](variables-and-references.md), section "Secrets"). The token is never stored in the node: the node keeps the name. A reference is not allowed in the scheme or the host of the address.

The operator of the instance decides which addresses may be called at all: addresses inside your own network are refused unless the operator allows them ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)).

## Settings, ports and result

<!-- node-reference: http -->
Found in the + menu under Core.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Method | `method` | choice: `GET`, `POST`, `PUT`, `PATCH`, `DELETE` | GET | Core | — |
| URL | `url` | text | empty | Core | Use ${secret:NAME} for a stored secret and ${node.NAME.output} or ${var.NAME} for the result of an earlier node or a variable in the path or the query (replaced text is percent-encoded there); not in the scheme or host. May hold references. |
| Headers | `headers` | text, several lines | empty | Core | One 'Name: value' per line, stored in plain text: put a secret in as ${secret:NAME}, for example 'Authorization: Bearer ${secret:API_TOKEN}'. ${node.NAME.output} and ${var.NAME} insert an earlier result or variable. May hold references. |
| Body | `body` | text, several lines | empty | Core | Sent as it is, stored in plain text: use ${secret:NAME} for a secret. ${node.NAME.output}, ${node.NAME.data.key} and ${var.NAME} insert earlier results (NAME: the node's name, \_ for spaces). May hold references. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 120 | 30 | Optional | — |
| Success status | `success_status` | text, up to 100 characters | 200-299 | Advanced | Comma-separated codes or ranges, for example 200-299, 404. |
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
- Keys of its data that the editor suggests when you write a reference to it: `status`, `content_type`, `truncated`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

The setting **Method** offers GET, POST, PUT, PATCH and DELETE. The result of the node is more than the list above shows: the node always leaves `status`, `content_type` and `truncated` in its data (see below).

## Step by step

1. Add **HTTP request** from the group Core and connect it between two nodes.
2. Choose the **Method** and write the **URL**. Use `${card.number}`, `${var.NAME}` or `${(Node).output}` in the path or the query: the value is percent-encoded there, so it cannot change the shape of the address.
3. Add **Headers**, one `Name: value` per line. `Authorization: Bearer ${secret:SHOP_TOKEN}` sends a stored token. The headers `Host`, `Content-Length`, `Transfer-Encoding` and `Connection` cannot be set.
4. For POST, PUT or PATCH write the **Body**. It is sent as typed, in UTF-8; the node does not add a `Content-Type`, so add the header yourself for JSON.
5. Decide what counts as success in **Success status** (Advanced): by default every code from 200 to 299. `200-299, 404` also accepts "not found" as an answer.
6. Connect **On Pass**. Choose **If the node fails** for the failing case ([When a node or an action fails](actions-failures.md)).

## What the node leaves

| What | Content | Read as |
|------|---------|---------|
| Output | The body of the answer as text (UTF-8, unreadable bytes replaced). When it was cut at the limit, the text ends with a line `[response truncated]`. | `${(Lookup).output}` |
| `data.status` | The number of the status, for example `200`. | `${(Lookup).data.status}` |
| `data.content_type` | The `Content-Type` header of the answer, or null when there is none. | `${(Lookup).data.content_type}` |
| `data.truncated` | `true` when the body was cut at the size limit. | `${(Lookup).data.truncated}` |

The node does not parse the body. To read a field of a JSON answer, pass the output to a node that parses it ([Variables and references](variables-and-references.md), section on JSON). A status that is not accepted does not stop the data from being there: the failed step still has `status` in its data, so an **Error output** branch can read it.

## Example: look up an item with a token

The action reads the item whose number is the number of the card and sends a stored token. The made-up service answers with JSON. The first block is the action, the others are the settings of the node **Lookup**.

```text example=http-get
Trigger.out -> Lookup.in
Lookup.pass -> Output.pass
```

The URL of the node **Lookup**. `${card.number}` is the number of the card the run is for:

```text setting=http-get.Lookup.url
https://shop.example.org/items/${card.number}
```

Its headers. `SHOP_TOKEN` is a stored secret; the value never appears in the step, and a result that would show it shows `***`:

```text setting=http-get.Lookup.headers
Authorization: Bearer ${secret:SHOP_TOKEN}
Accept: application/json
```

The output of the step is the body of the answer:

```text expected=http-get step=Lookup
{"id":1,"name":"Widget","stock":3}
```

And its data, read as `${(Lookup).data.status}` and so on:

```json expected-data=http-get step=Lookup
{"content_type": "application/json", "status": 200, "truncated": false}
```

## Example: post a JSON body

The node **Order** has the method POST. The body holds two references; they are put in as text, so a title that holds a double quote or a line break would break the JSON. When the text can be anything, build the body with a [Code](node-script.md) node or [Edit Fields](edit-fields.md) in JSON mode and pass its output with `${(Build).output}`.

```text example=http-post
Trigger.out -> Order.in
Order.pass -> Output.pass
```

```text setting=http-post.Order.url
https://shop.example.org/orders
```

```text setting=http-post.Order.headers
Content-Type: application/json
Authorization: Bearer ${secret:SHOP_TOKEN}
```

```text setting=http-post.Order.body
{"title": "${card.title}", "number": ${card.number}}
```

For the card "Write the release notes" the service answered with status 201, which is inside 200-299, and the output is:

```text expected=http-post step=Order
{"created":true,"title":"Write the release notes","number":1}
```

## Example: a status that is not accepted

The address below answers 404. The node fails; the reason names the status and the accepted range, and the failure kind is `not_found` ([Failures and their kinds](execution-nodes-failures.md)).

```text example=http-missing
Trigger.out -> Missing.in
Missing.pass -> Output.pass
```

```text setting=http-missing.Missing.url
https://shop.example.org/items/missing
```

```text setting=http-missing.Missing.headers
Authorization: Bearer ${secret:SHOP_TOKEN}
```

```text expected-error=http-missing step=Missing
HTTP 404 is not an accepted status (200-299)
```

With **Success status** `200-299, 404` the same answer passes and its body is the output. A redirect (status 301, 302 and so on) is never followed: it is a status like any other, and `data.status` is the status.

## The guard on the way out

Every request goes through the same guard ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)): only `http` and `https`, no user name or password in the address, the host name is looked up by the application, every address it gives must be allowed, and the connection goes to that checked address. No redirect is followed and no proxy of the environment is used. The time limit is **Timeout (seconds)**, 1 to 120, 30 by default; the size limit is the one of the instance, 1 MiB by default.

## Typical mistakes

The reason is what the step shows. A kind in brackets is the failure kind.

| What you see | Why | Cure |
|--------------|-----|------|
| `The URL is empty` | The URL setting is empty (`invalid_input`). | Write the address. |
| `Only http and https addresses are allowed` | The address starts with something else, such as `ftp://`. | Use `http://` or `https://`. |
| `The address has no host` | There is nothing between `://` and the first `/`. | Write the host name. |
| `The address must not contain a user name or password` | `https://user:pw@host/` is refused, so that a password is not stored in the node. | Send the login in a header with `${secret:NAME}`. |
| `Header line 1 is not 'Name: value'` | A header line has no colon or an invalid name. | One `Name: value` per line. |
| `The header 'Host' cannot be set` | Also `Content-Length`, `Transfer-Encoding` and `Connection`. | Leave them out; the node sets them. |
| `Use status codes or ranges such as '200-299, 404'` | **Success status** is not a list of codes or ranges. | Write codes from 100 to 599, a range upwards. |
| `A secret reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address` | `${secret:NAME}` stands in the host. | Write the host as text. |
| `a ${node...}, ${var...}, ${card...} or ${now} reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address` | The same for the other references. | Write the host as text. |
| `A value put into the path of the URL may not be '.' or '..'` | A reference filled a whole path part with `.` or `..`. | Check the value before the call. |
| `HTTP 404 is not an accepted status (200-299)` | The service answered with a status that **Success status** does not list. The kind follows the status: 401 and 403 `permission_denied`, 404 and 410 `not_found`, 408, 429 and 5xx `unavailable`, all others `refused`. | Read the body of the step, or accept the status when it is an answer you want. |
| `Timeout after 1 s` | No complete answer within **Timeout (seconds)** (`timeout`). | Raise the timeout (up to 120) or ask for less. |
| `The connection failed (ConnectError)` | No checked address of the host took the connection (`unavailable`). | Check the host and port. |
| `Secret SHOP_TOKEN does not exist` | A `${secret:NAME}` names a secret that is not stored (`credentials_missing`). Also `Secret NAME is switched off`. | Store or switch on the secret. |

The messages about addresses that are not allowed are in [The guard of outgoing requests](integration-nodes-outgoing-guard.md).

## Limits

| Limit | Value |
|-------|-------|
| Timeout | 1 to 120 seconds, default 30. It covers the look-up of the host, the connection and the whole answer. |
| Size of the answer | The instance limit, 1 MiB by default (the operator can set it from 1 KiB up). The rest is dropped, `data.truncated` is `true` and the output ends with `[response truncated]`. |
| Status | One request, no redirect, one try (use **Retry on fail** to try again; a request that writes can then happen twice). |
| Body, headers | As long as the setting allows; the answer is read without compression. |

Related pages: [The guard of outgoing requests](integration-nodes-outgoing-guard.md), [GitHub](node-github.md), [Variables and references](variables-and-references.md), [Failures and their kinds](execution-nodes-failures.md), [Dry run and observe mode](pipelines-dry-run.md) (a node with a method other than GET is skipped in a dry run).
