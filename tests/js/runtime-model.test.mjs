/* The runtime of an agent without the DOM (static/js/agents/runtime-model.js): the lists come from the server's registry, the button of a
 * runtime row follows the installed and the pinned version, and the notice appears for "not installed" only. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { agentChips, optionsOf } from "../../openartifact/static/js/agents/model.js";
import {
  CHOICE_FREE,
  CHOICE_OWN,
  EXTERNAL_KEYS,
  gitCredentials,
  INTERNAL_KEYS,
  installButton,
  installNotice,
  interfaceLabel,
  isExternal,
  keyless,
  keylessProvider,
  maintainedProviders,
  needsGateway,
  openRouterSecret,
  providerChoices,
  providerLabel,
  providersOf,
  reasonText,
  runtimeChoices,
  runtimeOf,
  SOURCE_FREE,
  SOURCE_MAINTAINED,
  SOURCE_OWN,
  sourceOf,
  stateText,
  stateTone,
  suggestionsOf,
} from "../../openartifact/static/js/agents/runtime-model.js";

const CATALOG = {
  runtimes: [
    { key: "internal", label: "OpenArtifact", cli: null, interface: "openai_chat", maintained: false, providers: [] },
    {
      key: "claude_code",
      label: "Claude Code",
      cli: "claude-code",
      interface: "anthropic_messages",
      maintained: true,
      providers: [
        { key: "anthropic", key_variable: "ANTHROPIC_API_KEY", keyless: false, needs_gateway: false, models: ["sonnet", "opus"] },
        { key: "anthropic-bearer", key_variable: "ANTHROPIC_AUTH_TOKEN", keyless: false, needs_gateway: true, models: ["sonnet"] },
      ],
    },
    {
      key: "opencode",
      label: "OpenCode",
      cli: "opencode",
      interface: "openai_chat",
      maintained: true,
      providers: [
        { key: "opencode", key_variable: "OPENCODE_API_KEY", keyless: true, needs_gateway: false, models: ["opencode/deepseek-v4.1-flash-free"] },
        { key: "openrouter", key_variable: "OPENROUTER_API_KEY", keyless: false, needs_gateway: false, models: [] },
        { key: "openai-compatible", key_variable: "OPENARTIFACT_GATEWAY_KEY", keyless: false, needs_gateway: true, models: [] },
      ],
    },
  ],
};

test("the runtimes, providers and suggestions are the catalog's, in its order", () => {
  assert.deepEqual(runtimeChoices(CATALOG).map(([value]) => value), ["internal", "claude_code", "opencode"]);
  assert.deepEqual(providersOf(CATALOG, "opencode").map((p) => p.key), ["opencode", "openrouter", "openai-compatible"]);
  assert.deepEqual(providersOf(CATALOG, "internal"), []);
  assert.deepEqual(suggestionsOf(CATALOG, "claude_code", "anthropic"), ["sonnet", "opus"]);
  assert.deepEqual(suggestionsOf(CATALOG, "opencode", "openrouter"), []);
  assert.deepEqual(suggestionsOf(CATALOG, "opencode", "nope"), []);
});

test("an agent without a runtime is internal, and an external one needs no switch to show its tab", () => {
  assert.equal(runtimeOf({}), "internal");
  assert.equal(isExternal("internal"), false);
  assert.equal(isExternal("opencode"), true);
  assert.equal(optionsOf({ runtime: "claude_code", limits_enabled: false }).limits, true);
  assert.equal(optionsOf({ runtime: "internal", limits_enabled: false }).limits, false);
});

test("the settings of the two kinds of runtime do not overlap", () => {
  assert.deepEqual(EXTERNAL_KEYS.filter((key) => INTERNAL_KEYS.includes(key)), []);
});

test("the branch settings of an external runtime are saved with it and cleared with it when the runtime goes back to the internal one (ADR-183)", () => {
  assert.deepEqual(EXTERNAL_KEYS.filter((key) => key.startsWith("branch")), ["branch", "branch_missing"]);
});

test("the target of a branch is saved with an external runtime and cleared with it when the runtime goes back to the internal one (ADR-183)", () => {
  assert.ok(EXTERNAL_KEYS.includes("target"));
  assert.equal(EXTERNAL_KEYS.filter((key) => INTERNAL_KEYS.includes(key)).length, 0);
});

test("bringing the target in is saved with an external runtime, after the target, and cleared with it (ADR-183)", () => {
  assert.ok(EXTERNAL_KEYS.includes("bring_in"));
  assert.ok(EXTERNAL_KEYS.indexOf("bring_in") > EXTERNAL_KEYS.indexOf("target"));
  assert.equal(EXTERNAL_KEYS.filter((key) => INTERNAL_KEYS.includes(key)).length, 0);
});

test("only a free model of OpenCode's own provider needs no key", () => {
  assert.equal(keyless(CATALOG, "opencode", "opencode", "opencode/deepseek-v4.1-flash-free"), true);
  assert.equal(keyless(CATALOG, "opencode", "opencode", ""), true);
  assert.equal(keyless(CATALOG, "opencode", "opencode", "opencode/big-pickle"), false);
  assert.equal(keyless(CATALOG, "opencode", "openrouter", ""), false);
  assert.equal(keyless(CATALOG, "claude_code", "anthropic", ""), false);
});

test("a provider that needs a gateway is the catalog's word, and the editor adds the address setting when one is chosen (ADR-116, update of 2026-12-13)", () => {
  assert.equal(needsGateway(CATALOG, "opencode", "openai-compatible"), true);
  assert.equal(needsGateway(CATALOG, "claude_code", "anthropic-bearer"), true);
  assert.equal(needsGateway(CATALOG, "claude_code", "anthropic"), false);
  assert.equal(needsGateway(CATALOG, "opencode", "opencode"), false);
  assert.equal(needsGateway(CATALOG, "opencode", "anthropic-bearer"), false); // the provider of another runtime
  assert.equal(needsGateway(CATALOG, "opencode", ""), false);
  assert.equal(needsGateway(CATALOG, "internal", "openai-compatible"), false);
});

test("the two providers about a gateway say so in the select and the others show their key, which is the prefix of an OpenCode model", () => {
  assert.equal(providerLabel("openai-compatible"), "OpenAI-compatible (your own gateway)");
  assert.equal(providerLabel("anthropic-bearer"), "Anthropic interface, bearer token (your own gateway)");
  assert.equal(providerLabel("openrouter"), "openrouter");
  assert.equal(providerLabel("anthropic"), "anthropic");
});

test("the notice is for a CLI that is not installed, not for an update and not while nothing is known", () => {
  const status = (state) => [{ runtime: "claude_code", state }];
  assert.match(installNotice(CATALOG, "claude_code", status("not_installed")), /Claude Code is not installed yet/);
  assert.equal(installNotice(CATALOG, "claude_code", status("update_available")), null);
  assert.equal(installNotice(CATALOG, "claude_code", status("up_to_date")), null);
  assert.equal(installNotice(CATALOG, "claude_code", []), null);
  assert.equal(installNotice(CATALOG, "internal", status("not_installed")), null);
  assert.equal(installNotice(CATALOG, "opencode", status("not_installed")), null); // the status of another runtime
});

test("the install button is on while the installed version differs from the pinned one and off when they are equal", () => {
  const row = (extra) => ({ runtime: "claude_code", installed: null, pinned: "2.1.326", state: "not_installed", can_install: true, installing: false, ...extra });
  assert.deepEqual(installButton(row({})), { label: "Install", disabled: false });
  assert.deepEqual(installButton(row({ installed: "2.1.300", state: "update_available" })), { label: "Update to 2.1.326", disabled: false });
  assert.deepEqual(installButton(row({ installed: "2.1.326", state: "up_to_date" })), { label: "Up to date: 2.1.326", disabled: true });
  assert.deepEqual(installButton(row({ can_install: false })), { label: "Install", disabled: true }); // the reason is shown beside it
  assert.equal(installButton(row({ installing: true })).disabled, true);
  assert.equal(stateText(row({})), "Not installed");
  assert.equal(stateText(row({ installed: "2.1.300", state: "update_available" })), "Installed 2.1.300, update available: 2.1.326");
});

test("the OpenRouter entry of OpenArtifact offers its secret name, only when it has one", () => {
  assert.equal(openRouterSecret([{ kind: "openai_compatible", secret_name: "X" }, { kind: "openrouter", secret_name: "OPENROUTER_KEY" }]), "OPENROUTER_KEY");
  assert.equal(openRouterSecret([{ kind: "openrouter", secret_name: null }]), null);
  assert.equal(openRouterSecret([]), null);
});

test("an agent in a list names its external runtime", () => {
  const chips = agentChips({ active: true, runtime: "opencode", published_number: 1, draft_changed: false });
  assert.deepEqual(chips[1], ["OpenCode", ""]);
  assert.equal(agentChips({ active: true, runtime: "internal", published_number: 1, draft_changed: false }).length, 2);
});

test("the state badge has a tone and a reason is told in the user's language, the server's own text when unknown", () => {
  assert.equal(stateTone({ state: "not_installed" }), "neutral");
  assert.equal(stateTone({ state: "update_available" }), "yellow");
  assert.equal(stateTone({ state: "up_to_date" }), "green");
  assert.equal(reasonText({ reason: null, reason_code: null }), null);
  assert.match(reasonText({ reason: "x", reason_code: "network_off" }), /OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED/);
  assert.equal(reasonText({ reason: "the server's words", reason_code: "other" }), "the server's words");
});

test("the git credential list holds the enabled GitHub tokens only, by name", () => {
  const credentials = [
    { name: "GITHUB_TOKEN", type: "github_pat", status: "active" },
    { name: "OLD_TOKEN", type: "github_pat", status: "disabled" },
    { name: "TAVILY", type: "tavily_api_key", status: "active" },
  ];
  assert.deepEqual(gitCredentials(credentials), ["GITHUB_TOKEN"]);
  assert.deepEqual(gitCredentials(undefined), []);
});

// ── the model source (ADR-184, 5.2): one choice that says which settings of the model apply ──

const PROVIDERS = [
  { id: "a", name: "LiteLLM", interfaces: {} },
  { id: "b", name: "Anthropic API", interfaces: { anthropic_messages: { base_url: "https://api.anthropic.com", key_header: "x-api-key" } } },
];

test("OpenCode lists every provider of the application and then its free models; no own connection is offered", () => {
  const choices = providerChoices(CATALOG, "opencode", PROVIDERS);
  assert.deepEqual(choices.map((c) => c.value), ["a", "b", CHOICE_FREE]);
  assert.deepEqual(choices.map((c) => c.text), ["LiteLLM", "Anthropic API", "OpenCode's free models"]);
  assert.deepEqual(choices.map((c) => c.disabled), [false, false, false]);
});

test("Claude Code lists the providers; one without the Anthropic interface is shown disabled with the interface named, never hidden, and it has no free models", () => {
  const choices = providerChoices(CATALOG, "claude_code", PROVIDERS);
  assert.deepEqual(choices.map((c) => c.value), ["a", "b"]);
  assert.deepEqual(choices.map((c) => c.disabled), [true, false]);
  assert.match(choices[0].text, /^LiteLLM \(Anthropic Messages interface missing/);
  assert.equal(choices[1].text, "Anthropic API");
});

test("the internal runtime and an unknown catalog have no provider choice, and the own connection is listed only while the agent has one", () => {
  assert.deepEqual(providerChoices(CATALOG, "internal", PROVIDERS), []);
  assert.deepEqual(providerChoices(null, "opencode", PROVIDERS), []);
  assert.equal(providerChoices(CATALOG, "opencode", PROVIDERS, SOURCE_MAINTAINED).some((c) => c.value === CHOICE_OWN), false);
  assert.equal(providerChoices(CATALOG, "opencode", PROVIDERS, SOURCE_OWN).at(-1).value, CHOICE_OWN);
});

test("a runtime the catalog does not call maintained has no choice, and a source a configuration has is kept even then: a configured value is never hidden", () => {
  const own = { runtimes: CATALOG.runtimes.map((kind) => (kind.key === "claude_code" ? { ...kind, maintained: false } : kind)) };
  assert.deepEqual(providerChoices(own, "claude_code", PROVIDERS, SOURCE_OWN), []);
  assert.equal(providerChoices(own, "claude_code", PROVIDERS, SOURCE_MAINTAINED).length, 2);
});

test("the source is told from the data: provider_id is the first, a keyless provider with a free model and no secret or address the third, the rest the second", () => {
  const opencode = { runtime: "opencode" };
  assert.equal(sourceOf(CATALOG, { ...opencode, provider_id: "p1", model: "ai-hub/m" }), SOURCE_MAINTAINED);
  assert.equal(sourceOf(null, { ...opencode, provider_id: "p1" }), SOURCE_MAINTAINED); // before the catalog is here
  assert.equal(sourceOf(CATALOG, { ...opencode, ext_provider: "opencode", model: "opencode/deepseek-v4.1-flash-free" }), SOURCE_FREE);
  assert.equal(sourceOf(CATALOG, { ...opencode, ext_provider: "opencode" }), SOURCE_FREE); // no model yet: the free ones are the suggestions
  assert.equal(sourceOf(CATALOG, { ...opencode, ext_provider: "opencode", model: "opencode/big-pickle" }), SOURCE_OWN); // a paid model needs a key
  assert.equal(sourceOf(CATALOG, { ...opencode, ext_provider: "opencode", ext_secret: "OPENCODE_API_KEY" }), SOURCE_OWN);
  assert.equal(sourceOf(CATALOG, { ...opencode, ext_provider: "openai-compatible", ext_gateway: "http://litellm:4000/v1", ext_secret: "K", model: "m" }), SOURCE_OWN);
  assert.equal(sourceOf(CATALOG, opencode), SOURCE_MAINTAINED); // nothing chosen yet: the provider is the first choice
  assert.equal(sourceOf({ runtimes: [{ key: "opencode", maintained: false, providers: [] }] }, opencode), SOURCE_OWN); // a runtime that cannot use the providers of the application
  assert.equal(sourceOf(CATALOG, { runtime: "claude_code", ext_provider: "anthropic" }), SOURCE_OWN);
  assert.equal(sourceOf(CATALOG, { runtime: "claude_code", provider_id: "p1", model: "ai-hub/m" }), SOURCE_MAINTAINED); // Claude Code has no free provider: only these two
  assert.equal(sourceOf(CATALOG, { provider_id: "p1" }), SOURCE_OWN); // the provider of an internal agent is no model source
});

test("the maintained providers a runtime can use are the ones that offer the interface it speaks, and every provider offers the one at its own address", () => {
  const providers = [{ id: "a", name: "LiteLLM", interfaces: {} }, { id: "b", name: "Both", interfaces: { anthropic_messages: { base_url: "http://litellm:4000" } } }];
  assert.deepEqual(maintainedProviders(CATALOG, "opencode", providers).map((p) => p.id), ["a", "b"]);
  assert.deepEqual(maintainedProviders(CATALOG, "claude_code", providers).map((p) => p.id), ["b"]);
  assert.deepEqual(maintainedProviders(CATALOG, "opencode", undefined), []);
  assert.deepEqual(maintainedProviders(null, "opencode", providers), []);
  assert.equal(keylessProvider(CATALOG, "opencode"), "opencode");
  assert.equal(keylessProvider(CATALOG, "claude_code"), null);
});

test("the interface a runtime speaks is named in words, for the note that no provider fits", () => {
  assert.equal(interfaceLabel(CATALOG, "claude_code"), "Anthropic Messages");
  assert.equal(interfaceLabel(CATALOG, "opencode"), "OpenAI chat");
  assert.equal(interfaceLabel(CATALOG, "nope"), "");
  assert.equal(interfaceLabel(null, "opencode"), "");
});

test("provider_id is in neither list of keys: with an external runtime only the Provider of the runtime card sets it", () => {
  assert.equal(EXTERNAL_KEYS.includes("provider_id"), false);
  assert.equal(INTERNAL_KEYS.includes("provider_id"), false);
});
