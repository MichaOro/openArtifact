---
id: security
title: Credentials and security
summary: How OpenArtifact keeps keys and tokens, how people and programs sign in, what protects a run that executes code or calls other systems, and which page explains which part.
order: 2100
since: 0.1.0
tags: [security, credentials, secrets, sign in, access token, sso, sandbox, hosts, operator]
---

# Credentials and security

OpenArtifact is built for one operator, and everyone who gets in has the same rights. It holds the keys of other systems (a GitHub token, a database URL, a model key), it can run commands and call addresses on behalf of a pipeline, and it can be reached from a network. This chapter says what it does to keep those three things safe, what you set up, and what you must still decide yourself.

## The words of the chapter

- **Credential**: a named value the application keeps for you, such as a token, an API key or a connection URL. The older word **secret** means the same thing; the reference `${secret:NAME}` says "the credential named NAME".
- **External credential**: a value for another system. You type it in. **Internal credential**: an access token OpenArtifact makes for a person or program that calls its own API.
- **Operator**: the person who runs the instance and sets its environment. Most settings of this chapter are the operator's.
- **Access token**: the value of `OPENARTIFACT_API_TOKEN`, the key to the whole instance.
- **Secret key**: the value of `OPENARTIFACT_SECRET_KEY`, which encrypts the stored credentials and signs the sessions.
- **Session**: the state of a signed-in browser, kept on the server.
- **Sandbox** and **runner**: the container in which code runs, and the service that starts it.

## The pages of this chapter

- [The credentials page](security-credentials.md): store, test, replace, switch off and delete a credential, and what the page never shows.
- [Credential types](security-credential-types.md): the types with their fields, and how a node, a tool or a provider picks a credential.
- [Secrets in references](security-secret-references.md): `${secret:NAME}`, masking as `***`, the refusal of a plain-text secret, and what a replaced value means for a run.
- [How credentials are stored](security-storage.md): encryption, the secret key, what happens without it, changing the key, backups.
- [Sign-in and access](security-access.md): open mode, the access token, single sign-on, sessions, tokens you make, the allowed-hosts check, a reverse proxy.
- [Protection while running](security-running.md): the sandbox, its limits and the operator's switches, the guard, the write switches, the security events.
- [Security messages and what is not done](security-mistakes.md): the messages with the page that has the cure, the refusals at start, what is not done.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Store a GitHub token or a database URL | [The credentials page](security-credentials.md), Store a credential |
| Let a node use a stored key | [Credential types](security-credential-types.md), How a node, a tool or a provider chooses a credential |
| Send a key in an HTTP header | [Secrets in references](security-secret-references.md), Where `${secret:NAME}` works |
| Replace a key and know which runs use the new one | [Secrets in references](security-secret-references.md), Rotation |
| Understand why a publish says a secret is in plain text | [Secrets in references](security-secret-references.md), Plain text is refused |
| Know where the values are and what the secret key does | [How credentials are stored](security-storage.md) |
| Change the secret key without losing the values | [How credentials are stored](security-storage.md), Changing the key without losing the values |
| Close an instance with a token or sign in with SSO | [Sign-in and access](security-access.md), The ways in |
| Make a token for a program | [Sign-in and access](security-access.md), Tokens you make |
| End a session or sign out | [Sign-in and access](security-access.md), Sessions |
| Fix `Invalid host header` | [Sign-in and access](security-access.md), The allowed-hosts check |
| Put the instance behind a reverse proxy | [Sign-in and access](security-access.md), Behind a reverse proxy |
| Know what the sandbox of Execute Command isolates | [Protection while running](security-running.md), The sandbox |
| See who signed in or changed a credential | [Protection while running](security-running.md), The security events |
| Look up a message | [Security messages and what is not done](security-mistakes.md) |

## What you decide

OpenArtifact makes the safe choice the default: commands are off, there is no network for code, private addresses are refused, a token is needed before a key is stored. It does not decide for you:

- which credentials a pipeline may use (a node can use any stored name),
- what a token may do at the other system,
- who may reach the address of the instance, and over which connection (TLS is the job of a proxy or the network in front of it).

## Related pages

[Integration nodes](integration-nodes.md), [LLM providers and models](llm-providers.md), [Agent runtimes and tools](agent-tools.md), [Troubleshooting](troubleshooting.md).
