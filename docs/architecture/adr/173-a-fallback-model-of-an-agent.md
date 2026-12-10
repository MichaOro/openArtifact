# ADR-173: A fallback model of an agent

**Status:** Accepted (by the owner's order of 2026-12-10)  
**Date:** 2026-12-10  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-046](046-optional-model-and-limit-settings.md) (the optional model and limit settings of an agent)  
**Amended by:** —  
**Implemented in:** `agents/schemas.py` (`fallback_provider_id`, `fallback_model`, `OVERRIDABLE`, `LIMIT_KEYS`), `agents/resolve.py` (`pick_fallback`, `candidates_of`, `freeze`), `agents/runtimes.py` (`INTERNAL_ONLY`), `agents/loop.py` (`Candidate`, `switching`, the request in `ask`), `agents/completion.py` (`quota_stops`, `Outcome.transient`, `Outcome.quota`), `agents/client.py` (`is_quota`, `is_too_long`), `agents/runtime.py` (`_fallback_of`), `engine/executors.py` (the key of the fallback provider), `agents/service.py` (`publish_problems`, `preview`, `node_hints`), `agents/providers.py` (`_references`), `graph/nodes/agent.yaml`, `static/js/agents/editor-page.js`, `model.js`, `version-view.js`, `runtime-model.js`, `static/js/editor/agent-inspector.js`; for the display (section 5) `agents/runtime.py` and `agents/loop.py` (`fallback_used`), `graph/field_schema.py` (`RESERVED_NAMES`), `static/js/agents/fallback-model.js`, `model.js` (`agentFacts`), `view.js` (`detailView`), `static/js/execution/trace-model.js`, `trace-view.js`, `flow-panel.js`, `static/js/editor/mapping-validity-model.js`; no migration  
**Affected chapters:** handbook pages *Models and how one is chosen*, *The Agent node*, *When a request fails*

## 1. Context

An agent asks one model. When that model is switched off, rate limited or down, the node fails, although a second model of the same or another provider could have answered. The owner wants an agent to name a second model and a node to override it, as it overrides the provider and the model today (ADR-046, ADR-053). This decision is only the setting and what it resolves to; the switch in the agent loop is section 4; the display of the candidates in the step is section 5.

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

## 4. The switch

A run asks the main model first. When that request ends with a failure that another model may cure, the agent loop asks **the same request again at the fallback** instead of failing the step (`ask` in `agents/loop.py`).

**Which failures switch.** The failure of the main model's request, after the tries the main model has (setting `retries`, `agents/completion.py`):

- `timeout` and `unavailable` that can pass: a timeout, no connection or a network error, HTTP 408, 429 and 5xx. `switching()` asks for a failure that is transient *and* of one of the two kinds, so an address the node may not reach or an answer that is not a chat answer (`unavailable` without being transient) does not switch.
- **A used-up quota or credit** (`is_quota` in `agents/client.py`, the smaller defensive rule): HTTP 402, or HTTP 429 whose text names a quota, a credit or the billing (`quota`, `credit`, `billing`). It switches **at once**: with a fallback the request is not tried again (`quota_stops`), because a retry does not help. A 429 without those words is a rate limit that passes and keeps its tries first. The rule reads the text the provider gave (up to 300 characters); a provider that says it in other words is a rate limit to us, and still switches after its tries, which is the safe side. Without a fallback the request is tried as before.

**What does not switch** and ends the step exactly as today: HTTP 400 and the other refusals (`refused`), 401 and 403 (`permission_denied`), 404, a secret that does not exist (`credentials_missing`, the node fails before any request; the secret of the fallback provider is resolved with the main one, so its absence fails the node the same way), an answer that does not fit the answer format (`result_invalid`, `result_missing`), and the limits of the agent itself (token budget, time of the node, rounds, no progress): they are not a failure of the model, and a second model would hit them in the same way. A failure with no time left of the node does not switch either, there is nothing to ask with.

**What is shared.** The conversation (`messages`) is the same; the fallback reads what the main model found. The switch holds for the **rest of the step**: later requests, the final request after a limit and the wrap-up ask the fallback and never the main model again. A **second visit** of the node (*Retry on fail*, a loop) is a new run of the loop and starts at the main model. The limits count over both models: the time of the node (`total_timeout`) is one clock, the fallback gets what the main model left; the tokens (`usage`, the token budget) and the rounds are one count, a switch inside a request is one round; the request timeout and its growth after a timeout apply afresh to each model. The run's `usage` sums both.

