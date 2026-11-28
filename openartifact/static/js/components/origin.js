/* The one place that says how an ORIGIN (the channel an action came in by) is shown (ADR-099). The stored value `user` is the
 * browser's own API, so it reads "Browser" (de "Oberfläche"): it names a channel, not a person. API, MCP and System keep
 * their names. The label of a person (the author of a comment, "You") is another thing and stays in comment-format.js.
 * Pure: tests/js/origin.test.mjs. */
import { t } from "../i18n.js";

const LABELS = { user: t("common.origin_browser"), api: t("common.api"), mcp: t("common.mcp"), system: t("common.system"), run: t("tasks.comment_format.run") };

/** An origin as a label; an unknown one is shown as it is. */
export const originLabel = (origin) => LABELS[origin] ?? String(origin ?? "");

/** "Published by Browser", or for a rollback "Rollback to version 2, published by API": the line of a version in every versions list. */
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
