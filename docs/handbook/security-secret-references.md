---
id: security-secret-references
title: Secrets in references
summary: How a node uses a stored secret without ever holding it, where the reference ${secret:NAME} works and where it is refused, how every trace of the value is replaced by three asterisks, why a plain-text secret is refused when you save and publish, and what a replaced value means for a run that is going on.
order: 2130
since: 0.1.0
tags: [secret, reference, masking, plain text, publish, rotation, http, headers, asterisks]
---

# Secrets in references

A node never holds a secret. It holds the **name** of one, and the application puts the value in only at the moment the node runs. This page explains the reference `${secret:NAME}`, what the application does to keep the value out of results, and what it refuses.

## Where `${secret:NAME}` works

A reference works in exactly one kind of node: in the **URL** (path and query only), the **Headers** and the **Body** of the **HTTP request** node ([HTTP request](node-http.md)). `NAME` is a capital letter, then capitals, digits and underscores, up to 64 characters in all.

Everywhere else a secret is used by **name** in a setting that says so (**Connection secret**, **Token secret**, **Secrets**, a credential field; see [Credential types](security-credential-types.md)). In any other setting a reference is refused when you save it:

| Setting | Message |
|---------|---------|
| The scheme or host of an address | `A secret reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address` |
| The values of a Postgres statement, a GitHub text, a repository, a file path | `${secret:NAME} cannot be used in this setting: a secret is not a value of the run` |
| A condition | `${secret:NAME} cannot be used in a condition: a branch could reveal the secret`, after the name of the setting and the place, such as `'Conditions': items[0]:` |
| A list to split or join | `${secret:NAME} cannot be used here: the list is data that later nodes and the history show` |
| A field of Edit Fields | `${secret:NAME} cannot be a field: a variable is plain data that later nodes and the history show` |
| A badly written name | `A secret reference must look like ${secret:NAME} with NAME in capitals, digits and underscores, starting with a letter` |

The reason behind all of them: a value that enters the run as data is shown by every later step and kept in the history. A secret must stay outside the data of the run. The reference is replaced in one pass, so a response that contains the text `${secret:X}` stays that text.

In the URL the value is **percent-encoded** when it is put in; in headers and body it is put in as it is.

## What is masked

After a node that used a secret has run, the application searches its result for the value and replaces every hit with `***`. It does so in the **output**, the **reason** of a failure, the **data**, the **variables** the node sets, and what the node hands over to others. The log lines of the application are masked the same way while the node runs, and so are the turns of an agent that is kept for the trace.

The search is by value, in the forms a value usually takes on the way. For the value `p@ss word`:

| Form | Looks like |
|------|-----------|
| As it is | `p@ss word` |
| Percent-encoded | `p%40ss%20word` |
| Form-encoded (plus for a space) | `p%40ss+word` |
| Base64, standard or URL-safe, with or without the `=` padding | `cEBzcyB3b3Jk` |
| Escaped for JSON | the same text as in a JSON string |

### Example: the header that comes back

A service that echoes the header it received is asked with a stored secret `ECHO_KEY`. The step shows the answer, and the secret is gone from it:

```text example=secret-echo
Trigger.out -> Call.in
Call.pass -> Output.pass
```

```text setting=secret-echo.Call.url
https://echo.example.org/headers
```

```text setting=secret-echo.Call.headers
Authorization: Bearer ${secret:ECHO_KEY}
```

The output of the step **Call**:

```text expected=secret-echo step=Call
{"authorization":"Bearer ***"}
```

### What masking cannot do

Masking is a safety net, not a promise. It cannot find a value that was changed on the way (hashed, reversed, cut into pieces, written one character per line). A node that may read a secret can always send it somewhere on purpose, so give a secret only to nodes you trust and only to services you want to call.

## Plain text is refused

A key typed into a node would be saved in the draft, shown in the editor, copied into every version and visible to everyone who opens the pipeline. The application therefore looks for secrets in the settings of a node in three places.

**When you save a setting.** A text with the shape of a well-known token is refused. The shapes are: a GitHub token (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_` or `github_pat_`), a key of the form `sk-...`, an AWS access key id, a Slack token, a Google API key and a private key block. The message names the setting and the kind, never the text:

```text message=plain-save
'Headers' looks like a GitHub token written in plain text: keep it in the credential store (Settings, Credentials) and refer to it with ${secret:NAME} or a credential field
```

**When you publish.** The check looks again at the whole draft ([Versions of an action definition](actions-versions.md), [Versions of a pipeline](pipelines-versions.md)). It refuses, for good, a text with such a shape and a text that contains the **value of a stored credential** (values of 8 characters or more). **Publish anyway** does not help; the window says `A secret is written in plain text`. Through the API the answer is status 409 with the code `secret_in_plaintext` and the text:

```text message=plain-publish
1 secret(s) are written in plain text in the draft: use a stored credential (${secret:NAME} or the credential field of the node) and publish again
```

The check names the field: `the field 'headers' contains the value of the credential 'SHOP_KEY': use a reference (${secret:SHOP_KEY}) instead`.

**As a warning.** In the HTTP request, Execute Command and Code nodes (and some tools) the check also warns about a line `Authorization: Bearer <long token>` and about `password=...`, `api_key=...`, `token=...` with a value of 8 or more characters. This warning can be confirmed with **Publish anyway**, because a script may have such a line for good reasons. Placeholders (`xxxx`, `changeme`, `<token>`, `your-token`, `example`) and references are not flagged.

The assistant follows the same rules: it does not set a credential field, and it refuses a text with a secret in it.

## Rotation: what a run that is going on uses

A value is read from the store when the **node starts**, not when the pipeline starts. So:

- You replace a value at 10:00. A node that starts at 10:01, in any execution, uses the new value.
- A node that started at 09:59 and is still running keeps the old value until it ends.
- An agent node reads the secrets of its model key and its tools once, when the agent starts; they stay the same for all its rounds.
- A **provider's** key is the exception that reads later: it is read from the store each time a request to the model is made, so a replaced key works for a run that is going on ([Adding a provider](llm-providers-setup.md)).
- A deleted or disabled credential fails the next node that needs it with `Secret NAME does not exist` or `Secret NAME is switched off` (kind `credentials_missing`); nothing is cached.

To rotate a key with no gap, change it at the other system first to accept both, replace the stored value, then retire the old one.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `***` where you wanted data | The value of a secret was in the response, so it was masked. | Do not ask a service to echo a secret; read the field you need. |
| `Secret SHOP_KEY does not exist` | The name is not stored (check the spelling: names are case sensitive). | Store it on the credentials page. |
| A publish is refused with `A secret is written in plain text` | A key was typed into a setting, or the value of a stored credential is in a text. | Replace it with `${secret:NAME}` or the credential field, then publish. |

## Limits

- Masking works on the result a node returns and on the log of the application, and only for the secrets the node used. A value that arrives some other way (typed into a card, for example) is not known to it.
- The settings and the history never hold a value, only names.

## Related pages

[The credentials page](security-credentials.md), [How credentials are stored](security-storage.md), [Variables and references](variables-and-references.md), [HTTP request](node-http.md).
