---
id: agents-external-gateway
title: External agents through your own gateway
summary: Run Claude Code or OpenCode through a model gateway of your own, such as LiteLLM, with your own keys; which provider, address, model and secret to set for each program, either through a provider that OpenArtifact keeps or by an own connection, what the relay is and what a step shows of it, what the run sends, and the messages when something is missing.
order: 1166
since: 0.7.0
tags: [agent, external, claude code, opencode, gateway, litellm, openai-compatible, anthropic, anthropic messages, bearer, model server, key, maintained provider, relay, model source]
---

# External agents through your own gateway

A **gateway** is a model server of your own that stands in front of the models and takes one key of yours; LiteLLM is an example. An [external coding agent](agents-external.md) can run through it with keys that you hold, instead of the servers of the providers. This page says what to set for each program, with LiteLLM at `http://litellm:4000`.

## What each program speaks

- **OpenCode** speaks the **OpenAI interface** (`/v1/chat/completions`). With the provider `openai-compatible` it works with any server that offers that interface, for any model the server names.
- **Claude Code** speaks the **Anthropic interface** (`/v1/messages`). A model behind an OpenAI interface is reached through a gateway that translates, as LiteLLM does. Anthropic does not support Claude Code with models other than Claude through a gateway: whether the tools work depends on the model and on the translation.

The gateway address is the **Model server (gateway)** setting. It is a plain address without credentials; OpenArtifact adds nothing to it.

## OpenCode through a provider you keep

Instead of typing the address and a secret into each agent, keep the provider once under **Settings > LLM providers** ([Adding a provider](llm-providers-setup.md)) and let OpenCode use it. In the runtime card of the agent choose the **Provider**, the first choice after the runtime, then one of its enabled models. The list holds the providers kept under LLM providers, and for OpenCode one entry more, **OpenCode's free models**; there is no form for an address and a secret in it any more. Claude Code has the same choice, [below](#claude-code-through-a-provider-you-keep). An agent that was saved with an own connection still shows it and runs as before; it is the one case where the list has the entry **Own connection**, and once you choose another provider it is gone and is not offered again. A provider of the kind OpenCode Zen (OpenCode's paid models, [Adding a provider](llm-providers-setup.md)) is chosen the same way; Claude Code cannot use it.

The run goes through the **relay** of OpenArtifact. The job gets a token that is valid for this run only, OpenCode calls the relay with it, and the application puts the key of the provider on the call. The key is never in the job. The relay answers for the one model of the run and refuses any other name.

```json expected=maintained-opencode-settings
{"runtime": "opencode", "provider_id": "7b0c1f3a-52d4-4e8a-9a61-0f2d3c4b5a69", "model": "ai-hub/deepseek-v4-flash-sovereign", "push": false}
```

`provider_id` is the id of the provider. The two ways exclude each other: with a provider you keep, the provider, secret and address of an own connection stay empty, and **Publish** says so:

```text expected=err-maintained-exclusive
ext_gateway is a setting of an own connection and cannot be set together with a maintained provider (provider_id): use the one or the other
```

OpenCode gets this configuration. Its address is the loopback of the job, the token is the key it holds, and `small_model` is the model of the run, so that the small tasks of OpenCode, such as the title of a session, do not go to a model the provider does not have:

```json expected=maintained-opencode-config
{"provider": {"custom-gateway": {"npm": "@ai-sdk/openai-compatible", "name": "Gateway", "options": {"baseURL": "http://127.0.0.1:18484/v1", "apiKey": "{env:OPENARTIFACT_GATEWAY_KEY}"}, "models": {"ai-hub/deepseek-v4-flash-sovereign": {"name": "ai-hub/deepseek-v4-flash-sovereign"}}}}, "small_model": "custom-gateway/ai-hub/deepseek-v4-flash-sovereign"}
```

The relay has to be on. The docker-compose of the deployment switches it on; on an instance without it the step is refused before its job starts, and says what to set:

```text expected=err-maintained-relay-off
The relay is not available: a provider that is maintained in OpenArtifact reaches the agent only through the relay, and this instance has none. Set OPENARTIFACT_RELAY_SOCKET (the docker-compose.yml of the deployment sets it) and restart, or use an own connection instead of the provider
```

A **dry run** names the provider and the way:

```text expected=dry-maintained
Dry run: would have run OpenCode through the provider LiteLLM (model ai-hub/deepseek-v4-flash-sovereign) by the relay
```

