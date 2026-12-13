---
id: recipes-external-api
title: "Recipe: fetch JSON from an external API"
summary: Ask a web service for JSON with an HTTP request node, turn the answer into variables, pick single values out of it and write them on the card.
order: 2320
since: 0.5.0
tags: [recipe, http request, api, json, secret, edit fields, comment]
---

# Recipe: fetch JSON from an external API

## Problem

A web service has the number you need, and it answers in JSON: an object with nested objects and lists. You want to ask it from a pipeline, keep two or three values of the answer and use them in later nodes. Here the service is an exchange-rate API that wants a stored access key, and the values are the rates for the dollar and the pound.

## Wanted result

After one start the card has the comment `1 EUR = 1.0832 USD and 0.8561 GBP (Example Rates, 2026-12-07)`. The variables `usd`, `gbp`, `provider` and `when` hold the single values and are there for every later node.

## Prerequisites

- An access token for the instance and a stored secret named `RATES_TOKEN` with the key of the service: **Settings > Credentials**. A secret can only be stored on an instance that has an access token; without one the application refuses to save it. Ask the person who runs the instance.
- The service must be reachable from the instance. An address on a private network (such as `192.168.1.20` or `localhost`) is refused unless the operator allows it.
- Nothing else: the HTTP request node needs no runner.

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| Edit Fields | [Edit Fields in three modes](edit-fields.md) | sets the question (`base`, `symbols`) and reads the JSON of the answer |
| HTTP request | [HTTP request](node-http.md) | sends the request |
| Artifact | [Comments and card fields](passing-data-card.md) | writes the result as a comment |

## The pipeline

One action definition **Rates**:

```text example=rates
Trigger.out -> Ask.in
Ask.pass -> Fetch.in
Fetch.pass -> Parse.in
Parse.pass -> Pick.in
Pick.pass -> Note.in
Note.pass -> Output.pass
```

Put it into a pipeline with one stage and one action that runs **Rates** (see [Getting started](getting-started.md)):

```text example=rates-pipeline
Trigger.out -> Lookup.start
Lookup.start -> Rates.in
Rates.pass -> Lookup.end
Lookup.end -> Complete.in
```

## Full configuration

**Ask** (Edit Fields, mode Mapping), field **Fields**. These are the parts of the question that change; the node **Fetch** reads them:

```text setting=rates.Ask.fields
base = EUR
symbols = USD,GBP
```

**Fetch** (HTTP request). The method stays **GET**. The setting **If the node fails** stays **Stop the run**, **Success status** stays `200-299`.

```text setting=rates.Fetch.url
https://api.example.org/v1/rates?base=${var.base}&symbols=${var.symbols}
```

```text setting=rates.Fetch.headers
Accept: application/json
Authorization: Bearer ${secret:RATES_TOKEN}
```

```json setting=rates.Fetch.timeout_seconds
10
```

The field **Body** stays empty: a GET sends none.

**Parse** (Edit Fields, mode Mapping). The row has the type **JSON**, so the text of the answer becomes an object that the next node can read into:

```text setting=rates.Parse.fields
reply: json = ${(Fetch).output}
```

**Pick** (Edit Fields, mode Mapping). Each row reads one value by its path:

```text setting=rates.Pick.fields
usd = ${var.reply.rates.USD}
gbp = ${var.reply.rates.GBP}
provider = ${var.reply.provider.name}
when = ${var.reply.date}
```

**Note** (Artifact): resource **Comment**, operation **Add comment**:

```text setting=rates.Note.operation
Add comment
```

```text setting=rates.Note.text
1 ${var.base} = ${var.usd} USD and ${var.gbp} GBP (${var.provider}, ${var.when})
```

## Example values

The service answers a request for `base=EUR` and `symbols=USD,GBP` with status 200, the content type `application/json` and this body:

```json example=answer app
{"base":"EUR","date":"2026-12-07","rates":{"USD":1.0832,"GBP":0.8561},"provider":{"name":"Example Rates","plan":"free"}}
```

The secret `RATES_TOKEN` holds `k-live-123`.

## Expected result

The request the node sent (the test records it; the page shows it as the service saw it):

```text example=rates-request
GET /v1/rates?base=EUR&symbols=USD%2CGBP
Host: api.example.org
Accept: application/json
Authorization: Bearer k-live-123
```

Look at the comma in `symbols`: a value that comes from a reference is **percent-encoded** in the URL, so the comma of `USD,GBP` is sent as `%2C`. The service decodes it. Text you type into the field **URL** yourself is sent as typed.

The step **Fetch**: its output is the body as the service sent it, and its data holds the status and the content type.

```json expected-data=rates step=Fetch
{"status": 200, "content_type": "application/json", "truncated": false}
```

The step **Pick**:

```text expected=rates step=Pick
{"usd":"1.0832","gbp":"0.8561","provider":"Example Rates","when":"2026-12-07"}
```

And the comment on the card:

