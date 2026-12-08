/* The lines of the Mapping tab, without a DOM: which node addresses which, read from the references in the settings of the nodes. Nothing is stored and nothing is
 * resolved here; a line is a way of showing a reference that is in a field already, so there is no second state and no second resolver.
 *
 * A reference such as `${node:ID.data.x}` is the ADDRESS: it names the node the data comes from. The node whose setting holds the text is the one that USES it.
 * The line goes the way the data goes: from the addressed node to the node that uses it. Only a reference to a node counts (`card`, `input`, `now`, `loop` and `var`
 * have no node as source), and only when the node is in the graph and is not the node itself. A reference that names no node of the graph or is malformed makes no
 * line: the check of the graph reports it.
 *
 * The grammar is the server's. `parseReference` and `referencesOf` are the mirror of `parse` and `references_in` in engine/context.py, and `textsOf` of its
 * `texts_of` (every text of a setting, however deep): the one thing the engine and the check read the references of a node from. A change of the grammar has
 * to change tests/js/fixtures/reference-grammar.json, which tests/test_reference_grammar_mirror.py runs against the server and
 * tests/js/mapping-lines-model.test.mjs against this file, so the two cannot drift. */
import { nodeKey } from "./reference-completion.js";

const FIELDS = "output|exit_code|outcome|reason|data|success|attempts|duration_ms|error_kind";
const PATH = "(?<path>(?:\\.[A-Za-z0-9_-]{1,64}){0,8})";
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const KEYED = new RegExp(`^node\\.(?<key>[A-Za-z0-9_-]{1,255})\\.(?<field>${FIELDS})${PATH}$`);
const NAMED = new RegExp(`^\\((?<name>[^()}\\r\\n]{1,255})\\)\\.(?<field>${FIELDS})${PATH}$`);
const BY_ID = new RegExp(`^node:(?<id>${UUID})\\.(?<field>${FIELDS})${PATH}$`);
const BY_FILE = new RegExp(`^node:(?<id>${UUID})\\.file:(?<file>[^}\\r\\n]{1,200})$`);
const VARIABLE = new RegExp(`^var\\.(?<name>[a-z][a-z0-9_]{0,63})${PATH}$`);
const CARD = /^card\.(?<name>[a-z][a-z0-9_]{0,31})$/;
const INPUT = /^input\.(?<name>[a-z][a-z0-9_]{0,31})$/;
const LOOP = new RegExp(`^loop\\.(?<name>item|index|count|round|max_rounds)${PATH}$`);
const CANDIDATE = /\$\{((?:(?:node|var|card|input|loop|now)\.|now(?=\})|node:|\()[^}\r\n]{0,400})\}/g;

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
  if ((found = INPUT.exec(body))) return reference(body, found.groups.name);
  if ((found = BY_FILE.exec(body))) return validFilePath(found.groups.file) ? reference(body, "", "file", [], found.groups.id, found.groups.file) : null;
  if (body === "now") return reference(body, "now");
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

/** Every reference candidate of a text as `{shown, ref}` (`ref` is null when it is malformed): `references_in` of engine/context.py. */
export function referencesOf(text) {
  return [...String(text ?? "").matchAll(CANDIDATE)].map((match) => ({ shown: match[0], ref: parseReference(match[1]) }));
}

/** Every text of a setting value, however deep (a list, an object such as the tree of conditions): `texts_of` of engine/context.py. */
export function textsOf(value) {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(textsOf);
  if (value !== null && typeof value === "object") return Object.values(value).flatMap(textsOf);
  return [];
}

/** The longest label a line carries; the references that do not fit are counted (`x, y, +2`), the tooltip has them all. */
export const LABEL_LIMIT = 24;

/** What a reference is called on its line: its last path segment, else the field; for a file its name. */
function segmentOf(ref) {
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

/**
 * The lines the references of a graph make.
 * @param {Iterable<{id: string, name?: string, config?: object|null}>|Map<string, object>} nodes the nodes of the graph with their settings as they are stored
 * @returns {{lines: {id: string, from: string, to: string, label: string, segments: string[], references: string[]}[],
 *   connected: Set<string>, partners: Map<string, string[]>}} `from` is the node a reference names and `to` the node whose setting holds it; `references` are the complete
 *   references as stored, in order and without repeats; `connected` holds
 *   the ids of the nodes on a line (a node that is on none has no mapping); `partners` is for each connected node the ids it is mapped with, in order
 */
export function mappingOf(nodes) {
  const list = [...(nodes instanceof Map ? nodes.values() : nodes)];
  const byId = new Map(list.map((node) => [node.id, node]));
  const byKey = new Map();
  for (const node of list) byKey.set(nodeKey(node.name ?? ""), [...(byKey.get(nodeKey(node.name ?? "")) ?? []), node]);
  const found = new Map();
  for (const user of list) {
    for (const text of textsOf(user.config)) {
      if (!text.includes("${")) continue;
      for (const { shown, ref } of referencesOf(text)) {
        if (ref?.kind !== "node") continue;
        const named = ref.nodeId ? null : byKey.get(ref.name); // a name that two nodes have names none, as the engine says it is ambiguous
        const target = ref.nodeId ? byId.get(ref.nodeId) : named?.length === 1 ? named[0] : null;
        if (!target || target.id === user.id) continue;
        const id = `${target.id}>${user.id}`;
        const line = found.get(id) ?? { id, from: target.id, to: user.id, segments: [], references: [] };
        const segment = segmentOf(ref);
        if (!line.segments.includes(segment)) line.segments.push(segment);
        if (!line.references.includes(shown)) line.references.push(shown);
        found.set(id, line);
      }
    }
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
