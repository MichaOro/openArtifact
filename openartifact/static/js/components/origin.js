/* The one place that says how an ORIGIN (who an action came from) is shown (ADR-099). The stored value `user` is the person at the
 * screen, so it reads "User" (de "Benutzer"); API and MCP name the programs, System the application itself. How a request came in
 * (browser, rerun) is not an origin: it is the person, a program or the system that did it. The label of a person (the author of a
 * comment, "You") is another thing and stays in comment-format.js.
 * Pure: tests/js/origin.test.mjs. */
import { t } from "../i18n.js";

const LABELS = { user: t("common.user"), api: t("common.api"), mcp: t("common.mcp"), system: t("common.system"), run: t("tasks.comment_format.run") };

/** An origin as a label; an unknown one is shown as it is. */
export const originLabel = (origin) => LABELS[origin] ?? String(origin ?? "");

/** "Published by User", or for a rollback "Rollback to version 2, published by API": the line of a version in every versions list. */
export function publishedBy(version) {
  const by = originLabel(version.published_via);
  return version.source_number != null
    ? t("versions.rollback_published_by", { source_number: version.source_number, origin: by })
    : t("versions.published_by", { origin: by });
}

/** What names an entry of a card's history: a channel's own generic name (what the server writes when no person or token is named)
 * reads as that channel's label, a person ("You") or a token's own name stays as it is. */
export function channelName(name) {
  return Object.hasOwn(LABELS, name) ? LABELS[name] : name;
}
