/* The lines of the Mapping tab, without a DOM: which node addresses which, read from the references in the settings of the nodes. Nothing is stored and nothing is
 * resolved here; a line is a way of showing a reference that is in a field already, so there is no second state and no second resolver.
 *
 * A reference such as `${node:ID.data.x}` is the ADDRESS: it names the node the data comes from. The node whose setting holds the text is the one that USES it.
 * The line goes the way the data goes: from the addressed node to the node that uses it. A reference to a node counts, and `${input.NAME}`: its source is the Trigger of the graph,
 * which declares the inputs (ADR-083), so the line goes from the Trigger (`triggerOf`); `card`, `now`, `loop` and `var` have no node as source. A node counts only when it is in the graph and is not
 * the node itself. A reference that names no node of the graph or is malformed makes no
 * line: the check of the graph reports it.
 *
 * The values a guard attached to a node (a node of an action, a stage or an action card of a pipeline) gives the inputs of its action are read the same way, as texts the watched node
 * holds (`heldTextsOf`, ADR-177): one line system, the guard's place marked on its occurrences. A guard on the whole graph has no card to draw to; its place is edited in its dialog only.
 *
 * The grammar is the server's. `parseReference` and `referencesOf` are the mirror of `parse` and `references_in` in engine/context.py, and `textsOf` of its
 * `texts_of` (every text of a setting, however deep): the one thing the engine and the check read the references of a node from. A change of the grammar has
 * to change tests/js/fixtures/reference-grammar.json, which tests/test_reference_grammar_mirror.py runs against the server and
 * tests/js/mapping-lines-model.test.mjs against this file, so the two cannot drift. */
import { nodeKey } from "./reference-completion.js";
import { namePattern } from "../validation/names.js";

const FIELDS = "output|exit_code|outcome|reason|data|success|attempts|duration_ms|error_kind";
const PATH = "(?<path>(?:\\.[A-Za-z0-9_-]{1,64}){0,8})";
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const KEYED = new RegExp(`^node\\.(?<key>[A-Za-z0-9_-]{1,255})\\.(?<field>${FIELDS})${PATH}$`);
const NAMED = new RegExp(`^\\((?<name>[^()}\\r\\n]{1,255})\\)\\.(?<field>${FIELDS})${PATH}$`);
const BY_ID = new RegExp(`^node:(?<id>${UUID})\\.(?<field>${FIELDS})${PATH}$`);
const BY_FILE = new RegExp(`^node:(?<id>${UUID})\\.file:(?<file>[^}\\r\\n]{1,200})$`);
const VARIABLE = new RegExp(`^var\\.(?<name>[a-z][a-z0-9_]{0,63})${PATH}$`);
const CARD = /^card\.(?<name>[a-z][a-z0-9_]{0,31})$/;
const inputReference = () => new RegExp(`^input\\.(?<name>${namePattern("data_name")})$`);
const LOOP = new RegExp(`^loop\\.(?<name>item|index|count|round|max_rounds)${PATH}$`);
const CANDIDATE = /\$\{((?:(?:node|var|card|input|loop|now)\.|now(?=[}:])|node:|\()[^}\r\n]{0,400})\}/g;

const stepsOf = (path) => (path ? path.split(".").slice(1) : []);
/** The kind of a reference is the word it starts with (`node`, `var`, `card`, `input`, `loop`, `now`); a node by its name in brackets is a node. The kind is read from the text,
 * not named here: the names of the kinds of connection stand in edge-kinds.js alone (tests/test_edge_kinds.py). */
const kindOf = (body) => /^(?:node|var|card|input|loop|now)/.exec(body)?.[0] ?? "node";
const reference = (body, name, field = "", path = [], nodeId = "", file = "") => ({ kind: kindOf(body), name, field, path, nodeId, file });