```text expected=rates comments
1 EUR = 1.0832 USD and 0.8561 GBP (Example Rates, 2026-12-07)
```

## When it fails

The note of a failed run reads `"Rates" failed: ` and the reason of the step that failed; open the execution to see the step and its kind of failure ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Kind | Cause | What to do |
|--------------|------|-------|------------|
| `HTTP 401 is not an accepted status (200-299)` | `permission_denied` | The service refused the key (also 403). | Check the secret `RATES_TOKEN` in **Settings > Credentials**, and the header line. |
| `HTTP 404 is not an accepted status (200-299)` | `not_found` | The address or a part of it is wrong (also 410). | Compare the URL with the documentation of the service. |
| `HTTP 503 is not an accepted status (200-299)` | `unavailable` | The service has a problem of its own (also 5xx, 408 and 429). | Try again later, or switch on **Retry on fail** ([When a node or an action fails](actions-failures.md)). |
| `Secret RATES_TOKEN does not exist` | `credentials_missing` | The header names a secret that is not stored. | Store it under that exact name. |
| `The address is not allowed (private network address)` | `refused` | The URL points to your own network or `localhost`. | Use a public address, or ask the operator to allow private networks. |
| `The URL is empty` | `invalid_input` | The field **URL** has no text. | Write the address. |
| `${var.nothing}: variable 'nothing' is not set` | `invalid_input` | A reference in the URL reads a variable that no node has set. | Set it in an earlier node, or correct the name. |
| `Only http and https addresses are allowed` | `invalid_input` | The address starts with another scheme. | Use `https://`. |
| `Field 'reply' (json): '<html><body>Please sign in</body></html>' is not valid JSON` | `invalid_input` | The step **Parse** got text that is not JSON: an error page of the service (with the status 200), or an answer the node cut (see below). | Look at the output of **Fetch** in the execution. |
| `Field 'gbp': ${var.reply.rates.GBP}: the variable 'reply' has no 'GBP'` | `invalid_input` | The answer has no such key (the service left it out). | Look at the output of **Fetch**; ask for the symbol, or read the key in a node that can cope with its absence (a Code node). |

**A body cut by the node cannot be parsed.** `${(Fetch).output}` is the whole body, however long. The node itself cuts a body at its size limit (1 MiB by default) and marks it with `[response truncated]` and `data.truncated` is `true`: that text is cut in the middle and the **Parse** node fails with the last message of the list above (the first 40 characters of the body are in it). Ask the service for less (fewer symbols, a `fields` parameter, a smaller page), so that the answer fits.

A secret can only be used in the URL (path and query), the headers and the body of the HTTP request node. In a field of an Edit Fields node it is refused when you save ([Where references work](expressions-where.md)).

## Another way

**A Code node reads the JSON and calculates.** When you need more than a single value, for example the price of the pound in dollars, a script is shorter than rows of references. It replaces **Parse** and **Pick**; it reads the output of **Fetch** from `context["nodes"]`, which holds the first 4 KiB of an output ([The Code node](code-node.md)); for a longer body use the two Edit Fields nodes above, whose reference reads the whole body:

```text example=rates-code
Trigger.out -> Ask.in
Ask.pass -> Fetch.in
Fetch.pass -> Read.in
Read.pass -> Note.in
Note.pass -> Output.pass
```

```python example=read-rates app
import json

reply = json.loads(context["nodes"]["Fetch"]["output"])
usd, gbp = reply["rates"]["USD"], reply["rates"]["GBP"]
result = {"data": {"gbp_in_usd": round(usd / gbp, 4), "date": reply["date"]}}
```

```text setting=rates-code.Note.text
1 GBP = ${(Read).data.gbp_in_usd} USD (${(Read).data.date})
```

The nodes **Ask** and **Fetch** are those above. The comment is:

```text expected=rates-code comments
1 GBP = 1.2653 USD (2026-12-07)
```

The Code node is better when the answer has a shape that rows cannot follow (a list of objects to loop over, a value that may be missing) or when a number has to be calculated. It needs a runner; the two Edit Fields nodes do not. Edit Fields is better when you only pick values: it shows every path in the editor and the failure names the path.

**An agent reads the page.** An agent with the HTTP Request tool opens an address it chooses and reads the text back ([Agents and prompts](agents-and-prompts.md)). Use it when you do not know the address in advance, for example a page a person pasted into the card. It is the wrong tool for this recipe: the tool only reads (`GET` or `HEAD`), cannot send a header, a body or a secret, and an agent costs a model call for what two nodes do for free.

**A second request.** To use a value of the answer in the next request, put it into the URL of a second HTTP request node: `https://api.example.org/v1/history?date=${var.when}`. The value is put in percent-encoded.

## Related pages

[Variables and references](variables-and-references.md), [Where references work](expressions-where.md), [Passing JSON from node to node](recipes-json-between-nodes.md), [Worked examples and solution recipes](recipes.md).
