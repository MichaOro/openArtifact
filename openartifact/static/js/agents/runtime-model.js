/* The runtime of an agent without the DOM (ADR-116, addendum 2): which providers and model suggestions a runtime has, what the
 * editor shows for it and the notice for a CLI that is not installed. The lists themselves come from the server
 * (GET /api/agents/runtime-catalog, agents/runtimes.py is the one registry); these functions only read them. */
import { t } from "../i18n.js";

export const INTERNAL = "internal";

/** The settings that only the external runtimes have (agents/runtimes.py EXTERNAL_ONLY); with the internal runtime they are all null. */
export const EXTERNAL_KEYS = ["ext_provider", "ext_secret", "ext_gateway", "repo", "base", "branch", "branch_missing", "target", "bring_in", "push", "git_secret", "max_turns", "bare", "timeout_seconds"];

/** The settings only the internal runtime has (INTERNAL_ONLY): with an external runtime they are all sent as not set. `provider_id` is not among them: with an
 * external runtime it is a provider maintained in the application (ADR-184), which the editor sends only with that Model source. */
export const INTERNAL_KEYS = ["fallback_provider_id", "fallback_model", "temperature", "max_tokens", "request_timeout_seconds", "total_timeout_seconds", "retries", "max_iterations", "token_budget", "tool_result_chars", "repeat_hint_after", "on_limit"];

export const isExternal = (runtime) => Boolean(runtime) && runtime !== INTERNAL;

/** The runtime a configuration has (not set: internal). */
export const runtimeOf = (config) => config?.runtime || INTERNAL;

const kinds = (catalog) => catalog?.runtimes ?? [];

/** The text of a runtime in the select and in the chips. */
export function runtimeLabel(catalog, runtime) {
  if (runtime === INTERNAL || !runtime) return t("agents.runtime.internal");
  return kinds(catalog).find((kind) => kind.key === runtime)?.label ?? runtime;
}

/** The runtimes in the select, in the server's order: `[value, text]`. */
export const runtimeChoices = (catalog) => kinds(catalog).map((kind) => [kind.key, runtimeLabel(catalog, kind.key)]);

/** The providers of an external runtime (the catalog's own entries; none for the internal one). */
export const providersOf = (catalog, runtime) => kinds(catalog).find((kind) => kind.key === runtime)?.providers ?? [];

/** Whether the provider only works through the operator's own gateway (the catalog says so): choosing it adds the setting for the address (ADR-116, update of 2026-12-13). */
export const needsGateway = (catalog, runtime, provider) => Boolean(providersOf(catalog, runtime).find((p) => p.key === provider)?.needs_gateway);

/** The text of a provider in the select: its key (it is the prefix of an OpenCode model), and a longer word for the two providers of a gateway. */
export function providerLabel(provider) {
  if (provider === "openai-compatible") return t("agents.runtime.provider_openai_compatible");
  if (provider === "anthropic-bearer") return t("agents.runtime.provider_anthropic_bearer");
  return provider;
}

/** The model suggestions of a provider of a runtime, shown in the combobox; the field stays free text. */
export const suggestionsOf = (catalog, runtime, provider) => providersOf(catalog, runtime).find((p) => p.key === provider)?.models ?? [];

/** The names of the credentials a run may clone and push with: enabled ones of the type the server's manifest names for git (agent.yaml `git_secret`). */
export const GIT_CREDENTIAL_TYPES = ["github_pat"];
export const gitCredentials = (credentials) => (credentials ?? []).filter((c) => c.status === "active" && GIT_CREDENTIAL_TYPES.includes(c.type)).map((c) => c.name);

/** Whether a run with this provider and model needs no model key (a free model of OpenCode's own provider). */
export function keyless(catalog, runtime, provider, model) {
  if (!providersOf(catalog, runtime).find((p) => p.key === provider)?.keyless) return false;
  return !model || (model.startsWith("opencode/") && model.endsWith("-free"));
}

// ── the model source of an external runtime (ADR-184, 5.2) ──────────────────────────────────────────────────────────────────────
// The editor shows one choice. The data decides nothing new: `provider_id` set is the first, the three settings of an own connection are the second,
// and the keyless provider of a runtime is the third.

export const SOURCE_MAINTAINED = "maintained";
export const SOURCE_OWN = "own";
export const SOURCE_FREE = "free";

const kindOf = (catalog, runtime) => kinds(catalog).find((kind) => kind.key === runtime);

/** The provider a runtime offers without a key (OpenCode's own, for its free models), if it has one. */
export const keylessProvider = (catalog, runtime) => providersOf(catalog, runtime).find((p) => p.keyless)?.key ?? null;

