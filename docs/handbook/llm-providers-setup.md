---
id: llm-providers-setup
title: Adding a provider
summary: Add OpenRouter or an OpenAI-compatible endpoint under Settings, give it the name of the secret with the API key, pass the connection test, then change, test again or delete it.
order: 1310
since: 0.1.0
tags: [provider, openrouter, openai, api key, secret, connection test, http]
---

# Adding a provider

A **provider** is the connection to one model server. No agent can run until there is one. You add it under **Settings > LLM providers**, and it is saved only when its connection test has passed.

## What a provider needs

| Part | What it is |
|------|-----------|
| Kind | **OpenAI-compatible endpoint** or **OpenRouter**. |
| Name | Up to 60 characters, unique. Agents show it as `Provider: NAME`. |
| Base URL | The address of the server up to, but not including, `/chat/completions`, for example `https://llm.example.org/v1`. Only for an endpoint; OpenRouter has a fixed one. |
| Secret with the API key | The **name** of a stored secret (capitals, digits and underscores, starting with a letter). The provider keeps this name, never the key. |
| API key | Optional, in the dialog only: a key typed here is stored in the secret named above (it replaces what was stored). It is never saved in the provider. |
| Models defined by hand | One model id per line. Needed only when the endpoint cannot list its models. |
| Default provider | A tick: agents that name no provider use this one. |

An endpoint that needs no key (a model server on your own machine) can leave the secret empty. OpenRouter always needs one.

## Step by step

1. Open **Settings > LLM providers** and choose **New provider**.
2. Choose the **Kind**, type a **Name** and, for an endpoint, the **Base URL**.
3. Type the name of the secret in **Secret with the API key** and the key itself in **API key** (or leave the key empty when the secret exists already).
4. For an address that starts with `http://`, tick **Allow unencrypted connection (HTTP)** (see below).
5. Choose **Test connection** to see the steps of the test without saving, or **Test and save**.
6. Open the **Models** part of the new provider and switch on the models agents may use ([Models and how one is chosen](llm-providers-models.md)).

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

Its models come from OpenRouter's own list; you cannot define models by hand for it.

## The connection test

**Test connection** and **Test and save** run the same steps, and a provider that fails a step is not saved:

1. **secret**: the secret named exists (`Secret LLM_KEY is stored`).
2. **models**: `GET /models` answers with an OpenAI model list (`/models lists 2 models in the OpenAI format`). A web page or another API is refused even when its status is a success.
3. OpenRouter only, **key**: the key is accepted (`The API key is accepted`).
4. An endpoint with no usable `/models`: **completion**, one minimal chat request (`max_tokens` 1) with the first model you defined by hand. Without such a model the test fails.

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

## After saving

A provider card shows the address, the secret (with a note when the secret does not exist: requests will fail), the default model and the result of the last test (**Connection tested** or **Last test failed**). The buttons:

- **Test** runs the test again and keeps the result. Use it after a key was changed.
- **Refresh models** reads the model list again ([Models and how one is chosen](llm-providers-models.md)).
- **Edit** changes the name, the secret, the default flag and, for an endpoint, the address. A new address, secret or tick for HTTP is tested again first and saved only if the test passes.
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
