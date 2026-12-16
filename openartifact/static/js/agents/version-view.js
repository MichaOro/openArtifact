/* What a published version was, read-only (ADR-049): its prompts, inputs and model & limits as the areas of the
 * editor show them, without controls. The view is filled into the version dialog's tabs; an area the version did
 * not use has no tab. */
import { LIMIT_DEFAULTS, fieldLabel, optionsOf, partOf, partText, sourceOf } from "./model.js";
import { isExternal } from "./runtime-model.js";
import { el } from "./view.js";
import { t } from "../i18n.js";

const LIMITS = [
  ["provider_id", t("common.provider"), t("agents.editor_page.default_provider")],
  ["model", t("agents.editor_page.model"), t("agents.editor_page.provider_s_default_model")],
  ["fallback_provider_id", t("agents.editor_page.fallback_provider"), t("agents.editor_page.fallback_provider_main")],
  ["fallback_model", t("agents.editor_page.fallback_model"), t("agents.editor_page.no_fallback")],
  ["temperature", t("agents.editor_page.temperature"), t("agents.editor_page.model_s_own")],
  ["max_tokens", t("agents.editor_page.max_tokens"), t("agents.editor_page.model_s_own")],
  ["total_timeout_seconds", t("agents.editor_page.node_time_limit"), t("agents.editor_page.no_time_limit")],
  ["max_iterations", t("agents.editor_page.max_iterations"), "100"],
  ["token_budget", t("agents.editor_page.token_budget"), t("agents.editor_page.no_budget")],
  ["tool_result_chars", t("agents.editor_page.tool_result_limit"), "100000"],
  ["repeat_hint_after", t("agents.editor_page.repeat_hint_after"), "3"],
  ["on_limit", t("agents.editor_page.on_limit"), t("agents.editor_page.on_limit_default")],
  ["retries", t("agents.editor_page.retries"), "3"],
  ["request_timeout_seconds", t("agents.editor_page.request_timeout"), "60 s"],
];

function block(title, text) {
  const wrap = el("div", "ag-block");
  wrap.append(el("span", "ag-block__title", title), el("pre", "ag-pre", text || "(empty)"));
  return wrap;
}

/** The prompts: the user prompt, and the system prompt when the version sent one. */
export function promptsView(config) {
  const host = el("div", "ag-version-view__panel");
  host.append(block(t("agent_editor.user_prompt"), config.user_prompt));
  if (config.system_prompt_enabled) host.append(block(t("agent_editor.system_prompt"), config.system_prompt));
  else host.append(el("p", "field__help", t("agents.version_view.no_system_prompt")));
  const format = answerFormatView(config);
  if (format) host.append(format);
  return host;
}

/** The answer format of a version as a small table (name, type, required, description), or null when it had none (ADR-085). */
export function answerFormatView(config) {
  if (!config.answer_format?.length) return null;
  const host = el("div", "ag-version-view__answer");
  host.append(el("h4", "ag-version-view__title", t("agent_editor.answer_format")));
  const table = el("table", "ag-table");
  const head = el("tr");
  for (const title of [t("common.name"), t("common.type"), t("common.required"), t("common.description")]) head.append(el("th", "", title));
  table.append(head);
  for (const field of config.answer_format) {
    const row = el("tr");
    const kind = field.type === "choice" ? `${field.type}: ${(field.choices ?? []).join(", ")}` : field.type;
    for (const value of [field.name, kind, field.required ? t("common.required") : t("agents.editor_page.optional"), field.description || "—"]) row.append(el("td", "", String(value)));
    table.append(row);
  }
  host.append(table);
  return host;
}

/** The inputs as a table, or null when the version had none in effect. */
export function inputsView(config) {
  if (!optionsOf(config).inputs || !config.inputs?.length) return null;
  const table = el("table", "ag-table");
  const head = el("tr");
  for (const title of [t("common.name"), t("common.type"), t("common.required"), t("common.default"), t("common.description")]) head.append(el("th", "", title));
  table.append(head);
  for (const input of config.inputs) {
    const row = el("tr");
    const fromArtifact = sourceOf(input) === "artifact";
    const kind = fromArtifact ? `${t("agents.editor_page.source_artifact")}: ${partText(partOf(input))}` : input.type;
    for (const value of [input.name, kind, fromArtifact ? "—" : input.required ? t("common.required") : t("agents.editor_page.optional"), fromArtifact || input.required ? "—" : (input.default ?? "—"), input.description || "—"]) row.append(el("td", "", String(value)));
    table.append(row);
  }
  return table;
}

/** Model & limits: every setting with its value, or the default that applied; null when the area was off. */
export function limitsView(config, providers = []) {
  if (!optionsOf(config).limits) return null;
  const list = el("dl", "ag-facts");
  if (isExternal(config.runtime)) {
    // an external runtime: its own settings, the secrets as names (never a key)
    for (const key of ["runtime", "ext_provider", "model", "ext_secret", "ext_gateway", "repo", "base", "branch", "branch_missing", "target", "bring_in", "push", "git_secret", "max_turns", "bare", "timeout_seconds"]) {
      const value = config[key];
      const row = el("div");
      row.append(el("dt", "", fieldLabel(key)), el("dd", value === null || value === undefined ? "ag-row__meta" : "", value === null || value === undefined ? t("agents.runtime.default") : String(value)));
      list.append(row);
    }
    return list;
  }
  for (const [key, label, fallback] of LIMITS) {
    const value = config[key] ?? LIMIT_DEFAULTS[key];
    const shown = value === null || value === undefined ? `default (${fallback})` : (key === "provider_id" || key === "fallback_provider_id") ? (providers.find((p) => p.id === value)?.name ?? "(deleted provider)") : key === "on_limit" ? t(`agents.editor_page.on_limit_${value}`) : String(value);
    const row = el("div");
    row.append(el("dt", "", label), el("dd", value === null || value === undefined ? "ag-row__meta" : "", shown));
    list.append(row);
  }
  return list;
}
