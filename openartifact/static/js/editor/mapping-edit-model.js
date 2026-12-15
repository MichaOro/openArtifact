/* Editing and moving a mapping, without a DOM (ADR-163). A mapping is a reference at one place of one setting; to change it is to put another reference there (the value), to put it at another
 * place (a move), or both. This model says which value and which place an occurrence of a reference stands for (so that the picker can open on them) and what a change writes, as a list of
 * patches `{nodeId, key, before, after}` in the order they are written. It only reads: nothing is written before the editor writes the patches, so a change that is not confirmed leaves nothing.
 *
 * - The value is replaced where it stands (mapping-text-model.js `replaceOccurrence`): one patch on the setting that holds it.
 * - A move puts the reference into the new place first (`insertIntoPlace`: appended, never overwriting, the maximum length kept) and takes it out of the old place afterwards
 *   (`removeOccurrence`), so that a failure between the two leaves the reference in both places and never in none. Inside one setting the two are one patch: the new place is worked out on
 *   the text that is left when the old reference is out.
 * - The old place must still hold the reference where the line was read (the span is checked); the new place is read as it is now. A change that moves a reference to where it is does nothing. */
import { describeValue, fieldTypeOf } from "./mapping-field-model.js";
import { parseReference } from "./mapping-lines-model.js";
import { suggestedName } from "./mapping-picker-model.js";
import { insertIntoPlace, removeOccurrence, replaceOccurrence, textAt } from "./mapping-text-model.js";
import { ReferenceNames } from "./reference-names.js";

/** The path of the value a reference names in the explorer's tree: `output`, `data.items`, `file:report.md`. */
export function pathOfReference(ref) {
  if (ref.kind === "input") return ref.name; // an input of the Trigger: the tree of its values lists it by its name
  if (ref.field === "file") return `file:${ref.file}`;
  return [ref.field, ...ref.path].join(".");
}

/** The entry of the tree of the values of a node (`valueRoot`) that is the value an occurrence names, or null when the tree does not list it (a free path below `data`). */
export function entryOfOccurrence(root, occurrence) {
  if (!root || !occurrence?.ref) return null;
  const path = pathOfReference(occurrence.ref);
  const walk = (entries) => {
    for (const entry of entries) {
      if (entry.reference && entry.path === path) return entry;
      const found = walk(entry.children);
      if (found) return found;
    }
    return null;
  };
  return walk(root.children);
}

/** The ids of the branches of the tree above `entry`, so that the tree can be opened to it. */
export function openIdsFor(root, entry) {
  const trail = [];
  const walk = (entries) => {
    for (const each of entries) {
      if (each === entry || each.id === entry.id) return true;
      trail.push(each.id);
      if (walk(each.children)) return true;
      trail.pop();
    }
    return false;
  };
  return root && entry && walk(root.children) ? trail : [];
}

/** The place of a node that holds an occurrence (one of `places` of mapping-targets-model.js), or null when the node offers none there. A row place holds the references of its row, a
 * place of a condition, a change or an Output field those of the text at its path, the place of the input files the lines of its text, any other the references of its whole setting. */
export function placeOfOccurrence(places, occurrence) {
  const same = (a, b) => a.length === b.length && a.every((step, at) => String(step) === String(b[at]));
  return (
    places.find((place) => {
      if (place.key !== occurrence.key) return false;
      if (place.kind === "path") return same(place.path, occurrence.path);
      if (place.kind === "row") return !occurrence.path.length && rowHolds(place, occurrence);
      if (place.kind === "files") return !occurrence.path.length;
      return place.kind === "text" && !occurrence.path.length;
    }) ?? null
  );
}

/** Whether the line of a row of `name = value` rows holds the span of the occurrence (the place knows the value of the whole setting). */
function rowHolds(place, occurrence) {
  const text = typeof place.value === "string" ? place.value : "";
  const [start] = occurrence.span;
  const lineStart = text.lastIndexOf("\n", start - 1) + 1;
  const end = text.indexOf("\n", start);
  const line = text.slice(lineStart, end < 0 ? text.length : end);
  const equals = line.indexOf("=");
  if (equals < 0) return false;
  let head = line.slice(0, equals);
  const colon = place.dialect === "field" ? head.indexOf(":") : -1;
  if (colon >= 0) head = head.slice(0, colon);
  head = head.trim();
  const prefix = place.dialect === "field" ? "var." : "input.";
  return (head.startsWith(prefix) ? head.slice(prefix.length) : head) === place.rowName;
}

const NO = (why, extra = {}) => ({ ready: false, why, ...extra });

/** The text of the part of a text that holds `at`: its whole line for the places that are rows or lines, else the whole text. */
function partAt(text, at, whole) {
  if (whole) return text;
  const start = text.lastIndexOf("\n", at - 1) + 1;
  const end = text.indexOf("\n", at);
  return text.slice(start, end < 0 ? text.length : end);
}

const isRows = (place) => place?.kind === "row" || place?.kind === "files";

/** What the new place held before: its text for a place that has one, nothing for a place that is made. */
function heldBy(place) {
  if (place.create || place.kind === "files" || place.state === "empty") return "";
  return place.kind === "row" ? `${place.rowName} = ${place.text}` : place.text;
}

