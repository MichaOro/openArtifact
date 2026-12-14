---
id: llm-providers
title: LLM providers and models
summary: Where the models of an agent come from (a provider with a key and a list of models), which pages of this chapter explain adding a provider, choosing a model and what happens when a request fails.
order: 1300
since: 0.1.0
tags: [provider, model, llm, openrouter, opencode zen, openai, api key, chapter]
---

# LLM providers and models

An agent needs a language model, and the model lives on a server that is not part of OpenArtifact. This chapter is about the connection to that server: the **provider**, the **models** it offers, how an agent gets one of them, and what you see when a request goes wrong. The agents themselves are in [Agents and artificial intelligence](agents.md).

The assistant of the application (a chat panel, see its own chapter) is a different thing from the agents of a pipeline. It takes its model from the same list of providers, and nothing else of this chapter is about it.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Provider | A saved connection to a model server: a name, an address, the name of the secret with the API key, and a list of models. |
| Kind | The sort of server. There are three: **OpenAI-compatible endpoint** (any server that speaks the OpenAI chat API), **OpenRouter** and **OpenCode Zen**, the paid models of OpenCode's own service, for agents that run with OpenCode. |
| Interface | A dialect in which the server can be called. Every provider offers **OpenAI chat** at its address; it may state a second one, **Anthropic Messages**, with its own address. |
| Model | One model of a provider, named by the id the server knows (`small`, `gpt-4o`, `vendor/name`). It can be switched on or off. |
| Default provider | The provider an agent uses when it names none. At most one. |
| Default model | The model of a provider that an agent uses when it names none. |
| Secret | The stored value of an API key. The provider keeps only its name, never the key. |

## The pages of this chapter

- [Adding a provider](llm-providers-setup.md): the kinds, the dialog, the key, the interfaces, the connection test, changing and deleting a provider.
- [Models and how one is chosen](llm-providers-models.md): the model list, switching models on, models by hand, the default model, and the order in which an agent, a node and a provider decide.
- [When a request fails](llm-providers-errors.md): retries, time limits, the messages of the provider with their cures, tokens that are counted, and what is not there.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Connect OpenRouter | [Adding a provider](llm-providers-setup.md), section "OpenRouter" |
| Give OpenCode the paid models of its own service | [Adding a provider](llm-providers-setup.md), section "OpenCode Zen" |
| Connect my own server, a gateway or a local model | [Adding a provider](llm-providers-setup.md), section "An OpenAI-compatible endpoint" |
| State that a gateway answers a second interface (LiteLLM, say) | [Adding a provider](llm-providers-setup.md), section "Interfaces" |
| Understand why a provider was not saved | [Adding a provider](llm-providers-setup.md), section "The connection test" |
| Make a model usable by agents | [Models and how one is chosen](llm-providers-models.md), section "Switch a model on" |
| Add a model the server does not list | [Models and how one is chosen](llm-providers-models.md), section "Models by hand" |
| Let one agent use another model | [Models and how one is chosen](llm-providers-models.md), section "Who decides" |
| Know what happens after a rate limit or a timeout | [When a request fails](llm-providers-errors.md), section "Retries" |
| Read the tokens a run used | [When a request fails](llm-providers-errors.md), section "Tokens" |

## What this chapter does not cover

- The key itself: how a credential is stored, tested and rotated is in [Credentials and security](security.md). This chapter says only what a provider needs.
- Agents that run in a repository with Claude Code or OpenCode choose their model and key in their own settings, not from this list ([External coding agents](agents-external.md)).
