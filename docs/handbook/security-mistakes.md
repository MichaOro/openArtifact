---
id: security-mistakes
title: Security messages and what is not done
summary: A lookup table of the messages the security settings, sign-in and credentials show, with the page that has the cure, the refusals at start, and a short list of what OpenArtifact does not do.
order: 2170
since: 0.1.0
tags: [messages, errors, refused, start, host, token, secret key, limits, troubleshooting]
---

# Security messages and what is not done

Find the text you see in the first column. The page in the last column has the cause and the cure.

## Messages

| Message | Where | Page |
|---------|-------|------|
| `Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first` | Storing a credential in an open instance or with the default key | [The credentials page](security-credentials.md) |
| `Set OPENARTIFACT_API_TOKEN first: without it nothing asks for a token` | Making a token you own in an open instance | [Sign-in and access](security-access.md) |
| `A credential named "NAME" exists already` | A name is taken (case does not count) | [The credentials page](security-credentials.md) |
| `Field base_url: a changed address needs the value again ...` | Changing the server of a credential without the value | [The credentials page](security-credentials.md) |
| `Secret NAME does not exist` | A node names a credential that is not stored | [Secrets in references](security-secret-references.md) |
| `Secret NAME is switched off` | The credential is disabled | [The credentials page](security-credentials.md) |
| `Secret NAME cannot be read: the secret key changed` | The key does not open the stored value | [How credentials are stored](security-storage.md) |
| `'Headers' looks like a GitHub token written in plain text: ...` | Saving a setting with a token in it | [Secrets in references](security-secret-references.md) |
| `N secret(s) are written in plain text in the draft: ...` | Publishing | [Secrets in references](security-secret-references.md) |
| `A secret reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address` | The HTTP address | [Secrets in references](security-secret-references.md) |
| `${secret:NAME} cannot be used in this setting: a secret is not a value of the run` | A reference in a setting that is data of the run | [Secrets in references](security-secret-references.md) |
| `A Code node takes no secrets` | A secret on a Code node | [Protection while running](security-running.md) |
| `Invalid host header` (400) | The host is not in `OPENARTIFACT_ALLOWED_HOSTS` | [Sign-in and access](security-access.md) |
| `That token is not right.` | The sign-in page | [Sign-in and access](security-access.md) |
| `Sign in or send the API token as 'Authorization: Bearer <token>'` (401) | No valid token or session | [Sign-in and access](security-access.md) |
| `Only the operator (the environment token or a signed-in browser) may do this; a managed token may not` (403) | A token you made tries to hand out access | [Sign-in and access](security-access.md) |
| `This account is not allowed to sign in here.` (403) | Single sign-on, not on a list | [Sign-in and access](security-access.md) |
| `Cross-origin request refused` (403) | A proxy changed `Host`, or a foreign page wrote | [Sign-in and access](security-access.md) |
| `The sandbox runner is not reachable: ...` | Running code | [Protection while running](security-running.md) |
| `This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)` | Running code with network | [Protection while running](security-running.md) |
| `The address is not allowed (...)` | An outgoing request | [The guard of outgoing requests](integration-nodes-outgoing-guard.md) |

## Refusals at start

The application does not start when the security settings cannot work. The message names the setting:

| Message | Cause |
|---------|-------|
| `The application would listen on '0.0.0.0' (OPENARTIFACT_HOST), not on this machine only, and no access token is set, so everyone who can reach port 2909 could use it. Set OPENARTIFACT_API_TOKEN ...` | An address of the network and no token. Set a token, or `OPENARTIFACT_ALLOW_OPEN_NETWORK=true` if you mean it. |
| `OPENARTIFACT_API_TOKEN must have at least 32 characters (for example: openssl rand -hex 32)` | The token is too short. |
| `OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token is used (it signs the session cookie)` | The key is empty or the default. |
| `OPENARTIFACT_OIDC_ISSUER is missing: single sign-on needs the issuer, the client id and the client secret` | A part of the single sign-on settings is missing (the name in the message is the missing one). |
| `OPENARTIFACT_OIDC_ALLOWED_EMAILS, OPENARTIFACT_OIDC_ALLOWED_USERS or OPENARTIFACT_OIDC_ALLOWED_GROUPS must name who may sign in with SSO (everyone who gets in may do everything)` | No list of who may sign in. |

Several problems are reported together, separated by `;`. A setting with a typed name that does not exist (`OPENARTIFACT_API_TOCKEN`) is not an error of the start: it changes nothing, and the application reports it as a notice at the start with a hint to the name it is close to.

## What OpenArtifact does not do

Each point is a fact of the code, not a plan.

- **No accounts, roles or teams.** Everyone who gets in is the same single operator. A token you made can use the application and cannot hand out access; that is the only difference.
- **No way to read a stored value again.** A credential is replaced or deleted, never shown. The same holds for a token you made: it is shown once, and a lost one is rotated.
- **No refresh of a single sign-on session.** A lock at the provider does not end a session; the lists of who may sign in and the sessions of the operator do.
- **No separate key per credential** and no encryption of the whole database; only the values of credentials are encrypted.
- **No page for the security events and no alert.** They are read through the API or the log of the container.
- **No guarantee against a node that is allowed to read a secret.** Masking finds the value in the usual forms, not in a hash or a cut-up text.
- **No secrets in the Code node, in the data of the run, in conditions, lists or prompts.** A secret goes into the settings that take a name or the HTTP reference only.
- **No commands inside the application when the sandbox is on.** A node fails instead.

## Related pages

[Credentials and security](security.md), [Problems with connections](troubleshooting-connections.md), [Index of messages](troubleshooting-messages.md).
