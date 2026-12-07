---
id: troubleshooting-connections
title: A call to the outside fails
summary: What to do when an HTTP request, a GitHub node, a Postgres node or a command is refused, times out or cannot reach its target, how to tell a refusal of the application from one of the service, and what the guard of outgoing requests says.
order: 2470
since: 0.1.0
tags: [troubleshooting, http, github, postgres, connection, refused, timeout, guard, private network, secret, runner]
---

# A call to the outside fails

A node that calls something outside the run (the HTTP request, GitHub and Postgres nodes, the Code and Execute Command nodes, a model server) can fail in three places: **inside the application** before anything is sent (a setting, a secret, the guard of outgoing requests), **on the way** (the name, the connection, the time), or **at the service** (it says no). The reason and the error kind tell which ([Diagnosing a problem](troubleshooting-diagnose.md)).

## Tell the three places apart

| Where | Typical kinds | What the reason looks like |
|-------|---------------|----------------------------|
| In the application, before the call | `invalid_input`, `credentials_missing`, `refused`, `permission_denied` | A setting that is empty or malformed, a secret that does not exist, `The address is not allowed (...)` |
| On the way | `unavailable`, `timeout` | `The connection failed (ConnectError)`, `Timeout after 1 s`, `The host name 'NAME' could not be resolved (...)` |
| At the service | `permission_denied` (401, 403), `not_found` (404, 410), `refused` (other 4xx), `unavailable` (408, 429, 5xx) | `HTTP 404 is not an accepted status (200-299)`, `GitHub refused the token (HTTP 401)` |

The first row never needs a look at the service: fix the node. The second row is a matter of the name, the network and the time limit. The third row is read in the answer of the service, which the step keeps in its output.

## A secret is missing

`Secret NAME does not exist` (also `Secret NAME is switched off`) has the kind `credentials_missing`. A `${secret:NAME}` in the URL, a header or a body names a credential that is not stored or is switched off. Store it, or switch it on, in **Settings, Credentials**. A secret is allowed in the path, the query, the headers and the body of a request, **not** in the scheme or the host of the address. A secret written in plain text in a setting is refused when you save or publish; refer to it with `${secret:NAME}`.

## The address is not allowed

The HTTP request, GitHub and Postgres nodes go through one **guard of outgoing requests**. It checks every address the host name gives, and refuses before it connects ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)).

| The reason | Cause | Cure |
|------------|-------|------|
| `The address is not allowed (private network address)` | The host is on a private or local network (`127.0.0.1`, `10.x`, `192.168.x`) and the operator has not allowed that. For Postgres the node switch **Private network** must be on too. | Call a public address, or ask the operator to allow private networks. |
| `The address is not allowed (cloud metadata address)` | The host is the address where a cloud host hands out credentials. | None: it is never allowed. |
| `The address is not allowed (unspecified or multicast address)` | `0.0.0.0`, `::` or a multicast address. | Use the address of the service. |
| `The host name 'NAME' could not be resolved (getaddrinfo: ...)` | The name lookup failed. | Check the spelling and the DNS of the machine. |

A name that points at several addresses is refused as a whole if one of them is refused. No redirect is followed: a `301` is only a status.

## An HTTP request fails

| Reason | Cause | Cure |
|--------|-------|------|
| `The URL is empty` / `Only http and https addresses are allowed` | The setting **URL** is empty, or starts with another scheme. | Write an `http://` or `https://` address. |
| `HTTP 404 is not an accepted status (200-299)` | The service answered with a status that **Success status** does not list. The kind follows the status. | Read the body in the step, or add the status to **Success status** if it is a normal answer. |
| `The connection failed (ConnectError)` | No checked address of the host took the connection. | Check the host and the port. |
| `Timeout after 1 s` | No complete answer within **Timeout (seconds)**, 1 to 120, 30 by default. | Raise the timeout, or ask for less. |
| The text ends with `[response truncated]` | The answer was over the size limit, 1 MiB by default. | Ask for less ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)). |

More are in [HTTP request](node-http.md), "Typical mistakes".

## GitHub fails

| Reason | Cause | Cure |
|--------|-------|------|
| `GitHub refused the token (HTTP 401)` | The token is wrong or has expired. | Store a new token in the credential. |
| `GitHub refused the request (HTTP 403): ...` | The token lacks the right. The part after the colon is what GitHub says. | Give the token the right the operation needs. |
| `Not found, or the token has no access: acme/nothing` | GitHub says 404 for what does not exist and for what the token may not see. | Check the name and the rights of the token. For **Get file** it names the repository, not the path. |
| `GitHub rate limit reached; it resets at ...` | The limit of requests is used up. | Use a token (it has a higher limit) or wait. |
| `Create comment is off: turn on 'Allow comments' on the node` | A writing operation needs its switch. | Turn the switch on ([GitHub, writing operations](node-github-write.md)). |

## Postgres fails

| Reason | Cause | Cure |
|--------|-------|------|
| `The query is empty` | **Query** has no text. | Write the statement. |
| `Put values in with $1, $2 and the Values list; a ${...} reference is never made part of the query text` | A `${...}` stands in **Query**. | Move the value to **Values**. |
| `Could not connect to the database: the user or the password was refused` | The connection URL in the secret is wrong. Other endings are `the database does not exist`, `the connection was refused`, `the connection timed out`, `the TLS negotiation failed (check sslmode)`. | Check the URL and the database. Every failed connection has the kind `unavailable`, a refused login too. |
| `42P01: relation "nothing" does not exist` | The database says no. The code before the colon is the SQL state. | Read the message of the database. |
| A change is refused | **Allow changes** is off: the statement runs in a read-only transaction that is rolled back. | Switch it on only where the statement should change data. |

More are in [Postgres](node-postgres.md), "Typical mistakes".

## A command or a script does not run

The Execute Command and Code nodes run in a container of the runner, not in the application. When the instance does not allow them or has no runner, the step fails at once:

| Reason | Kind | Cause |
|--------|------|-------|
| `Execute Command nodes are switched off on this instance: ...` | `permission_denied` | The operator has not switched the nodes on. |
| `Execute Command nodes need OPENARTIFACT_API_TOKEN: the application is open without it` | `permission_denied` | An instance without an access token refuses nodes that run code. |
| `The sandbox runner is not reachable: ...` / `The Code node runs only in the sandbox: it needs the runner ...` | `unavailable` | There is no reachable runner. |
| `This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)` | `permission_denied` | **Network access** is on and the instance does not allow it. |

These are settings of the instance, not of your pipeline: tell the person who runs the instance ([Execute Command](node-code.md), "When it is allowed").

## It works sometimes

A service that fails only now and then is `unavailable` or `timeout`. Set **Retry on fail** on the node ([When a node or an action fails](actions-failures.md)). **A write that is tried again can happen twice**: retry only a node whose second try does no harm.

## Related pages

- [Integration nodes](integration-nodes.md): the chapter.
- [Index of messages](troubleshooting-messages.md).
