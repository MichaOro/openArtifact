/* The card fields a pipeline needs, without the DOM (ADR-116, addendum 3). The server derives the list (engine/needed_fields.py, GET
 * /api/tasks/{id}/needed-fields); these functions say what the dialog does with it: which of them stop a start, and why. */
import { t } from "../i18n.js";

/** What stops a start: a field the artifact does not have, or a required one without a value (an empty optional one is fine). */
export const stopping = (needs) => (needs ?? []).filter((need) => !need.defined || (need.required && need.empty));

/** The reason the Start button gives while something stops it, in the user's language; "" when nothing does. */
export function reasonText(needs) {
  const stops = stopping(needs);
  const without = stops.filter((need) => need.defined).map((need) => need.name);
  const missing = stops.filter((need) => !need.defined).map((need) => need.name);
  return [without.length ? t("tasks.needs.no_value", { names: without.join(", ") }) : "", missing.length ? t("tasks.needs.no_field", { names: missing.join(", ") }) : ""].filter(Boolean).join(". ");
}

/** The fields of the artifact the rail block shows: the needed ones that exist, in the order the pipeline names them, each with its need. */
export function shown(fields, needs) {
  const byName = new Map((fields ?? []).map((field) => [field.name, field]));
  return (needs ?? []).map((need) => ({ need, field: byName.get(need.name) ?? null }));
}