/** `check_path` of runtime/file_paths.py: a relative path of plain names. */
function validFilePath(path) {
  const chars = Array.from(path);
  if (!path || chars.length > 200) return false;
  if (path.startsWith("/") || path.startsWith("\\") || (chars.length > 1 && chars[1] === ":")) return false;
  if (path.includes("\\")) return false;
  const segments = path.split("/");
  if (segments.length > 8) return false;
  return segments.every(
    (part) =>
      ![ "", ".", ".." ].includes(part) &&
      Array.from(part).length <= 100 &&
      part === part.replace(/^ +/, "").replace(/[ .]+$/, "") &&
      part === part.normalize("NFC") &&
      /^[\p{L}\p{N}._\- ]+$/u.test(part),
  );
}

/** The reference a text inside `${...}` spells, or null when it is malformed (`parse` of engine/context.py). */
export function parseReference(body) {
  let found;
  if ((found = VARIABLE.exec(body))) return reference(body, found.groups.name, "", stepsOf(found.groups.path));
  if ((found = CARD.exec(body))) return reference(body, found.groups.name);
  if ((found = inputReference().exec(body))) return reference(body, found.groups.name);
  if ((found = BY_FILE.exec(body))) return validFilePath(found.groups.file) ? reference(body, "", "file", [], found.groups.id, found.groups.file) : null;
  if (body === "now") return reference(body, "now");
  if (body.startsWith("now:")) return reference(body, "now", "format", [body.slice(4)]); // `${now:date}`, `${now:%Y%m%d}`: the server checks the codes (engine/clock.py)
  if ((found = LOOP.exec(body))) {
    const path = stepsOf(found.groups.path);
    return path.length && found.groups.name !== "item" ? null : reference(body, found.groups.name, "", path); // only an item has fields
  }
  if ((found = BY_ID.exec(body))) {
    const path = stepsOf(found.groups.path);
    return path.length && found.groups.field !== "data" ? null : reference(body, "", found.groups.field, path, found.groups.id);
  }
  found = KEYED.exec(body);
  if (!found && (found = NAMED.exec(body))) {
    const path = stepsOf(found.groups.path);
    return path.length && found.groups.field !== "data" ? null : reference(body, nodeKey(found.groups.name), found.groups.field, path);
  }
  if (!found || (found.groups.path && found.groups.field !== "data")) return null;
  return reference(body, found.groups.key, found.groups.field, stepsOf(found.groups.path));
}

/** Every reference candidate of a text as `{shown, ref, index}` (`ref` is null when it is malformed): `references_in` of engine/context.py. `index` is where `shown`
 * starts in the text, so `text.slice(index, index + shown.length) === shown`: the place of the reference, from the one match that finds it. */
export function referencesOf(text) {
  return [...String(text ?? "").matchAll(CANDIDATE)].map((match) => ({ shown: match[0], ref: parseReference(match[1]), index: match.index }));
}

/** Every text of a setting value, however deep (a list, an object such as the tree of conditions): `texts_of` of engine/context.py. */
export function textsOf(value) {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(textsOf);
  if (value !== null && typeof value === "object") return Object.values(value).flatMap(textsOf);
  return [];
}

/** Every text of the settings of a node with where it sits: `{key, path, text}`, `key` the setting (the top-level key of the config) and `path` the way to the text inside its value
 * (`[]` for a text that is the value, else the keys and indexes of a list or an object). The order is that of `textsOf`. A key that starts with an underscore is no setting (the
 * draft's mock and test cases and the number of a placement are kept under such keys): the engine renders none of it, so nothing here reads it. */
export function textPlacesOf(config) {
  const places = [];
  const walk = (value, key, path) => {
    if (typeof value === "string") places.push({ key, path, text: value });
    else if (Array.isArray(value)) value.forEach((item, at) => walk(item, key, [...path, at]));
    else if (value !== null && typeof value === "object") for (const [name, item] of Object.entries(value)) walk(item, key, [...path, name]);
  };
  for (const [key, value] of Object.entries(config ?? {})) if (!key.startsWith("_")) walk(value, key, []);
  return places;
}

