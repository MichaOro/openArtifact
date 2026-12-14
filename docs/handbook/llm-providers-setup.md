---
id: llm-providers-setup
title: Adding a provider
summary: Add OpenRouter, OpenCode Zen or an OpenAI-compatible endpoint under Settings, give it the name of the secret with the API key, pass the connection test, then change, test again or delete it.
order: 1310
since: 0.1.0
tags: [provider, openrouter, opencode zen, openai, api key, secret, connection test, http, interface, anthropic, litellm]
---

# Adding a provider

A **provider** is the connection to one model server. No agent can run until there is one. You add it under **Settings > LLM providers**, and it is saved only when its connection test has passed.

## What a provider needs

| Part | What it is |
|------|-----------|
| Kind | **OpenAI-compatible endpoint**, **OpenRouter** or **OpenCode Zen**. |
| Name | Up to 60 characters, unique. Agents show it as `Provider: NAME`. |
| Base URL | The address of the server up to, but not including, `/chat/completions`, for example `https://llm.example.org/v1`. Only for an endpoint; OpenRouter and OpenCode Zen have a fixed one. |
| Secret with the API key | The **name** of a stored secret (capitals, digits and underscores, starting with a letter). The provider keeps this name, never the key. |
| API key | Optional, in the dialog only: a key typed here is stored in the secret named above (it replaces what was stored). It is never saved in the provider. |
| Interfaces | **OpenAI chat** is the Base URL itself and needs no entry. Optionally the address of the **Anthropic Messages** interface and the form its key takes ([Interfaces](#interfaces)). Only for an endpoint. |
| Models defined by hand | One model id per line. Needed only when the endpoint cannot list its models. |
| Default provider | A tick: agents that name no provider use this one. |

An endpoint that needs no key (a model server on your own machine) can leave the secret empty. OpenRouter and OpenCode Zen always need one.

## Step by step

1. Open **Settings > LLM providers** and choose **New provider**.
2. Choose the **Kind**, type a **Name** and, for an endpoint, the **Base URL**.
3. Type the name of the secret in **Secret with the API key** and the key itself in **API key** (or leave the key empty when the secret exists already).
4. If the server answers a second interface on the same host, state it under **Interfaces** (see below).
5. For an address that starts with `http://`, tick **Allow unencrypted connection (HTTP)** (see below).
6. Choose **Test connection** to see the steps of the test without saving, or **Test and save**.
7. Open the **Models** part of the new provider and switch on the models agents may use ([Models and how one is chosen](llm-providers-models.md)).

## An OpenAI-compatible endpoint

Any server that answers the OpenAI chat API works: a cloud service, a gateway that sits in front of several services (LiteLLM is one), or a model server on your own host. OpenArtifact sends `POST BASE_URL/chat/completions` with the model, the messages and, when tools are used, the tool list; it reads the answer in the OpenAI shape. Nothing else of the server is used except `GET BASE_URL/models` for the list of models.

The address may be public, on the same host (`http://127.0.0.1:4000/v1`) or in your network; no setting of the operator is needed. From a container, `127.0.0.1` is the container itself: use the name of the other container or `host.docker.internal`. Cloud metadata addresses are always refused, and redirects are never followed.

An address that starts with `http://` is allowed only after you tick **Allow unencrypted connection (HTTP)**: the key and every prompt then travel unencrypted. Without the tick the dialog is refused with:

```text expected=err-http
The address uses http, so the API key and every prompt travel unencrypted: tick "Allow unencrypted connection (HTTP)" to confirm that this is fine for this endpoint
```

A provider with an `http://` address keeps a warning: `The address uses http: the API key and every prompt travel unencrypted. Use it only for an endpoint on this host or in a network you trust.`

The address must be an `http` or `https` address with a host, without user name and password, query or fragment.

```text expected=err-address
The address must be an http or https URL with a host
```

```text expected=err-address-user
The address must not contain a user name or password
```

## Interfaces

A server can be called in more than one dialect, an **interface**. A provider says which ones it offers:

| Interface | Address | Path added | Where |
|-----------|---------|------------|-------|
| OpenAI chat | The Base URL, with its `/v1` | `/chat/completions` | Implied: every provider offers it, you enter nothing. |
| Anthropic Messages | The address without `/v1` | `/v1/messages` | Optional: the field **Anthropic Messages** in the section **Interfaces**. |

Under **Anthropic Messages** the dialog offers the Base URL without its trailing `/v1` as a button; choose it to put it into the field, and change it if the server lives elsewhere. Leave the field empty if the provider does not offer the interface. **Key form for Anthropic Messages** says how the key is sent to that address: **Authorization: Bearer** (the default) or **x-api-key**.

A gateway such as LiteLLM serves both on one host. These are the two addresses of a LiteLLM on port 4000:

```text expected=litellm-example
OpenAI chat          http://litellm:4000/v1
Anthropic Messages   http://litellm:4000
```

The test proves an interface you state before the provider is saved ([The connection test](#the-connection-test)). The same rules as for the Base URL apply to its address: `http` or `https` with a host, no user name or password, no query or fragment, and an `http` address needs the tick **Allow unencrypted connection (HTTP)**. The key is the one secret of the provider, whatever the interface. A provider that states no interface offers OpenAI chat only, which is how every provider saved before behaves. Agents call a provider through OpenAI chat; the second interface is proved and kept with the provider.

You do not have to type it. When the test runs for a provider that states no Anthropic Messages interface, it asks whether the provider serves it: it takes the Base URL without a trailing `/v1` (or `/v1/messages`) and sends `POST /v1/messages` and `POST /v1/messages/count_tokens` with an empty body, which a server must refuse with a validation error (`400` or `422`) and which therefore runs no model and spends no token. A `404` or `405` says the path is not served. If the first path is served, the test keeps the address and the key form that was accepted (bearer first, then `x-api-key`) with the provider, as if you had stated them, and a step of the test says so; `count_tokens` that does not answer as served is noted and does not matter much. A provider without the interface is no failure: it is only not offered to Claude Code. What you state yourself is never replaced. Providers saved before get the entry when you press **Test** on them. The same holds for OpenRouter, whose address is fixed: the test asks `https://openrouter.ai/api/v1/messages` and, when it is served, the provider is offered to Claude Code. A key that is refused in both forms proves nothing, so nothing is kept: state the interface by hand then.

A provider of Anthropic itself fits this model too: the kind is the OpenAI-compatible endpoint, the Base URL is `https://api.anthropic.com/v1`, the Anthropic Messages address is `https://api.anthropic.com` with the key form `x-api-key`, and the secret holds an Anthropic API key. (Not tried against the live service; the model list of that address is the one thing to watch in the test.)

## OpenRouter

Choose the kind **OpenRouter**. Its address is fixed (`https://openrouter.ai/api/v1`), so the Base URL stays empty, and there can be only one OpenRouter provider. The secret is required: without it the dialog says `Name the secret the API key is stored in.`, and the application says:

```text expected=err-openrouter-secret
OpenRouter needs the secret that holds its API key
```

An address for OpenRouter is refused, and a second OpenRouter provider too:

```text expected=err-openrouter-address
OpenRouter has a fixed address: leave base_url out
```

```text expected=err-openrouter-twice
OpenRouter is set up already
```

Its models come from OpenRouter's own list; you cannot define models by hand for it. You cannot state a further interface for it (the test finds the Anthropic Messages one itself), so an interface in the request is refused:

```text expected=err-openrouter-interfaces
OpenRouter offers the OpenAI chat interface only: leave interfaces out
```

## OpenCode Zen

Choose the kind **OpenCode Zen** to give the agents that run with the runtime OpenCode the paid models of OpenCode's own service. The agent chooses it as its **Maintained provider** ([External agents through your own gateway](agents-external-gateway.md), section "OpenCode through a provider you keep"). Its address is fixed, so the dialog shows it and you cannot type into it:

```text expected=zen-address
https://opencode.ai/inference/openai/v1
```

The secret with the API key is required and there is only one OpenCode Zen provider. The same rules as for OpenRouter apply: no address, no models by hand and no further interface.

```text expected=err-zen-secret
OpenCode Zen needs the secret that holds its API key
```

```text expected=err-zen-address
OpenCode Zen has a fixed address: leave base_url out
```

```text expected=err-zen-twice
OpenCode Zen is set up already
```

```text expected=err-zen-interfaces
OpenCode Zen offers the OpenAI chat interface only: leave interfaces out
```

Its models come from the service's own list, and only the **chat models that have a price** are kept. The list also holds embeddings, images, video and speech, and chat models that cost nothing. Those free models are for OpenCode itself and need no provider: leave the model source of the agent on **OpenCode's free models**. Every other client, this one included, would be refused. A model of the free tier is not a model of this provider, so it cannot be its default model either.

**Only OpenCode uses this provider.** It cannot be the default provider, because agents use that one, and an agent without the runtime OpenCode that names it is refused:

```text expected=err-zen-default
OpenCode Zen is used by OpenCode only: it cannot be the default provider
```

```text expected=err-zen-other
The provider "Zen" is of the kind OpenCode Zen, which only OpenCode can use: choose another provider
```

## The connection test

**Test connection** and **Test and save** run the same steps, and a provider that fails a step is not saved:

1. **secret**: the secret named exists (`Secret LLM_KEY is stored`).
2. **models**: `GET /models` answers with an OpenAI model list (`/models lists 2 models in the OpenAI format`). A web page or another API is refused even when its status is a success.
3. OpenRouter only, **key**: the key is accepted (`The API key is accepted`).
4. An endpoint with no usable `/models`: **completion**, one minimal chat request (`max_tokens` 1) with the first model you defined by hand. Without such a model the test fails.
   OpenCode Zen has the same step with a model of its own list, because the service has no check of a key without a request: the default model when you name one, else the cheapest chat model that the service itself answers with the OpenAI chat interface. The request has one token and counts as one small request of your account.
5. An interface you stated, **messages**: one minimal `POST /v1/messages` (`max_tokens` 1) to its address, with the key in the form you chose. The model is the first one you defined by hand, else the default model, else the first one the provider lists. `A minimal request to /v1/messages with model "small" was answered in the Anthropic Messages format`. An answer that is not a message is refused even when its status is a success.

A whole test takes at most 45 seconds. When it fails, the dialog says `The connection test failed: ` and the message of the first failed step. These are the ones you meet:

```text expected=err-secret-missing
The connection test failed: Secret NOPE does not exist
```

```text expected=err-key-refused
The connection test failed: HTTP 401: the provider did not accept the API key: Invalid API key
```

```text expected=err-no-models
The connection test failed: The endpoint lists no models: define a model by hand, it is used for the test
```

The last one is the case of an endpoint without `/models` or one that answers something else: write one model id into **Models defined by hand** and test again. A secret name must have capitals, digits and underscores and start with a letter (`A secret name has capitals, digits and underscores and starts with a letter`).

When the key is not accepted at the second address, the message names the other key form:

```text expected=err-messages-key
The connection test failed: Anthropic Messages, model "small": HTTP 401: the provider did not accept the API key: invalid x-api-key; try the key form "x-api-key" instead of "bearer"
```

A `404` says that the address is the one without `/v1`:

```text expected=err-messages-address
The connection test failed: Anthropic Messages, model "small": HTTP 404: not found (check the address and the model): messages are off; the address is the one without /v1 at its end, the path /v1/messages is added to it
```

What follows the status (`invalid x-api-key`, `messages are off`) is what the provider said; the rest is the application's.

## After saving

A provider card shows the address, the interfaces it offers, the secret (with a note when the secret does not exist: requests will fail), the default model and the result of the last test (**Connection tested** or **Last test failed**). The buttons:

- **Test** runs the test again, with every interface the provider states, and keeps the result. Use it after a key was changed.
- **Refresh models** reads the model list again ([Models and how one is chosen](llm-providers-models.md)).
- **Edit** changes the name, the secret, the default flag and, for an endpoint, the address and the interfaces. A new address, secret, interface or tick for HTTP is tested again first and saved only if the test passes.
- **Delete** removes the provider with its models, after you confirm. It is refused while an agent names it:

```text expected=err-in-use
The provider is in use: the draft of agent "Triage"; version 1 of agent "Triage"
```

Remove the provider from those agents (or publish them without it) and delete again. A name that exists already is refused with `A provider named "Good" exists already`.

## Limits

- At most 50 providers (`At most 50 providers`), at most 2000 models per provider.
- One default provider at most: making a provider the default takes the mark from the other.
- Changing or deleting the key takes effect at once, also for executions that are running: the key is read from the secret store when a request is made, and never kept in the execution.

## Related pages

- [Models and how one is chosen](llm-providers-models.md) and [When a request fails](llm-providers-errors.md).
- [Agents and artificial intelligence](agents.md) for what an agent does with the provider.
