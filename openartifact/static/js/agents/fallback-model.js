/* What a step says of its fallback model (ADR-173): which model answered, which were skipped and why. Pure logic over the data of a step
 * (`data.provider`, `data.model`, `data.fallback`) or its detail (`detail.provider` may be an object with a `name`); the views only draw the
 * line. Tests: tests/js/fallback-model.test.mjs. */
import { t } from "../i18n.js";

/** The longest reason the line holds; the whole text is in the data of the step. */
const REASON_CHARS = 200;

const nameOf = (provider) => (provider && typeof provider === "object" ? provider.name : provider);

/** "Provider/model" of a model; the model alone when the provider is not known, "" when neither is. */
export function modelName(provider, model) {
  const from = nameOf(provider);
  return from && model ? `${from}/${model}` : model || from || "";
}

/** The model of a round or an attempt as the step records it for an agent with a fallback (`turn.provider`, `turn.model`; an attempt has
 * `model` as "provider/model" already), or `null` for a step of an agent without one. */
export function roundModel(turn) {
  if (!turn) return null;
  if (turn.provider && turn.model) return modelName(turn.provider, turn.model);
  return turn.model ? String(turn.model) : null;
}

/**
 * What the step says of a fallback that answered: `{answered, skipped: [{model, reason}]}`, or `null` when the step has none (no `fallback`, or
 * a fallback that failed too: then the model on record is the last one that was skipped and nobody answered; the reason of the failed step
 * names both models).
 */
export function fallbackNotice(data) {
  const skipped = Array.isArray(data?.fallback) ? data.fallback : [];
  if (!skipped.length) return null;
  const answered = modelName(data.provider, data.model);
  const models = skipped.map((one) => ({ model: modelName(one.provider, one.model), reason: String(one.reason ?? one.error_kind ?? "").trim() }));
  if (!answered || models.some((one) => one.model === answered)) return null;
  return { answered, skipped: models };
}

const clip = (text) => (text.length <= REASON_CHARS ? text : `${text.slice(0, REASON_CHARS - 1).trimEnd()}…`);

/** The one line: "Fallback used: Backup/backup answered because Local/main failed (Timeout after 60 s)"; `""` for a step without a fallback that answered. */
export function fallbackLine(data) {
  const notice = fallbackNotice(data);
  if (!notice) return "";
  const why = notice.skipped.map((one) => t("agents.model.fallback_skipped", { model: one.model, reason: clip(one.reason) })).join("; ");
  return t("agents.model.fallback_used", { answered: notice.answered, skipped: why });
}