/** How the place of a guard's attachment is named where a setting key stands (`guard:<attachment id>`): the key the check gives the references of that place (ADR-164, ADR-177 §5.4). */
export const GUARD_KEY = "guard:";

/**
 * Every text a node holds, with where it sits: the texts of its settings (`textPlacesOf`) and, after them, the values the places of guards attached to it give the inputs of their
 * actions (ADR-177). A guard's place is not a setting of the node and is not stored with it (it lives on the attachment); it is read here because the guard watches this node and its
 * action reads the values from the same run, so a reference in it makes the same line as one in a setting. Its text has `key` `guard:<attachment id>`, `path` `[input name]` and `guard`.
 * @param {{id: string, config?: object|null}} reader the node
 * @param {{id: string, reader: string, guard: string, input_values: Object<string, string>}[]} [guards] the places of guards of the graph (`mappedPlaces` of guards/model.js)
 * @returns {{key: string, path: (string|number)[], text: string, guard?: {attachmentId: string, name: string, input: string}}[]}
 */
export function heldTextsOf(reader, guards = []) {
  const places = textPlacesOf(reader.config);
  for (const place of guards ?? []) {
    if (place.reader !== reader.id) continue;
    for (const [input, text] of Object.entries(place.input_values ?? {})) {
      if (typeof text === "string") places.push({ key: `${GUARD_KEY}${place.id}`, path: [input], text, guard: { attachmentId: place.id, name: place.guard, input } });
    }
  }
  return places;
}

/** The longest label a line carries; the references that do not fit are counted (`x, y, +2`), the tooltip has them all. */
export const LABEL_LIMIT = 24;

/** What a reference is called on its line: its last path segment, else the field; for a file its name. */
function segmentOf(ref) {
  if (ref.kind === "input") return ref.name;
  if (ref.field === "file") return ref.file.split("/").at(-1);
  return ref.path.at(-1) ?? ref.field;
}

/** The label of a line from the segments of its references, shortened when it is too long. */
export function labelOf(segments) {
  let shown = segments[0].length > LABEL_LIMIT ? `${segments[0].slice(0, LABEL_LIMIT - 1)}…` : segments[0];
  let count = 1;
  while (count < segments.length) {
    const rest = segments.length - count - 1;
    const next = `${shown}, ${segments[count]}`;
    if ((rest ? `${next}, +${rest}` : next).length > LABEL_LIMIT) break;
    shown = next;
    count += 1;
  }
  return count < segments.length ? `${shown}, +${segments.length - count}` : shown;
}

/** The node a reference names, as the engine finds it: by id, or by the key of its name when exactly one node has it; else null. */
function addressedBy(ref, byId, byKey) {
  if (ref.nodeId) return byId.get(ref.nodeId) ?? null;
  const named = byKey.get(ref.name); // a name that two nodes have names none, as the engine says it is ambiguous
  return named?.length === 1 ? named[0] : null;
}

/** The settings of an agent node that hold a prompt: an `${input.NAME}` there is read from the agent's own inputs first (agents/render.py, ADR-089), which the verdict knows (`facts.agentInputs`). */
export const PROMPT_KEYS = new Set(["system_prompt", "user_prompt"]);

/** The Trigger of a graph (the one node of the kind `trigger`), or null: the source of the lines of `${input.NAME}`. */
export function triggerOf(list) {
  return list.find((node) => node.kind === "trigger") ?? null;
}