/**
 * The model sources the runtime card offers, in the order of the select: `[value, text]`. A runtime that has only its own connection (one the catalog does not call
 * `maintained`) offers none: there is nothing to choose. `current` is kept in the list even when the runtime would not offer it: a configured value is never hidden.
 */
export function sourceChoices(catalog, runtime, current = SOURCE_OWN) {
  if (!isExternal(runtime)) return [];
  const choices = [];
  if (kindOf(catalog, runtime)?.maintained || current === SOURCE_MAINTAINED) choices.push([SOURCE_MAINTAINED, t("agents.runtime.source_maintained")]);
  choices.push([SOURCE_OWN, t("agents.runtime.source_own")]);
  if (keylessProvider(catalog, runtime) || current === SOURCE_FREE) choices.push([SOURCE_FREE, t("agents.runtime.source_free")]);
  return choices.length > 1 ? choices : [];
}

/** The model source a stored configuration has. A provider of the application is the first; a keyless provider with a free model (or none yet) and neither a secret nor a gateway is the third; the rest is an own connection. */
export function sourceOf(catalog, config) {
  const runtime = runtimeOf(config);
  if (!isExternal(runtime)) return SOURCE_OWN;
  if (config.provider_id) return SOURCE_MAINTAINED;
  const free = keylessProvider(catalog, runtime);
  if (free && config.ext_provider === free && !config.ext_secret && !config.ext_gateway && keyless(catalog, runtime, free, config.model)) return SOURCE_FREE;
  return SOURCE_OWN;
}

/** The interface a runtime speaks, in words (the catalog names it by its key): what a provider has to offer to be listed for the runtime. */
export function interfaceLabel(catalog, runtime) {
  const name = kindOf(catalog, runtime)?.interface;
  if (name === "openai_chat") return t("agents.runtime.interface_openai_chat");
  if (name === "anthropic_messages") return t("agents.runtime.interface_anthropic_messages");
  return name ?? "";
}

/** The providers of the application the runtime can use: the ones that offer the interface the runtime speaks (the catalog names it). The interface at the provider's own address, `openai_chat`, is no entry of `interfaces` but every provider offers it. */
export function maintainedProviders(catalog, runtime, providers) {
  const wanted = kindOf(catalog, runtime)?.interface;
  if (!wanted) return [];
  return (providers ?? []).filter((provider) => wanted === "openai_chat" || Boolean(provider.interfaces?.[wanted]));
}

/**
 * The notice at the top of the runtime section: the CLI is not installed. "Update available" is no warning, only "not installed" is;
 * nothing while the status is not known (a user who may not read it, a runner that did not answer).
 * @returns {string|null}
 */
export function installNotice(catalog, runtime, statuses) {
  if (!isExternal(runtime)) return null;
  const row = (statuses ?? []).find((status) => status.runtime === runtime);
  if (!row || row.state !== "not_installed") return null;
  return t("agents.runtime.not_installed_notice", { runtime: runtimeLabel(catalog, runtime) });
}

/** The words of a row of the settings page for the state of a runtime. */
export function stateText(row) {
  if (row.state === "not_installed") return t("settings.runtimes.state_not_installed");
  if (row.state === "update_available") return t("settings.runtimes.state_update_available", { installed: row.installed, pinned: row.pinned });
  return t("settings.runtimes.state_up_to_date", { installed: row.installed });
}

/** The tone of the state badge (the shared `card-label` tones): not installed is neutral, an update is yellow, up to date is green. */
export function stateTone(row) {
  return { not_installed: "neutral", update_available: "yellow" }[row.state] ?? "green";
}

/** The reason an install is not possible, in the user's language and naming the setting; the server's own text for a reason this page does not know. */
export function reasonText(row) {
  if (!row.reason) return null;
  const known = ["not_sandbox", "network_off", "runner_unreachable", "tools_unreadable"];
  return known.includes(row.reason_code) ? t(`settings.runtimes.reason_${row.reason_code}`) : row.reason;
}

/** What the install button of a row says and whether it can be pressed: enabled when the installed version differs from the pinned one. */
export function installButton(row) {
  if (row.installing) return { label: t("settings.runtimes.installing"), disabled: true };
  if (row.state === "up_to_date") return { label: t("settings.runtimes.up_to_date", { version: row.installed }), disabled: true };
  const label = row.state === "not_installed" ? t("settings.runtimes.install") : t("settings.runtimes.update_to", { version: row.pinned });
  return { label, disabled: !row.can_install };
}

/** The OpenArtifact provider of the kind OpenRouter that has a secret, if the installation has one: the editor offers its secret name for OpenCode. */
export function openRouterSecret(providers) {
  return (providers ?? []).find((provider) => provider.kind === "openrouter" && provider.secret_name)?.secret_name ?? null;
}