/**
 * What a change of one occurrence writes.
 * @param {object} what
 * @param {{reader: string, key: string, path: (string|number)[], shown: string, span: [number, number], from: string, ref: object}} what.occurrence one entry of `occurrencesOf`
 * @param {{reference: string, path?: string, valueType?: string}|null} what.entry the value chosen (a row of the tree with a `reference`); null while the one that stands there is kept
 * @param {boolean} what.changed whether the value was changed: the reference written is the one of `entry` then, else the one that stood there, as it was spelt
 * @param {Map<string, object>} what.nodes the nodes of the graph as the editor holds them
 * @param {string} what.targetId the node the reference is to stand in
 * @param {string|null} what.placeId the id of the place chosen in it; null: the place the reference stands in now (only for the node that holds it)
 * @param {(node: object) => {places: object[]}} what.placesOf the places of a node
 * @param {string} what.sourceName how the node the value comes from is called (for the description of a new field)
 * @param {string|null} [what.name] the name the user gave to a new field or row (null: the suggested one)
 * @returns {{ready: true, kind: "replace"|"move", reference: string, patches: {nodeId: string, key: string, before: *, after: *}[], preview: {role: "in"|"into"|"out", nodeId: string, words: string, before: string, after: string}[], appended: boolean, name?: string}
 *   |{ready: false, why: string, limit?: number, length?: number}} `patches` in the order they are written; `why`: `same` (nothing would change), `stale` (the old place does not hold the
 *   reference where it was read), `no_place`, `not_file`, a `disabled` of the place, or a refusal of `insertIntoPlace`/`replaceOccurrence` (`too_long`, `not_text`, `full`, `name_*`)
 */
export function planEdit({ occurrence, entry, changed, nodes, targetId, placeId, placesOf, sourceName, name = null }) {
  const reader = nodes.get(occurrence.reader);
  const target = nodes.get(targetId);
  if (!reader || !target) return NO("stale");
  const names = new ReferenceNames(() => [...nodes.values()]);
  const reference = changed && entry?.reference ? names.storedValue(entry.reference) : occurrence.shown;
  const current = placeOfOccurrence(placesOf(reader).places, occurrence);
  const stays = target.id === reader.id && (placeId === null || placeId === current?.id);
  const place = stays ? current : (placesOf(target).places.find((each) => each.id === placeId) ?? null);
  if (!stays && !place) return NO("no_place");
  if (!stays && place.disabled) return NO(place.disabled);
  if ((stays ? current : place)?.accepts === "file" && parseReference(reference.slice(2, -1))?.field !== "file") return NO("not_file");
  const before = reader.config?.[occurrence.key];
  if (stays) return replace({ occurrence, reader, reference, current, before, names });
  return move({ occurrence, reader, target, place, reference, before, names, entry, sourceName, name, placesOf, current });
}

function replace({ occurrence, reader, reference, current, before, names }) {
  if (reference === occurrence.shown) return NO("same");
  const done = replaceOccurrence(before, occurrence, reference, { maxLength: current?.maxLength ?? null });
  if (!done.ok) return NO(done.reason, done.reason === "too_long" ? { limit: done.limit, length: done.length } : {});
  const was = textAt(before, occurrence.path);
  const now = textAt(done.value, occurrence.path);
  const whole = !isRows(current);
  const preview = [{ role: "in", nodeId: reader.id, words: current?.words ?? occurrence.key, before: names.display(partAt(was, occurrence.span[0], whole)), after: names.display(partAt(now, occurrence.span[0], whole)) }];
  return { ready: true, kind: "replace", reference, patches: [{ nodeId: reader.id, key: occurrence.key, before, after: done.value }], preview, appended: false };
}

function move({ occurrence, reader, target, place, reference, before, names, entry, sourceName, name, placesOf, current }) {
  const removed = removeOccurrence(before, occurrence);
  if (removed === null) return NO("stale");
  const inside = target.id === reader.id && place.key === occurrence.key; // one setting: the new place is worked out on what is left of it
  const holder = inside ? { ...reader, config: { ...reader.config, [occurrence.key]: removed } } : target;
  const where = inside ? (placesOf(holder).places.find((each) => each.id === place.id) ?? null) : place;
  if (!where) return NO("no_place");
  const made = where.create ? (name ?? suggestedName({ entry: entry ?? { path: pathOfReference(occurrence.ref) }, place: where, sourceName })) : null;
  const text = !where.kind || where.kind === "text" ? where.text : where.value;
  const into = insertIntoPlace(text, where, reference, { name: made, description: describeValue(sourceName, entry?.path ?? pathOfReference(occurrence.ref)), fieldType: fieldTypeOf(entry?.valueType) });
  if (!into.ok) return NO(into.reason, into.limit === undefined ? {} : { limit: into.limit, length: into.length });
  const wasText = textAt(before, occurrence.path);
  const left = textAt(removed, occurrence.path);
  const whole = !isRows(current);
  const out = { role: "out", nodeId: reader.id, words: current?.words ?? occurrence.key, before: names.display(partAt(wasText, occurrence.span[0], whole)), after: names.display(partAt(left, occurrence.span[0], whole)) };
  const arrived = { role: "into", nodeId: target.id, words: place.words, before: names.display(heldBy(where)), after: names.display(into.part) };
  const result = { appended: into.appended, ...(where.create ? { name: made } : {}) };
  if (inside) return { ready: true, kind: "move", reference, patches: [{ nodeId: reader.id, key: occurrence.key, before, after: into.value }], preview: [arrived, out], ...result };
  const patches = [
    { nodeId: target.id, key: place.key, before: place.value, after: into.value },
    { nodeId: reader.id, key: occurrence.key, before, after: removed },
  ];
  return { ready: true, kind: "move", reference, patches, preview: [arrived, out], ...result };
}
