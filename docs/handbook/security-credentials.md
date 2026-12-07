---
id: security-credentials
title: The credentials page
summary: Where keys, tokens and connection URLs are kept, how to store, test, replace, switch off and delete an external credential, what the page shows about it and what it never shows again.
order: 2110
since: 0.1.0
tags: [credentials, secrets, api key, token, store, replace, delete, test connection, settings]
---

# The credentials page

A **credential** is a value that opens a door: a GitHub token, an API key, the URL of a database with its password. OpenArtifact keeps such values in one place, **Settings > Credentials**, and a node, a tool or a provider uses one **by name**. The node stores the name, never the value.

The page has two tabs:

- **External**: values for other systems (this page). You type them in; OpenArtifact never makes or changes them on its own.
- **Internal**: access tokens that OpenArtifact makes for people and programs that call its own API ([Sign-in and access](security-access.md)).

## Prerequisites

Credentials are stored only when the instance has an access token and a secret key of its own (`OPENARTIFACT_API_TOKEN` and `OPENARTIFACT_SECRET_KEY`, set by the operator). Without them the page opens, but **Store** is refused with `Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first`. The reason: in an open instance everyone who can reach it could read a stored value through a node. How the values are protected is on [How credentials are stored](security-storage.md).

## Store a credential

1. Open **Settings > Credentials** and choose the tab **External**.
2. Choose **New credential**.
3. Choose the **Type** (for example **GitHub access token**; the types are on [Credential types](security-credential-types.md)). The window shows the fields of that type.
4. Write a **Name**: capital letters, digits and underscores, starting with a letter, up to 64 characters, for example `GITHUB_TOKEN`. A reference `${secret:NAME}` and the credential fields of the nodes find the credential by this name. The name cannot be changed later.
5. Add a **Description** if you like (up to 500 characters), and fill the value fields.
6. Choose **Store**.

The value is encrypted at once. The list shows the new row; the value is never shown again, not in the list, not in the edit window, not in any answer of the API.

You can also create a credential from a node: the **Credential** field of a node (for example of the GitHub node) offers the entries **No credential**, **Create new credential** and **Edit this credential**, and opens the same window. The field lists only credentials of a type that fits the node.

## What the list shows

| Column | Meaning |
|--------|---------|
| **Name**, **Type** | The name and the type label; the description is under the name. |
| **Status** | **Active** or **Disabled**. |
| **Last test** | **Passed**, **Failed** (with the time and the message of the test), **Not tested**, or **No test for this type**. A credential is never shown as passed without a test that ran. |
| **Used by** | How many nodes and providers refer to it (**Nothing** when none). Only what the application can see is counted. |

The menu on each row (the three dots) offers **Test connection**, **Edit**, **Disable** or **Enable**, and **Delete...**.

## Test a connection

**Test connection** sends one real request to the other system with the stored value: GitHub (`/user`), Tavily, OpenRouter, an OpenAI-compatible server (its model list) or the database (`SELECT 1`). The message of the result is kept with the row, for example `GitHub accepted the token (user octocat)` or `GitHub refused the token (HTTP 401)`. The address goes through the same guard as the nodes ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)). A type without a test (for example **Bearer token**) has no such entry: the menu says `There is no connection test for this type`.

## Replace a value

1. In the row menu choose **Edit**.
2. Leave the field of the value **empty** to keep the stored value, or type the new value (the field says `Leave empty to keep the stored value`).
3. Choose **Save**.

The new value is used by every node that **starts** afterwards. A node that is already running keeps the value it started with ([Secrets in references](security-secret-references.md) explains what that means for a run). A replaced value clears the last test, because the new value has not been tested.

If a type has an address (**GitHub server**, **Address (for the test)**) and you change it, you must type the value again: `Field base_url: a changed address needs the value again (it is not sent to an address it was not given for)`. This keeps a stored token from being sent to a new server by a mere edit.

## Switch off and delete

- **Disable** keeps the value but hands it to nobody: a node that needs it fails with `Secret NAME is switched off` (kind `credentials_missing`). **Enable** undoes it. The test button needs an enabled credential.
- **Delete...** asks first. The window says which nodes and providers still refer to the credential (`Still referred to by: ... They will fail until the credential exists again.`) or `No node or provider refers to it.`. After the delete the value is gone; a node that still names it fails with `Secret NAME does not exist`. The history of the credential (who created, changed or deleted it) stays.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first` | The instance has no token or no key of its own. | Ask the operator to set both and restart. |
| `A credential named "GITHUB_TOKEN" exists already` | A name is unique, upper and lower case alike. | Edit the existing one, or choose another name. |
| `A name has capitals, digits and underscores and starts with a letter (it is what ${secret:NAME} says)` | The name has a space, a dash or a small letter at the start. | Write `MY_KEY`, not `my-key`. |
| `Field value: a value is needed` | A required field is empty. | Fill it. The field name is the stored one (`value`, `base_url`). |
| `Field value: a connection URL starts with postgresql://` | The Postgres URL has another start. | Write `postgresql://user:password@host:5432/database`. |
| `The value is longer than 8 KiB` | Too large for a credential. | Store a shorter value. |
| `The value must not be empty or contain NUL characters` | An empty value or a NUL character. | Remove it. |
| `Switch the credential on to test it` | The credential is disabled. | **Enable** it first. |

## Limits

- A value is at most 8 KiB. A name is at most 64 characters.
- Whoever can sign in to the instance can store, replace and delete credentials; the instance has one level of rights ([Sign-in and access](security-access.md)). An access token made on the **Internal** tab can read the list but cannot create, change or delete credentials.
- OpenArtifact cannot tell what a token may do at the other system. A GitHub token that may push lets a node push, unless the node's own switch is off.

## Related pages

[Credential types](security-credential-types.md), [Secrets in references](security-secret-references.md), [How credentials are stored](security-storage.md), [Problems with connections](troubleshooting-connections.md).
