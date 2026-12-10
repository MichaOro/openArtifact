# ADR-173: A fallback model of an agent

**Status:** Accepted (by the owner's order of 2026-12-10)  
**Date:** 2026-12-10  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-046](046-optional-model-and-limit-settings.md) (the optional model and limit settings of an agent)  
**Amended by:** —  
**Implemented in:** `agents/schemas.py` (`fallback_provider_id`, `fallback_model`, `OVERRIDABLE`, `LIMIT_KEYS`), `agents/resolve.py` (`pick_fallback`, `candidates_of`, `freeze`), `agents/runtimes.py` (`INTERNAL_ONLY`), `agents/service.py` (`publish_problems`, `preview`, `node_hints`), `agents/providers.py` (`_references`), `graph/nodes/agent.yaml`, `static/js/agents/editor-page.js`, `model.js`, `version-view.js`, `runtime-model.js`, `static/js/editor/agent-inspector.js`; no migration  
**Affected chapters:** handbook pages *Models and how one is chosen*, *The Agent node*, *When a request fails*

## 1. Context

An agent asks one model. When that model is switched off, rate limited or down, the node fails, although a second model of the same or another provider could have answered. The owner wants an agent to name a second model and a node to override it, as it overrides the provider and the model today (ADR-046, ADR-053). This decision is only the setting and what it resolves to; the switch in the agent loop, and the display of the candidates in the step, are later changes of the same epic and append their own sections here.

## 2. Decision

**Two settings.** An agent has `fallback_provider_id` and `fallback_model`, both not set by default (no fallback, a run behaves exactly as before). They are stored in the JSON of the draft and of every published version, so there is no migration. Both are node overrides (`OVERRIDABLE`) and part of *Model & Limits* (`LIMIT_KEYS`): switching that area off switches the fallback off with the main model.

**What they mean.** The fallback follows the rule of the main model: a not set provider is the provider of the main model (not the default provider); a not set model is the default model of the fallback provider; a model the agent chose for its own fallback provider is kept only while the provider in effect is that one. A node overrides each of the two on its own. A node switches the fallback of its agent off by storing an empty text in either setting (`null` is "not set" and inherits, as for every override).

**Candidates.** Resolving gives `settings.candidates`: an ordered list of `{provider_id, model}`, the main model first, then the fallback when there is one, at most two entries. The main model stays in `provider_id` and `model` for every existing reader. The frozen node also keeps the provider of the fallback (`fallback_provider`, never a key) so a run does not read the providers again. A node with any problem has no candidates and fails as before.

**What is refused.** The same checks as for the main model, with their own words: the provider of the fallback exists, its model is switched on for it, the fallback is not the main model, and a fallback needs a usable main model ("A fallback is set but there is no usable main model to fall back from"). Saving a draft refuses with 422 what needs no provider to decide (the fallback names the main model; an external runtime has a fallback); the rest is a `problem` of the draft, refuses publishing and republishing with 422, is a warning when a node is saved, a problem of the preview and an error of the frozen node, as the main model is. A provider or a model that a fallback names cannot be deleted (409), as for the main model.

**External runtimes** (ADR-116, addendum 2) have no fallback: both settings are internal-only, so Claude Code and OpenCode refuse them (422, "does not apply to ...", never ignored), the editor does not offer them with an external runtime and the setting says so in its help.

**The editor.** The agent's *Model & Generation* card and the node window show one provider field and one model field each, with the widgets of the main model; the node window shows where the value comes from (agent or node) and offers *No fallback* to switch the fallback of the agent off for the node. Labels exist in German and English.

A later change may turn the single fallback into an ordered list; the candidate list is already a list so that readers do not change.

## 3. Consequences

An agent can name a second model and a node can change or clear it; nothing uses it yet, so no run changes. The two settings are also fields of the assistant's tool that edits a draft and of the API, which the golden files of the tools and of the node catalogue show. A fallback that has become unusable (provider deleted outside the guard, model switched off) fails the node with its reason, the same way the main model does; it is not dropped silently. A node cannot say "the main model's provider" for a fallback once its agent names another provider; it clears the fallback or names one.
