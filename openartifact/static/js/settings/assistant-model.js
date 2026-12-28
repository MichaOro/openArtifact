/* Settings > Personal > Assistant without the DOM (ADR-125, cards #265, #266): what the lists of choices (GET /api/settings/assistant/options)
 * become in the form, which model belongs to which provider, the tools in their two groups, the bounds of the numbers and the body of the
 * save. The server decides what is valid; these functions only shape what it said. */
import { t } from "../i18n.js";

/** The fields the page does not draw: one session at a time for now (bounds 1 to 1), so there is nothing to choose. */
const HIDDEN_FIELDS = ["max_parallel_sessions"];

/** The keys of a save: the form's own, without what the page does not draw (a key that is left out keeps its value). */
export const SAVED_KEYS = ["provider_id", "model", "enabled_tools", "allow_writes", "github_credential", "max_iterations", "token_budget", "total_timeout_seconds"];

/** The provider a choice ends up with: the named one, else the default one. */
export function providerInEffect(providers, providerId) {
  return providers.find((p) => p.id === providerId) ?? (providerId ? null : providers.find((p) => p.default)) ?? null;
}

/** The models that can be chosen: enabled and available. */
export const usableModels = (provider) => (provider?.models ?? []).filter((m) => m.enabled && m.available);

/** The choices of the provider select: the default first; an inactive provider (no model to choose) is marked and cannot be picked, unless it is the saved one. */
export function providerChoices(providers, saved) {
  const fallback = providers.find((p) => p.default);
  const first = { value: "", label: fallback ? t("settings.assistant.default_provider_name", { name: fallback.name }) : t("settings.assistant.default_provider_none") };
  const rest = providers.map((p) => ({ value: p.id, label: p.active ? p.name : t("settings.assistant.inactive", { name: p.name }), disabled: !p.active && p.id !== saved }));
  const known = !saved || providers.some((p) => p.id === saved);
  return [first, ...rest, ...(known ? [] : [{ value: saved, label: t("settings.assistant.deleted_provider") }])];
}

/** The choices of the model select: those of the provider in effect (the default one for an empty provider); a saved model that cannot be chosen is shown marked. */
export function modelChoices(providers, providerId, saved) {
  const provider = providerInEffect(providers, providerId || null);
  const models = usableModels(provider);
  const fallback = models.find((m) => m.default);
  const first = { value: "", label: !provider ? t("settings.assistant.no_provider") : fallback ? t("settings.assistant.default_model_name", { name: fallback.label || fallback.name }) : t("settings.assistant.default_model_none") };
  const rest = models.map((m) => ({ value: m.name, label: m.label || m.name }));
  const known = !saved || models.some((m) => m.name === saved);
  return [first, ...rest, ...(known ? [] : [{ value: saved, label: t("settings.assistant.not_enabled", { name: saved }) }])];
}

/** The choices of the GitHub token select: none first (public access), then the names of the credentials the server lists; a saved name that is not listed any more is shown marked. Names only, never a value. */
export function githubChoices(names, saved) {
  const first = { value: "", label: t("settings.assistant.github_none") };
  const known = !saved || names.includes(saved);
  return [first, ...names.map((name) => ({ value: name, label: name })), ...(known ? [] : [{ value: saved, label: t("settings.assistant.github_missing", { name: saved }) }])];
}

/** The tools as chips in two groups, Read then Write, each in the server's order; the description is the tooltip. */
export function toolChoices(tools) {
  const read = t("settings.assistant.group_read");
  const write = t("settings.assistant.group_write");
  const one = (tool) => ({ value: tool.name, label: tool.name, title: tool.description, description: tool.description, provider: tool.provider || "openartifact", area: tool.area || null, kind: tool.kind === "write" ? "write" : "read", group: tool.kind === "write" ? write : read });
  return [...tools.filter((tool) => tool.kind !== "write"), ...tools.filter((tool) => tool.kind === "write")].map(one);
}

/** The manifest with the bounds and defaults of the numbers from the server's `limits`, without the fields the page does not draw. */
export function withLimits(manifest, limits) {
  const sections = manifest.sections.map((section) => ({
    ...section,
    fields: section.fields
      .filter((field) => !HIDDEN_FIELDS.includes(field.key))
      .map((field) => {
        const limit = limits?.[field.key];
        return limit ? { ...field, min: limit.minimum, max: limit.maximum, default: limit.default } : field;
      }),
  }));
  return { ...manifest, sections };
}

/** The values the form edits: what the server holds (a copy), with an empty provider and model as "" for the selects. */
export function formValues(setting) {
  return {
    provider_id: setting.provider_id ?? "",
    model: setting.model ?? "",
    enabled_tools: [...(setting.enabled_tools ?? [])],
    allow_writes: Boolean(setting.allow_writes),
    github_credential: setting.github_credential ?? "",
    max_iterations: setting.max_iterations,
    token_budget: setting.token_budget ?? null,
    total_timeout_seconds: setting.total_timeout_seconds,
  };
}

/** The body of the save: "" is not set (null), a cleared number is sent as it is so the server names it. */
export function payloadOf(values) {
  return {
    provider_id: values.provider_id || null,
    model: values.model || null,
    enabled_tools: [...values.enabled_tools],
    allow_writes: Boolean(values.allow_writes),
    github_credential: values.github_credential || null,
    max_iterations: values.max_iterations,
    token_budget: values.token_budget ?? null,
    total_timeout_seconds: values.total_timeout_seconds,
  };
}

/** The keys of the form whose value is not the one that was sent: the person went on editing while the save was on its way. */
export function editedSince(sent, values) {
  const now = payloadOf(values);
  return Object.keys(formValues({})).filter((key) => JSON.stringify(now[key]) !== JSON.stringify(sent[key]));
}

/** Is there something to save: the body of the form differs from the body of what is stored. */
export function isDirty(values, setting) {
  return JSON.stringify(payloadOf(values)) !== JSON.stringify(payloadOf(formValues(setting)));
}

/** The model of a provider that was just chosen: the one that was chosen stays only when the new provider has it. */
export function modelAfterProvider(providers, providerId, model) {
  return usableModels(providerInEffect(providers, providerId || null)).some((m) => m.name === model) ? model : "";
}

/** The words a refusal of the server starts with, and the field each belongs to (`BOUNDS` and the checks of assistant/config.py). */
const REFUSAL_PREFIXES = [
  ["Requests per session", "max_iterations"],
  ["Token budget", "token_budget"],
  ["Time limit", "total_timeout_seconds"],
  ["Tools", "enabled_tools"],
  ["GitHub token", "github_credential"],
];

/** What the server's refusal (422) says, by field: the messages of a refusal on fields, else its one text at the field it starts with
 * (the provider or the model for "Provider: ..."); `general` is what belongs to no field. */
export function refusalFields(problem, values) {
  const fields = { ...(problem.fieldErrors ?? {}) };
  if (Object.keys(fields).length) return { fields, general: "" };
  const text = problem.detail ? String(problem.detail) : "";
  if (!text) return { fields, general: problem.message ?? "" };
  const named = REFUSAL_PREFIXES.find(([prefix]) => text.startsWith(prefix) && /^( \(seconds\))?:/.test(text.slice(prefix.length)));
  if (named) return { fields: { [named[1]]: text }, general: "" };
  if (text.startsWith("Provider:")) return { fields: { [values.model && /model/i.test(text) ? "model" : "provider_id"]: text }, general: "" };
  return { fields, general: text };
}

/** The reasons the saved choice cannot be used now (`current.problems`), one line each; none when it is usable. */
export const problemLines = (current) => (current?.problems ?? []).filter(Boolean);
