/* The pure parts of the "Changes" tab of pipelines, actions, guards and agents (ADR-126): what an entry of the change log says,
 * who is named, the marker of each entry and how a fresh first page is joined to the entries already shown. No document access:
 * tests/js/definition-changes-model.test.mjs. The generic helper of the card's history (activity-model.js `actorName`) is imported, not
 * copied; the card's own sentences stay in that file and the card's history is unchanged.
 *
 * An entry is {id, object_type, object_id, kind, actor_kind, actor_name, data, created_at}. Its `kind` is a free word the writer chose;
 * `data` holds NAMES (nodes, fields), never values. A kind that is not known here reads as "<kind>: <names>". */
import { t } from "../i18n.js";
import { actorName as channelActor } from "../tasks/activity-model.js";

/** The author kind of the assistant (card #175): marked in every entry. */
export const ASSISTANT = "assistant";

/** The most names a sentence lists before "…". */
export const NAMES_MAX = 5;

/** The kinds with a sentence of their own: `changes.sentence.<kind>` (and `<kind>_names` when names are there), the keys of `data` that hold the names, the marker. */
const KNOWN = {
  created: { keys: [], icon: "plus", tone: "ok" },
  renamed: { keys: ["to"], icon: "pencil", tone: "muted" },
  draft: { keys: ["fields", "field"], icon: "pencil", tone: "muted" },
  node_added: { keys: ["nodes", "node"], icon: "plus", tone: "accent" },
  node_changed: { keys: ["nodes", "node"], icon: "pencil", tone: "muted" },
  node_removed: { keys: ["nodes", "node"], icon: "trash", tone: "bad" },
  edge_added: { keys: ["edges", "edge"], icon: "line-curved", tone: "accent" },
  edge_removed: { keys: ["edges", "edge"], icon: "line-curved", tone: "bad" },
  published: { keys: ["number"], icon: "check", tone: "ok" },
};

const isText = (value) => typeof value === "string" && value !== "" && value !== "***";

/** The names in a value: a text, or the texts of a list; a number only where the caller named the key (a version number). */
function namesIn(value, numbers) {
  const isName = (item) => isText(item) || (numbers && typeof item === "number");
  if (Array.isArray(value)) return value.filter(isName).map(String);
  return isName(value) ? [String(value)] : [];
}

/** The names of an entry under these keys of `data`; with no keys, every text and list of texts in `data` (counts are not names), in its order. */
export function namesOf(data = {}, keys = null) {
  const found = (keys ?? Object.keys(data)).flatMap((key) => namesIn(data[key], keys !== null));
  return [...new Set(found)];
}

/** Names as one text: the first `NAMES_MAX`, then "…". */
export function listNames(names) {
  const shown = names.slice(0, NAMES_MAX).join(", ");
  return names.length > NAMES_MAX ? `${shown}, …` : shown;
}

/** A free word as a readable one: "node_added" -> "node added". */
export const readableKind = (kind) => String(kind ?? "").replace(/[_-]+/g, " ").trim();

/**
 * What an entry says, as one sentence without the name of who did it ("added node Review").
 * @param {{kind: string, data?: object}} entry
 */
export function sentenceOf(entry) {
  const data = entry.data ?? {};
  const known = KNOWN[entry.kind];
  if (!known) {
    const names = listNames(namesOf(data));
    return names ? t("changes.unknown_kind", { kind: readableKind(entry.kind), names }) : readableKind(entry.kind);
  }
  const names = listNames(namesOf(data, known.keys));
  if (entry.kind === "renamed" && data.from && names) return t("changes.sentence.renamed_from", { from: data.from, names });
  return names ? t(`changes.sentence.${entry.kind}_names`, { names }) : t(`changes.sentence.${entry.kind}`);
}

/** Who an entry names: the assistant by its own word, every other actor as the card's history names it. */
export function actorName(entry) {
  return entry.actor_kind === ASSISTANT ? t("changes.assistant") : channelActor(entry);
}

/** Whether the assistant made the change (its row is marked). */
export const isAssistant = (entry) => entry.actor_kind === ASSISTANT;

/** The round marker of an entry: the assistant's own icon (the agent's sparkles) whatever it did; the others by their kind. */
export function markerOf(entry) {
  if (isAssistant(entry)) return { icon: "agent", tone: "accent" };
  const known = KNOWN[entry.kind];
  return known ? { icon: known.icon, tone: known.tone } : { icon: "settings", tone: "muted" };
}

/** The route of an object's change log (the plural of the object type is the path). */
export function routeOf(objectType, id, { before = null, limit = 50 } = {}) {
  const query = new URLSearchParams({ limit: String(limit), ...(before ? { before } : {}) });
  return `/api/${objectType}s/${encodeURIComponent(id)}/changes?${query}`;
}

/** Whether the data of an event `definition.changed` is about this object. */
export const concerns = (data, objectType, id) => data?.object_type === objectType && String(data?.object_id) === String(id);

/** The entries after a fresh first page: the fresh ones, then the shown ones the page does not repeat (older pages stay), newest first. */
export function withFresh(shown, fresh) {
  const ids = new Set(fresh.map((entry) => entry.id));
  const rest = shown.filter((entry) => !ids.has(entry.id));
  return [...fresh, ...rest].sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
}
