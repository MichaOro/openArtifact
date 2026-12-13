---
id: assistant-settings
title: Settings of the assistant
summary: The tab Assistant in Settings > Personal - provider and model, the tools and Allow writes, the GitHub token, the limits of a session with their bounds, saving, and the messages of a setting that cannot be saved.
order: 1920
since: 0.1.0
tags: [assistant, settings, provider, model, limits, token budget, time limit, requests per session, github token, save]
---

# Settings of the assistant

The assistant has one definition for the whole installation. You set it on the tab **Assistant** of **Settings > Personal**. This page lists every field with its default and bounds. The tools are chosen on the same tab and explained on [The tools of the assistant](assistant-tools.md) and [What the assistant may change](assistant-writes.md).

## Set it up

1. Add a provider and enable at least one model ([Adding a provider](llm-providers-setup.md)). The assistant uses the same providers and models as an [agent](agents.md).
2. Open **Settings > Personal** and the tab **Assistant**. The page says: "The assistant works with the board for you. Its instructions are fixed in the code and cannot be changed here."
3. Choose **Provider** and **Model**, or leave both empty to use the default provider and its default model.
4. Switch on the tools you want under **Enabled tools**. **Nothing is on by default**: a new installation gives the assistant no tool, and with none on, the assistant "can only answer in words and cannot look at or change anything" (the page shows this sentence under the tool list).
5. Press **Save**. The status line says "Saved. New sessions use this definition."

A conversation keeps the definition it **started with**. A change takes effect for the next conversation, not for one that is running.

## The fields

The form has three sections.

### Model

| Field | Stored key | Default | What it does |
|-------|-----------|---------|--------------|
| **Provider** | `provider_id` | empty | The provider the assistant asks. Empty uses the default provider. The list shows "Default provider ({name})" or "Default provider (none set)", and a provider without an enabled model as "{name} (inactive)". |
| **Model** | `model` | empty | A model enabled for the provider. Empty uses the default model of the provider ("Default model ({name})"). Without a provider the field says "No provider". |

The runtime is always the application's own; there is no field for it. The instructions of the assistant (its system prompt) are fixed and are neither a field nor part of any interface.

### Tools

| Field | Stored key | Default | What it does |
|-------|-----------|---------|--------------|
| **Enabled tools** | `enabled_tools` | none | The tools the assistant may use. "A tool that is off does not exist for it." |
| **Allow writes** | `allow_writes` | off | "Off holds back every tool that changes something." Publishing and credentials are never done by the assistant, whatever is set here. |
| **GitHub token** | `github_credential` | empty | A credential of the type GitHub access token that the tools reading GitHub use. Empty ("No token (public data only)") reads public data only, with a lower limit of GitHub. The token is used by those tools only and is never shown to the assistant. |

The list of **Enabled tools** is a tree: first the provider (**OpenArtifact**, **GitHub**), then the access (**Read**, **Write (only with Allow writes)**), then for OpenArtifact the area (**Cards**, **Pipelines**, **Agents**, **Guards**, **Handbook**). Each level has a switch and a count ("{on} of {total}"); a switch is on only when everything below it is on.

### Limits

Every conversation has limits so that a model that loops cannot run for ever.

| Field | Stored key | Default | Bounds | What happens at the limit |
|-------|-----------|---------|--------|---------------------------|
| **Requests per session** | `max_iterations` | 100 | 1 to 500 | The number of requests to the model while it uses tools. At the limit the conversation ends as "Limit". |
| **Token budget** | `token_budget` | off | 1,000 to 10,000,000 | Switch it on to limit the tokens of one conversation (the switch starts at 200,000). At the limit the assistant answers from what it has. |
| **Time limit** | `total_timeout_seconds` | 900 | 1 to 1800 | The most seconds one conversation may run. |
| **Parallel sessions** | `max_parallel_sessions` | 1 | 1 to 1 | For now there is one: a second conversation waits for the first. |

When a limit is reached the conversation gets the mark **Limit** in the history, the panel says "The assistant reached its limit and stopped." and the assistant writes a last answer from what it found. That answer may be incomplete. Ask again, in smaller steps, or raise the limit.

## Messages when saving fails

A field that is invalid is refused with HTTP status 422 and nothing is saved. The page shows the text:

| Message | Cause and cure |
|---------|----------------|
| `Requests per session: use a number from 1 to 500` | A number outside the bounds. The same form is used for `Token budget: use a number from 1000 to 10000000`, `Time limit (seconds): use a number from 1 to 1800` and `Parallel sessions: use a number from 1 to 1`. |
| `Provider: Model "NAME" is not enabled for provider "PROVIDER"` | Enable the model in the provider first ([Models and how one is chosen](llm-providers-models.md)). |
| `Provider: The provider of the agent no longer exists` | The provider you had chosen was deleted. Choose another one. (The words "of the agent" are the application's own text for providers in general.) |
| `GitHub token: there is no credential named 'NAME'` | The credential was deleted. Choose another one or leave the field empty. Other texts: `GitHub token: 'NAME' is not a GitHub access token` and `GitHub token: the credential 'NAME' is switched off`. |
| `Tools: 'NAME' is not a tool of the assistant` | A tool name that does not exist. The page never offers one, so this appears only to a program that writes the setting directly. |

A tool that the application no longer has is **ignored** and the page shows "Tools: 'NAME' is no longer a tool of the assistant and is ignored"; the rest of the setting stays.

When no provider is usable at the moment a conversation starts, the panel shows the reason, for example "Provider: No provider is set and there is no default provider".

## Handbook and update

The same tab has a section **Handbook** with the button **Update handbook**. It is explained on [The handbook as the assistant's knowledge](assistant-handbook.md).

## Related pages

[The application assistant](assistant.md); [LLM providers and models](llm-providers.md); [Typical messages of the assistant](assistant-mistakes.md).