## Claude Code through a provider you keep

Claude Code speaks the **Anthropic Messages** interface, so the provider has to state it: in the dialog of the provider, **Interfaces** > **Anthropic Messages** holds the address without `/v1`, with LiteLLM `http://litellm:4000`, and the form its key takes ([Interfaces](llm-providers-setup.md#interfaces)). In the runtime card choose the **Provider**. A provider that serves the interface can be chosen; one that does not is shown disabled with the note that its Anthropic Messages interface is missing, and where to add it (the provider under **Settings > LLM providers**), instead of being left out. You seldom have to state the interface: the connection test of the provider finds it when the provider serves `/v1/messages` at its address without `/v1` ([Interfaces](llm-providers-setup.md#interfaces)), as LiteLLM does, so a LiteLLM model such as `qwen` works with the address of the provider alone. Claude Code works with an Anthropic API key in the same way.

```json expected=maintained-claude-settings
{"runtime": "claude_code", "provider_id": "7b0c1f3a-52d4-4e8a-9a61-0f2d3c4b5a69", "model": "ai-hub/deepseek-v4-flash-sovereign", "push": false}
```

A provider without the interface is refused when you publish, and the sentence names the provider and what to add:

```text expected=err-maintained-claude-interface
Claude Code speaks the Anthropic Messages interface, which the provider "LiteLLM" does not offer: add it to the provider, or choose another provider
```

The way is the one of OpenCode: the relay, a token for this run, the key only in the application. Claude Code calls the loopback of the job, without `/v1`, and holds the token as its bearer credential in `ANTHROPIC_AUTH_TOKEN`; `ANTHROPIC_API_KEY` is not set. The relay refuses any model name but the one of the run, so every setting with which Claude Code picks a model is that model: the names `sonnet`, `opus`, `haiku` and `fable`, its background work, and its subagents, which cannot choose another:

```json expected=maintained-claude-env
{"ANTHROPIC_BASE_URL": "http://127.0.0.1:18484", "ANTHROPIC_DEFAULT_FABLE_MODEL": "ai-hub/deepseek-v4-flash-sovereign", "ANTHROPIC_DEFAULT_OPUS_MODEL": "ai-hub/deepseek-v4-flash-sovereign", "ANTHROPIC_DEFAULT_SONNET_MODEL": "ai-hub/deepseek-v4-flash-sovereign", "ANTHROPIC_DEFAULT_HAIKU_MODEL": "ai-hub/deepseek-v4-flash-sovereign", "ANTHROPIC_SMALL_FAST_MODEL": "ai-hub/deepseek-v4-flash-sovereign", "CLAUDE_CODE_SUBAGENT_MODEL": "ai-hub/deepseek-v4-flash-sovereign", "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1"}
```

A **dry run** names the provider and the way, as for OpenCode:

```text expected=dry-maintained-claude
Dry run: would have run Claude Code through the provider LiteLLM (model ai-hub/deepseek-v4-flash-sovereign) by the relay
```

## What the relay is and what a step shows

The **relay** is a small door inside OpenArtifact between the job and your provider. With a provider you keep it is the only way a job reaches a model, and it serves model calls and nothing else: chat completions, messages, and counting the tokens of a message, for the one model of the run. Another path, another model name or another method is refused. The job reaches the relay through a file, not through the network, so the network of the job stays as it was. The token of the run is worth that one run: it ends with the step, whether the step passed, failed or timed out, and outside the job it opens nothing.

The detail of the step names the provider and the way, and one line under the facts says what the run used of the relay:

```json expected=relay-step-detail
{"provider": {"id": "7b0c1f3a-52d4-4e8a-9a61-0f2d3c4b5a69", "name": "LiteLLM", "interface": "openai_chat"}, "relay": {"requests": 12, "refused": 1, "bytes_in": 4300, "bytes_out": 1153434}}
```

```text expected=relay-step-line
Relay: 12 requests, 1 refused, 4.2 KiB sent, 1.1 MiB received
```

*Requests* are the calls the relay let in. *Refused* are the calls it turned away, such as a model name that is not the one of the run or a path it does not serve; a run that is refused 20 times (the default) loses its token. *Sent* is what the job sent, *received* what the provider answered. They are numbers only: the relay keeps no prompt, no answer, no key and no token. The step of an own connection, or of a free model of OpenCode, has no such line, because nothing went through the relay. A run that you stop writes no step for the node that was running, so it shows no line either; its token ends at once.

The operator finds each call on the log of the application, one line with the provider, the model, the status and the bytes. A refused call is a security event `relay.refused` with its reason, at most once a minute for a run ([Protection while running](security-running.md#the-security-events)).

The rest of this page is for an own connection, which the editor no longer offers for a new agent; it describes what an agent saved with one still has.

## OpenCode

| Setting | What to set |
|---|---|
| **Runtime** | `opencode` |
| **Provider** | `openai-compatible` (shown as OpenAI-compatible) |
| **Model server (gateway)** | The address of the OpenAI interface, with its `/v1`: `http://litellm:4000/v1` |
| **Model** | The name the gateway gives the model, with no provider in front. It may contain slashes: `ai-hub/deepseek-v4-flash-sovereign` |
| **Secret of the model key** | The **name** of a stored secret that holds the key of the gateway. Not empty: a gateway that needs no key still needs a secret, with any text |

The same agent as a draft through the API:

```json expected=gateway-opencode-settings
{"runtime": "opencode", "ext_provider": "openai-compatible", "ext_gateway": "http://litellm:4000/v1", "model": "ai-hub/deepseek-v4-flash-sovereign", "ext_secret": "LITELLM_KEY", "push": false}
```

The job gives OpenCode a provider named `custom-gateway` with this configuration. The key is not in it: `apiKey` names the environment variable that the job fills with the key, and only OpenCode's process sees that variable.

```json expected=gateway-opencode-config
{"custom-gateway": {"npm": "@ai-sdk/openai-compatible", "name": "Gateway", "options": {"baseURL": "http://litellm:4000/v1", "apiKey": "{env:OPENARTIFACT_GATEWAY_KEY}"}, "models": {"ai-hub/deepseek-v4-flash-sovereign": {"name": "ai-hub/deepseek-v4-flash-sovereign"}}}}
```

OpenCode brings the package `@ai-sdk/openai-compatible` with it, so the job downloads nothing and the tools volume and the image stay as they are.

## Claude Code

| Setting | What to set |
|---|---|
| **Runtime** | `claude_code` |
| **Provider** | `anthropic` sends the key as an API key (the header `x-api-key`); `anthropic-bearer` sends it as a bearer token (the header `Authorization`, shown as Anthropic interface, bearer token) |
| **Model server (gateway)** | The address without a path: `http://litellm:4000`. Claude Code adds `/v1/messages` |
| **Model** | The name the gateway gives the model, free text, also with slashes |
| **Secret of the model key** | The **name** of the stored secret that holds the key of the gateway |

A gateway reads the key in one of the two headers; which one is its own matter. If the gateway answers with `401`, take the other provider. `anthropic-bearer` works only with a gateway, so it needs the address.

```json expected=gateway-claude-settings
{"runtime": "claude_code", "ext_provider": "anthropic-bearer", "ext_gateway": "http://litellm:4000", "model": "ai-hub/deepseek-v4-flash-sovereign", "ext_secret": "LITELLM_KEY", "push": false}
```

## What the run does with the key

The key goes only into the environment of the program, as for every external agent: not into the prompt, the arguments, the configuration text, the step's result or its errors, where it is masked if the program repeats it. The program can read it, as it can read any model key; use a key with a budget and an expiry ([Operate the Docker deployment](../guides/operations.md#a-model-key-with-a-budget-and-an-expiry-litellm)).

The job runs in the network of agent jobs, not in that of the application, and reaches the gateway from there ([Security](../guides/security.md)). A name such as `litellm` resolves only when the gateway is on that network too.

## When something is missing

A draft may be unfinished. **Publish** says what a provider of a gateway needs:

```text expected=err-gateway-missing
The provider openai-compatible needs the address of the model server: set the Model server (gateway)
The provider openai-compatible needs the name of the model at the gateway, such as ai-hub/model-name
Name the secret that holds the model key
```

A model name with a space is refused when you save:

```text expected=err-gateway-model
The model at the gateway is a name such as ai-hub/model-name, without spaces
```

A **dry run** names the gateway and the model and sends nothing:

```text expected=dry-gateway
Dry run: would have run OpenCode through the model server http://litellm:4000/v1 (model ai-hub/deepseek-v4-flash-sovereign)
```

## What is not there

OpenArtifact does not add `/v1` to an address, sends no extra headers, asks the gateway for no list of models (the suggestions stay empty for these providers), registers one model for each agent and sets no context limit for it.
