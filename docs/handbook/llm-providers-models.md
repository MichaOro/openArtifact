---
id: llm-providers-models
title: Models and how one is chosen
summary: The model list of a provider, switching models on, models defined by hand, the default model and default provider, and the order in which node, agent and provider decide which model a request uses.
order: 1320
since: 0.1.0
tags: [model, default model, default provider, refresh models, temperature, max tokens, fallback]
---

# Models and how one is chosen

An agent can use only a model that is **switched on**. This page shows where the models of a provider come from, how you switch them on, and how an agent, an Agent node and a provider together decide which model one request goes to.

## Where the models come from

- **Fetched models.** When a provider is saved, OpenArtifact reads `GET /models` of the server and stores every model it lists. They all start **switched off**. A fetched model carries the name the server gives it as its label.
- **Models by hand.** For a server that cannot list its models, or for a model the list does not show, you define the id yourself.
- OpenRouter and OpenCode Zen have only fetched models (OpenCode Zen: only its chat models that have a price).

On the provider card, **Models: N of M switched on** opens the list. **Filter models** narrows it by text.

## Switch a model on

1. Open **Settings > LLM providers** and the **Models** list of the provider.
2. Tick the model (its box is called **Use model ID**).

A model that is switched off cannot be chosen for an agent. A node or an agent that still names a model you switch off fails when its next execution starts (see the message below); an execution that is running keeps its model.

## The default model

A provider can have one **default model**. An agent that names a provider but no model gets it. Choose **Make default** next to a switched-on model; the model carries the chip **Default**. A model that is not a model of the provider is refused:

```text expected=err-default-not-model
The default model "zzz" is not a model of the provider
```

(The same refusal, with the words `"zzz" is not a model of the provider`, comes when you change the default model of a saved provider.)

## Models by hand

Type an id into **Add model** (under the list) and choose **Add model**; the model is switched on at once and carries the chip **By hand**. A model by hand exists only for an OpenAI-compatible endpoint, at most 2000 models per provider. The id must be new:

```text expected=err-model-exists
Model "hand" exists already
```

A model by hand can be deleted (the bin) unless something names it. A fetched model cannot be deleted; switch it off instead:

```text expected=err-model-fetched
A model from the provider's list cannot be deleted; switch it off instead
```

When an agent, a node or the default model of the provider names the model, the delete is refused with `The model is in use: ` and the places.

## Refresh models

**Refresh models** reads the list of the server again:

- A model that is new is added, **switched off**.
- A model that is gone from the list stays and gets the chip **No longer listed**. It cannot be chosen any more, and a node that names it fails like one whose model is switched off. Nothing is deleted behind your back.
- Models by hand are left alone.

A server without a model list answers a refresh with `HTTP 404: the endpoint has no /models. Define the models of this provider by hand.` (status 409); a server that cannot be reached with `The model list could not be read: ` and the reason (status 502).

## Who decides

Two things are decided separately for every request: the provider and the model. The first rule that has a value wins.

| | Provider | Model |
|---|---|---|
| 1 | The **Provider** setting of the Agent node, if it sets one. | The **Model** setting of the Agent node, if it sets one. |
| 2 | The provider of the **agent** (Runtime & Limits, **Provider**). | The model of the agent, but only when the provider in effect is the one the agent chose (or the default provider, when the agent chose none). |
| 3 | The **default provider**. | The **default model** of the provider in effect. |

Three consequences:

- An agent that sets nothing uses the default provider and its default model. Nothing else is tried in its place; a **Fallback model** (below) is a setting of its own.
- A node that sets a provider but no model does **not** inherit the model of the agent (it belongs to another provider): it gets the default model of the node's provider.
- A node that sets only a model uses it with the provider of the agent.

The two settings are the group **Model & Generation** of the agent (**Runtime & Limits**) and the same group in the settings of the node, where **Reset** goes back to the agent's value. The list of models in the editor offers the models that are switched on and still listed; a name that is no longer one is shown as `ID (not enabled)`.

Two more settings are in that group. **Temperature** (0 to 2) and **Max tokens** (1 to 8192) are sent to the server only when you set them; unset, the server uses its own defaults.

## The fallback model

The group **Model & Generation** has two more settings, **Fallback provider** and **Fallback model**. You set them in the agent; a node overrides them in its own settings, and **Reset** gives the agent's value back. Not set (the default) means no fallback. Resolved, they give an ordered list of at most two models: the main model first, then the fallback. The list is frozen with the choice above when an execution starts.

