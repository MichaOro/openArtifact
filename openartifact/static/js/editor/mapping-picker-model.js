/* What the picker of the Mapping tab shows and decides, without a DOM (ADR-160): the values of the node a mapping comes from, as the explorer's tree, and what choosing one of them for one place of
 * another node would write. The values are the explorer's own (mapping-model.js: one list, `candidatesFor`, the same references the suggestions and the explorer put into a field); the places
 * are mapping-targets-model.js; the new text of a place is mapping-text-model.js `insertReference`. Nothing here writes, so a choice that is not confirmed leaves nothing behind. */
import { buildTree, filterTree, rootOfNode, visibleRows } from "./mapping-model.js";
import { insertReference } from "./mapping-text-model.js";
import { ReferenceNames } from "./reference-names.js";

/** The root of the explorer's tree for the node a mapping comes from, or null when the node leaves nothing to map. The availability words of the explorer (ADR-151) are flow hints and are not
 * part of it: the Mapping tab says nothing about the order of the flow. */
export function valueRoot(candidates, sourceId) {
  return rootOfNode(buildTree(candidates), sourceId);
}

/** The entries directly below the node's own row that a search leaves (all of them without a search): the values and the branches the tree starts with. */
export function valueEntries(root, query) {
  if (!root) return [];
  const searching = Boolean(String(query ?? "").trim());
  const shown = searching ? filterTree([root], query)[0] : root;
  return shown ? shown.children : [];
}

/**
 * The rows of the values of a node that the tree shows now: one for each value or step below the node's own row, with its depth and whether it can open. A search keeps what matches and opens
 * the way to it, as in the explorer.
 * @param {ReturnType<typeof valueRoot>} root
 * @param {string} query
 * @param {Set<string>} openIds the ids of what the user opened
 */
export function valueRows(root, query, openIds) {
  return visibleRows(valueEntries(root, query), openIds, Boolean(String(query ?? "").trim()));
}

/** How many values (rows that can be chosen) a node leaves, as far as a search keeps them. */
export function valueCount(root, query) {
  const count = (entry) => (entry.reference ? 1 : 0) + entry.children.reduce((sum, child) => sum + count(child), 0);
  return valueEntries(root, query).reduce((sum, entry) => sum + count(entry), 0);
}

/**
 * What choosing `entry` for `place` writes.
 * @param {{entry: object|null, place: object|null, nodes: Map<string, object>|object[]}} choice `entry` a row of the tree that has a `reference`, `place` a place of mapping-targets-model.js
 * @returns {{ready: true, reference: string, value: string, shown: string, appended: boolean}|{ready: false, why: "no_value"|"no_place"|"inherited"|"not_text"|"too_long", limit?: number, length?: number}}
 *   `reference` and `value` are as they are stored (ids), `shown` the new text of the place as the editor shows it (the names of the nodes)
 */
export function choiceOf({ entry, place, nodes }) {
  if (!entry?.reference) return { ready: false, why: "no_value" };
  if (!place) return { ready: false, why: "no_place" };
  if (place.disabled) return { ready: false, why: place.disabled };
  const list = nodes instanceof Map ? [...nodes.values()] : (nodes ?? []);
  const names = new ReferenceNames(() => list);
  const reference = names.storedValue(entry.reference);
  const done = insertReference(place.text, place, reference);
  if (!done.ok) return { ready: false, why: done.reason, limit: done.limit, length: done.length };
  return { ready: true, reference, value: done.value, shown: names.display(done.value), appended: done.appended };
}

const GAP = 8; // pixels between the card and the picker, and the least it keeps from the edge of the window

/**
 * Where the picker stands next to a card: below it when the whole picker fits there, else above, else right of it, else left of it; when it fits nowhere beside the card, as low in the window
 * as it goes (it then covers part of the card, which the canvas behind it still shows). The place is always inside the window.
 * @param {{left: number, top: number, right: number, bottom: number}} card the card, in window pixels
 * @param {{width: number, height: number}} size the picker
 * @param {{width: number, height: number}} view the window
 * @returns {{left: number, top: number, side: "below"|"above"|"right"|"left"|"over"}}
 */
export function placeNear(card, size, view) {
  const clampX = (x) => Math.max(GAP, Math.min(x, view.width - size.width - GAP));
  const clampY = (y) => Math.max(GAP, Math.min(y, view.height - size.height - GAP));
  if (card.bottom + GAP + size.height <= view.height - GAP) return { left: clampX(card.left), top: card.bottom + GAP, side: "below" };
  if (card.top - GAP - size.height >= GAP) return { left: clampX(card.left), top: card.top - GAP - size.height, side: "above" };
  if (card.right + GAP + size.width <= view.width - GAP) return { left: card.right + GAP, top: clampY(card.top), side: "right" };
  if (card.left - GAP - size.width >= GAP) return { left: card.left - GAP - size.width, top: clampY(card.top), side: "left" };
  return { left: clampX(card.left), top: clampY(view.height), side: "over" };
}
