/* The handbook section of Settings > Personal > Assistant without the DOM (card #283): what the state says, what the last update says,
 * and the fixed source as a read-only line. The texts come from the dictionary; `when` formats a UTC
 * timestamp of the server ("2026-12-01 08:00:00") as the visitor's local time. */
import { t } from "../i18n.js";

/** The server's UTC timestamp as a `Date` (it has no zone: the server writes UTC). */
export function parseUtc(text) {
  return new Date(`${String(text).replace(" ", "T")}Z`);
}

const local = (text) => parseUtc(text).toLocaleString();

/** The rows of the facts list: always the state, and with a loaded handbook its version, source, date and number of pages. */
export function factRows(state, when = local) {
  if (!state.loaded) return [[t("settings.handbook.state"), t("settings.handbook.not_loaded")]];
  return [
    [t("settings.handbook.state"), t("settings.handbook.loaded")],
    [t("settings.handbook.version"), state.source_version ?? t("settings.handbook.unknown")],
    [t("settings.handbook.source"), state.source_ref],
    [t("settings.handbook.fetched"), state.fetched_at ? when(state.fetched_at) : t("settings.handbook.unknown")],
    [t("settings.handbook.pages"), String(state.pages)],
  ];
}

/** The line about the last update: `{kind: "ok" | "error", text}`, or `null` when there was none. */
export function resultLine(last, when = local) {
  if (!last) return null;
  const at = last.fetched_at ? when(last.fetched_at) : "";
  if (last.status === "failed") return { kind: "error", text: t("settings.handbook.failed", { error: last.error ?? "", when: at }) };
  return { kind: "ok", text: last.status === "updated" ? t("settings.handbook.updated", { when: at }) : t("settings.handbook.up_to_date", { when: at }) };
}

/** The fixed source as one read-only line ("Source: MichaOro/openArtifact, main"); the server's `source` is `owner/name@branch`. */
export function sourceLine(state) {
  return t("settings.handbook.source_fixed", { source: String(state.source ?? "").replace("@", ", ") });
}
