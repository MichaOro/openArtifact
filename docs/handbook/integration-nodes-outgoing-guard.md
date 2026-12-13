---
id: integration-nodes-outgoing-guard
title: The guard of outgoing requests
summary: How the HTTP request, GitHub and Postgres nodes decide which addresses they may call, which addresses are never allowed, the switch of the operator, the time and size limits, and the exact messages.
order: 1010
since: 0.1.0
tags: [guard, ssrf, private network, loopback, metadata address, dns, timeout, size limit, operator]
---

# The guard of outgoing requests

A node that calls something over the network is a way into your own network: an address that looks harmless can lead to a service on the same machine, to a router or to the place where a cloud host hands out its credentials. The **HTTP request**, **GitHub** and **Postgres** nodes therefore go through one guard before they connect. This page says what the guard refuses, what the operator can allow, and what the messages read. The **SQLite** node reads the application's own data and calls no address.

## What the guard does, in order

1. The address must be `http` or `https` (for Postgres: a `postgresql://` URL) and have a host. An address with a user name or a password is refused for HTTP.
2. The application looks up the host name itself and checks **every** address the name gives. One refused address refuses the whole name: a name that also points at an internal address is not trusted for the others. A lookup that fails only for now is tried once more after half a second.
3. The connection goes to the checked address itself. The `Host` header and the TLS name stay the ones you wrote. The name cannot lead somewhere else between the check and the connection.
4. No redirect is followed (a redirect is only a status), no proxy of the environment is used, and the answer is read without compression up to the size limit.

Numeric forms of an address (`2130706433`, `0x7f.1`, `0177.0.0.1`) are looked up like any name and end up as the address they stand for, so they get no way past the guard. An IPv6 address that carries an IPv4 address (`::ffff:10.0.0.1` and the translation forms) is judged by the IPv4 address inside.

## Which addresses are refused

| Class | Examples | Refused |
|-------|----------|---------|
| Cloud metadata | `169.254.169.254`, `169.254.170.2`, `100.100.100.200`, `168.63.129.16`, `fd00:ec2::254`, `fd20:ce::254` | Always, whatever the operator sets. |
| Unspecified or multicast | `0.0.0.0`, `::`, `224.0.0.1` | Always. |
| Not public | Loopback (`127.0.0.1`, `::1`), private ranges (`10.x`, `172.16.x` to `172.31.x`, `192.168.x`), link-local (`169.254.x`), carrier-grade NAT (`100.64.x`) and the like | Unless the operator allows private networks. |
| Everything else | Public addresses | Allowed. |

## What the operator can allow

The switch is the instance setting `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS` (off by default). It is for people who run their own services next to the application. When it is on, the HTTP request and GitHub nodes may call not-public addresses; metadata, unspecified and multicast addresses stay refused.

- **HTTP request:** only the operator switch decides.
- **GitHub:** only the operator switch decides. The address of a GitHub Enterprise server belongs to the credential ([GitHub](node-github.md)).
- **Postgres:** the node has its own switch **Private network** (Advanced) and the operator switch must be on too. Either one off keeps the database address refused ([Postgres](node-postgres.md)).

A node cannot lift the operator's rule, and a user who can edit a pipeline cannot reach an internal address that the operator did not allow.

## Time and size

| Limit | Value | Where it is set |
|-------|-------|-----------------|
| Time | 1 to 120 seconds per node, 30 by default. It covers the look-up, the connection and the answer. | The setting **Timeout (seconds)** of the node. |
| Size of an answer | 1 MiB by default, the operator can set it from 1 KiB (`OPENARTIFACT_HTTP_RESPONSE_LIMIT_BYTES`). The rest of an answer is dropped. | The instance. The HTTP node marks it (`data.truncated`, a last line `[response truncated]`); the GitHub node fails with a message, except for a diff, which it cuts (see its page). |
| Addresses tried | At most four of the checked addresses of a host, one after the other. | Fixed. |

## Messages

The reason of the step is the text in the first column. The failure kind of each is `refused`, except where noted.

| What you see | Why | Cure |
|--------------|-----|------|
| `The address is not allowed (private network address)` | The host is a not-public address and the operator has not allowed them. | Ask the operator to set `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS`, or call a public address. |
| `The address is not allowed (cloud metadata address)` | The host is the address where a cloud host hands out credentials. | None: it is never allowed. |
| `The address is not allowed (unspecified or multicast address)` | `0.0.0.0`, `::` or a multicast address. | Use the address of the service. |
| `The host name 'NAME' could not be resolved (getaddrinfo: ...)` | The look-up failed; the part after `getaddrinfo:` is the kind of failure of the system. | Check the spelling and the DNS of the machine. |
| `The host name 'NAME' could not be resolved (no address)` | The name exists and has no address. | Check the name. |

A host that contains an `@` is never written into a message: `The host name (not shown: it contains '@') could not be resolved ...`. A message never repeats a password or the whole address.

Related pages: [HTTP request](node-http.md), [GitHub](node-github.md), [Postgres](node-postgres.md), [Failures and their kinds](execution-nodes-failures.md).