/**
 * Every reference of the graph that makes a line, with where it sits.
 * @param {Iterable<{id: string, name?: string, config?: object|null}>|Map<string, object>} nodes the nodes of the graph with their settings as they are stored
 * @returns {{lineId: string, from: string, reader: string, key: string, path: (string|number)[], index: number, shown: string, ref: object, span: [number, number]}[]}
 *   `from` is the node the reference names and `reader` the node whose setting `key` holds it; `path` leads to the text inside the value of the setting and `span` is
 *   where the reference stands in that text (`text.slice(...span) === shown`); `lineId` is the line the occurrence belongs to. Only a reference that makes a line is one
 *   (see the top of this file); two equal references in one text are two occurrences. The order is that of the nodes, their settings and their texts.
 *   An occurrence in the place of a guard attached to the node (`guards`, see `heldTextsOf`) has `key` `guard:<attachment id>`, `path` `[input name]` and `guard`; it belongs to the
 *   same line as the references of the node's own settings (the data goes from the same node to the same card), after them.
 * @param {{id: string, reader: string, guard: string, input_values: Object<string, string>}[]} [guards] the places of guards of the graph that map the inputs of their actions
 */
export function occurrencesOf(nodes, guards = []) {
  const list = [...(nodes instanceof Map ? nodes.values() : nodes)];
  const byId = new Map(list.map((node) => [node.id, node]));
  const byKey = new Map();
  for (const node of list) byKey.set(nodeKey(node.name ?? ""), [...(byKey.get(nodeKey(node.name ?? "")) ?? []), node]);
  const trigger = triggerOf(list);
  const found = [];
  for (const reader of list) {
    for (const { key, path, text, guard } of heldTextsOf(reader, guards)) {
      if (!text.includes("${")) continue;
      for (const { shown, ref, index } of referencesOf(text)) {
        if (ref?.kind !== "node" && ref?.kind !== "input") continue;
        const target = ref.kind === "input" ? trigger : addressedBy(ref, byId, byKey);
        if (!target || target.id === reader.id) continue;
        found.push({ lineId: `${target.id}>${reader.id}`, from: target.id, reader: reader.id, key, path, index, shown, ref, span: [index, index + shown.length], ...(guard ? { guard } : {}) });
      }
    }
  }
  return found;
}

/**
 * The lines the references of a graph make.
 * @param {Iterable<{id: string, name?: string, config?: object|null}>|Map<string, object>} nodes the nodes of the graph with their settings as they are stored
 * @returns {{lines: {id: string, from: string, to: string, label: string, segments: string[], references: string[], occurrences: object[]}[],
 *   connected: Set<string>, partners: Map<string, string[]>}} `from` is the node a reference names and `to` the node whose setting holds it; `references` are the complete
 *   references as stored, in order and without repeats; `occurrences` are all of them with their places (`occurrencesOf`), repeats included; `connected` holds
 *   the ids of the nodes on a line (a node that is on none has no mapping); `partners` is for each connected node the ids it is mapped with, in order
 * @param {{id: string, reader: string, guard: string, input_values: Object<string, string>}[]} [guards] the places of guards of the graph (`occurrencesOf`)
 */
export function mappingOf(nodes, guards = []) {
  const found = new Map();
  for (const occurrence of occurrencesOf(nodes, guards)) {
    const line = found.get(occurrence.lineId) ?? { id: occurrence.lineId, from: occurrence.from, to: occurrence.reader, segments: [], references: [], occurrences: [] };
    const segment = segmentOf(occurrence.ref);
    if (!line.segments.includes(segment)) line.segments.push(segment);
    if (!line.references.includes(occurrence.shown)) line.references.push(occurrence.shown);
    line.occurrences.push(occurrence);
    found.set(occurrence.lineId, line);
  }
  const lines = [...found.values()].map((line) => ({ ...line, label: labelOf(line.segments) }));
  const connected = new Set();
  const partners = new Map();
  const partner = (id, other) => {
    connected.add(id);
    partners.set(id, [...(partners.get(id) ?? []).filter((p) => p !== other), other]);
  };
  for (const line of lines) {
    partner(line.from, line.to);
    partner(line.to, line.from);
  }
  return { lines, connected, partners };
}