**The context window.** The fallback may have a smaller one. The application does not know the window of a model, so it learns it from the answer: when the fallback refuses a request as too long (413, or a 400 or 422 that says so, `is_too_long`), the loop asks again once from the shortened conversation the final request after a limit reads (`WRAP_UP_RESULT_CHARS`, `WRAP_UP_OLDER_CHARS`), and every later request of the step reads that view. When even that does not fit (or there is nothing shorter), the step fails with "The conversation does not fit the context window of the fallback model, also not shortened (...)".

**When the fallback fails too.** The step fails once; its error kind is the one of the **last** model's failure, and the reason names both: `main PROVIDER/MODEL: ERROR; fallback PROVIDER/MODEL: ERROR`. When the main model and the fallback both failed the request of one round, no wrap-up request follows (a third request to a model that just failed does not help); a fallback that fails in a later round after tools ran is treated like a main model (one request from a shorter conversation), and its failure names both models too. A step without a fallback is unchanged: same reasons, kinds and data.

**What the step records** (for the display, section 5). The step's `data` and `detail` keep `provider` and `model` as they were: for a step that switched they are the **fallback's** (the model that answered). `fallback` is the list of the models that were asked and did not answer, `[{provider, model, error_kind, reason}]` (the provider by name, as `data.provider`); it is there from the moment of the switch, so a step that failed shows it too, and absent for a step that never switched. Every round (`turn`) of an agent that has a fallback carries `provider` and `model` of the model that answered it (or was asked last), and each of its `attempts` the `model` as `PROVIDER/MODEL`. Steps of agents without a fallback have none of these fields. External runtimes are not touched: they have no fallback.

## 5. The display and `fallback_used`

**`data.fallback_used`.** A step of an agent **with** a fallback has the boolean `data.fallback_used`: `false` from the start, `true` from the moment of the switch (so also for a step that failed after it, when the fallback failed too). A later node reads it as `${(Agent).data.fallback_used}`. A step of an agent without a fallback has no new key (`fallback_used` is not written, as `fallback` is not): its data stay byte for byte as before. `fallback` and `fallback_used` are reserved names of the answer format (`field_schema.RESERVED_NAMES`), like the other data an agent leaves, because the fields of an answer are merged into the data.

**What is shown, where.** One plain line, built by `fallbackLine` (`static/js/agents/fallback-model.js`), in German and English: `Fallback used: Backup/backup answered because Local/main failed (Timeout after 60 s)`; with several skipped models each is listed. It shows only for a fallback that **answered**: when the fallback failed too the model on record is the one that was skipped last, nobody answered, and the reason of the failed step already names both models. A reason is cut at 200 characters in the line; the whole text stays in `data.fallback`. The line stands where the model of the step is shown, and then replaces the plain `provider: model` fact, so the main model is never shown as the model that answered:

- the facts line of a step in the history of a card and in the step window of the execution page (`agentFacts`);
- the block *Request, prompts, inputs, attempts* of the step (`detailView`);
- above the rounds of the Execution Trace, where each round also names the model of its request (`turn.provider`, `turn.model`) and each attempt its `model`, when the step has a fallback. A round before the switch names the main model, the rounds after it the fallback.

A step without a switch, or of an agent without a fallback, looks as before. The logic is pure (`fallbackNotice`, `fallbackLine`, `roundModel`) and tested without a browser (`tests/js/fallback-model.test.mjs`).

**Mocks (ADR-087, ADR-172).** The fields of the step are ordinary `data`. *Keep as mock* and *Use the result of the last run* copy the data of the step without the marks `mock` and `dry_run`, so `fallback` and `fallback_used` go into the mock unchanged, and a mocked step hands them over as they were. A dry run can therefore replay a run in which the fallback answered, and a later node reads `fallback_used` from it.

**Consequences.** The switch and its display are complete for the internal runtime. The `signal` events of a running agent carry no model yet; while an agent works the trace names no model for a round, and the stored round (read once the round is finished) does.