- The fallback follows the same rule as the main model. A fallback provider that is not set is the provider of the main model; a fallback model that is not set is the default model of the fallback provider.
- A node moves a fallback of its agent to another provider the way it moves the main model: the model of the agent belongs to the agent's provider, so the node gets the default model of the new provider.
- A node switches the fallback of its agent off by setting either of the two settings to an empty text. Resetting a setting (`null`) gives the agent's value back.
- Only the internal runtime has a fallback. With Claude Code or OpenCode both settings must stay empty: they are refused, not ignored.

The same checks as for the main model apply to the fallback when the agent is published and when a node is saved: the provider must exist, the model must be switched on for it, and the fallback must not be the main model. A fallback without a usable main model is refused with its own words:

```text expected=err-fallback-without-main
A fallback is set but there is no usable main model to fall back from
```

### When the agent turns to it

The agent asks the main model first. When that request fails for a reason another model may cure, the same request is asked again at the fallback, and the step stays there until it ends. The switch happens for:

- a timeout, no connection, a network error, HTTP `408`, `429` and `5xx`, after the main model used its **Retries**;
- a used-up quota or credit, **at once** and without a retry: HTTP `402`, or a `429` whose text names the quota, the credit or the billing.

It does **not** happen for what another model would meet in the same way. These end the step as they do without a fallback:

- HTTP `400` and the other refusals, `401` and `403` (the key is not accepted), `404`;
- a secret that does not exist;
- an answer that is not a chat answer, and an address the node may not reach;
- an answer that does not fit the answer format;
- the limits of the agent itself: token budget, time of the node, rounds, no progress; and a failure when no time of the node is left.

The limits of the node count over **both** models: the time limit is one clock, the **Token budget** and the rounds are one count, and the tokens a step reports are the sum of both. Only the **Request timeout** applies afresh to each model. A fallback with a smaller context window reads a shortened conversation, and the step fails when even that does not fit. When the fallback fails too, the step fails once and names both models ([When a request fails](llm-providers-errors.md)).

### What the step shows

A step of an agent that has a fallback says which model answered and which was skipped:

- `data.provider` and `data.model` name the model that **answered**; after a switch that is the fallback, never the main model.
- `data.fallback_used` is `true` after a switch and `false` otherwise, so a later node can read `${(Agent).data.fallback_used}`.
- `data.fallback` lists the models that were asked and did not answer: `provider`, `model`, `error_kind` and `reason` of each. It exists from the switch on, also when the step fails, and is absent when nothing switched.
- The step shows one line, for example `Fallback used: Local/large answered because Local/small failed (Timeout after 1 s)`. Each round of the Execution Trace names the model that answered its request.

A step of an agent without a fallback has none of these keys and looks as before. A mock of the step carries them unchanged, so a dry run can replay a fallback ([Dry run](pipelines-dry-run.md)).

## What is checked, and when

The choice is made once, **when an execution starts**, and kept in it: switching a model off or changing the default afterwards does not change an execution that is running. A node that cannot be given a model does not stop the start; it fails with its reason when the run reaches it, and **nothing is sent to any model**:

```text expected=err-model-not-enabled
Model "large" is not enabled for provider "Local"
```

```text expected=err-no-default-model
No model is set and provider "Bare" has no default model
```

```text expected=err-no-provider
No provider is set and there is no default provider
```

A provider the agent names that was deleted meanwhile gives `The provider of the agent no longer exists`. A node whose agent has no published version, is inactive or is missing fails with `Agent "NAME" has no published version`, `Agent "NAME" is inactive` or `No agent is chosen` ([Agents and artificial intelligence](agents.md)). **Fix:** switch the model on, choose another one, or set a default provider and a default model.

## Limits

- A model id has at most 200 characters.
- A model without tool calling cannot use tools or give a structured answer ([Agents and prompts](agents-and-prompts.md)).
- OpenArtifact keeps no information about a model (its context size, its price, its abilities). It sends what you ask for and shows what the server answers.

## Related pages

- [Adding a provider](llm-providers-setup.md) and [When a request fails](llm-providers-errors.md).
- [Agents and prompts](agents-and-prompts.md), section "Choose the model", on which model suits which job.
