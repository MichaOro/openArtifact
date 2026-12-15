/* What the picker of the Mapping tab shows and decides, without a DOM (ADR-160, ADR-161): the values of the node a mapping comes from, as the explorer's tree, and what choosing one of them for one
 * place of another node would write. The values are the explorer's own (mapping-model.js: one list, `candidatesFor`, the same references the suggestions and the explorer put into a field); the
 * places are mapping-targets-model.js; the new value of a setting is mapping-text-model.js `insertIntoPlace`. A place that creates a field or a row is given a name, the one that is suggested or
 * the one the user typed. Nothing here writes, so a choice that is not confirmed leaves nothing behind. */
import { buildTree, filterTree, rootOfNode, rootOfTrigger, visibleRows } from "./mapping-model.js";
import { describeValue, fieldTypeOf, mappingNameOf, suggestName } from "./mapping-field-model.js";
import { parseReference } from "./mapping-lines-model.js";
import { insertIntoPlace, rowsOf } from "./mapping-text-model.js";
import { ReferenceNames } from "./reference-names.js";

/** The root of the explorer's tree for the node a mapping comes from (for the Trigger, `isTrigger`: its declared inputs), or null when the node leaves nothing to map. The availability words of the explorer (ADR-151) are flow hints and are not
 * part of it: the Mapping tab says nothing about the order of the flow. */
export function valueRoot(candidates, sourceId, isTrigger = false) {
  const roots = buildTree(candidates);
  return isTrigger ? rootOfTrigger(roots, sourceId) : rootOfNode(roots, sourceId); // the Trigger's values are the declared inputs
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

/** The names that are taken in the setting of a place that creates a field or a row. */
function takenNames(place) {
  if (place.kind === "new_field") return Array.isArray(place.value) ? place.value.map((field) => field?.name) : [];
  return rowsOf(place.value, place.dialect).map((row) => row.name);
}

/** The name a new field or row of `place` gets by default for the value `entry` of the node called `sourceName`: `agent_output` for `Agent` and `output`, and `_2`, `_3` ... when it is taken.
 * Empty for a place that creates nothing. */
export function suggestedName({ entry, place, sourceName = "" }) {
  if (!place?.create) return "";
  return suggestName({ nodeName: sourceName, mappingName: mappingNameOf(entry?.path), taken: new Set(takenNames(place)), max: place.create.max });
}

/** Whether `entry` can go into `place` as far as the kind of value tells: a place that takes a file only (the input files of a Code node) takes the files of a node, a value that starts with
 * `file:`, and no text. Nothing is unfit while no value is chosen. */
export function takesEntry(place, entry) {
  return place?.accepts !== "file" || !entry || String(entry.path ?? "").startsWith("file:");
}

/**
 * What choosing `entry` for `place` writes.
 * @param {{entry: object|null, place: object|null, nodes: Map<string, object>|object[], sourceName?: string, name?: string|null}} choice `entry` a row of the tree that has a `reference`, `place` a place of
 *   mapping-targets-model.js, `sourceName` how the node the value comes from is called, `name` the name the user gave to a new field or row (null: the suggested one)
 * @returns {{ready: true, reference: string, value: *, shown: string, appended: boolean, name?: string}|{ready: false, why: string, limit?: number, length?: number}}
 *   `reference` is as it is stored (the id of the node), `value` the new stored value of the whole setting, `shown` the new text of the place as the editor shows it (the names of the nodes), `name` the
 *   name a created field or row gets; `why` one of `no_value`, `no_place`, `not_file`, `guard_scope`, a `disabled` of the place, `too_long`, `not_text`, `full` and `name_empty`, `name_invalid`, `name_exists`
 */
export function choiceOf({ entry, place, nodes, sourceName = "", name = null }) {
  if (!entry?.reference) return { ready: false, why: "no_value" };
  if (!place) return { ready: false, why: "no_place" };
  if (place.disabled) return { ready: false, why: place.disabled };
  const list = nodes instanceof Map ? [...nodes.values()] : (nodes ?? []);
  const names = new ReferenceNames(() => list);
  const reference = names.storedValue(entry.reference);
  // a guard's place that is not a node cannot read the inputs or the loop of an action (ADR-177 §5.6); the picker's values are a node's, so this guards what it never offers
  if (place.referenceScope === "guard" && /^\$\{(?:input|loop)\./.test(reference)) return { ready: false, why: "guard_scope" };
  if (place.accepts === "file" && parseReference(reference.slice(2, -1))?.field !== "file") return { ready: false, why: "not_file" };
  const created = place.create ? (name ?? suggestedName({ entry, place, sourceName })) : null;
  const current = !place.kind || place.kind === "text" ? place.text : place.value;
  const done = insertIntoPlace(current, place, reference, { name: created, description: describeValue(sourceName, entry.path ?? ""), fieldType: fieldTypeOf(entry.valueType) });
  if (!done.ok) return { ready: false, why: done.reason, ...(done.limit === undefined ? {} : { limit: done.limit, length: done.length }) };
  return { ready: true, reference, value: done.value, shown: names.display(done.part), appended: done.appended, ...(place.create ? { name: created } : {}) };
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
