/* The mapping explorer's model, without a DOM: what can be mapped, as a tree with a text for each value, the search over it, the rows the
 * keyboard walks and the reference a click puts into a field.
 *
 * There is ONE list of what can be mapped: `candidatesFor` of reference-completion.js, the list the suggestions in a mapping field read. The
 * explorer takes exactly that list (`mappingCandidates` only gives it the explorer's defaults) and arranges it as a tree, so the two never differ:
 * a reference taken from the explorer is the reference the suggestion offers. The texts and types come from the manifests of the kinds (`values` of the
 * kind's description, ADR-054) or, for what the node's own settings decide (the fields of an answer format, the variables an Edit Fields node sets, the
 * outputs an action declares), from those settings. Nothing is stored anywhere: not a place, not a size, not the last choice. */
import { GUARD_HEAD, candidatesFor, insertCompletion, referenceText } from "./reference-completion.js";
import { t } from "../i18n.js";

export { insertCompletion, referenceText };

/** The heads of the general sources (not nodes), in the order they are listed, with what the explorer calls each. */
const GENERAL = [
  ["card.", () => t("editor.reference.card_of_run"), "card"],
  ["", null, "clock"], // `${now}`: a root that is itself the value
  ["input.", () => t("editor.mapping.root_inputs"), "plug"],
  ["loop.", () => t("editor.reference.loop_of_branch"), "refresh"],
  [GUARD_HEAD, () => t("editor.mapping.root_guard_values"), "shield"], // only in an action for guards (ADR-177)
  ["var.", () => t("editor.mapping.root_variables"), "tag"],
];

/** The id of the root of the guard values (an action for guards): the Trigger's note opens the explorer at it. */
export const GUARD_ROOT = `general:${GUARD_HEAD}`;

/**
 * Every candidate of the mapping: the same list as the suggestions of a field, without secrets and without the node being edited left out.
 * @param {{nodes: () => object[], contracts?: (node: object) => object|null, answers?: (node: object) => object[], guardValues?: () => object[]}} source what the editor says of the graph
 *   (`guardValues`: in an action for guards, the values the guard gives it, guards/model.js `guardValues`)
 * @param {{kinds: (kind: string) => object|undefined, cardFields?: {name: string, label: string}[], loopNames?: string[]}} options
 */
export function mappingCandidates(source, { kinds, cardFields = [], loopNames = [] }) {
  return candidatesFor(source.nodes(), { exceptId: null, allowSecrets: false, cardFields, kinds, contracts: source.contracts, answers: source.answers, scope: "all", loopNames, guardValues: source.guardValues?.() ?? [] });
}

/** The parts of a path, each a step of the tree: `data.usage.total_tokens` gives data, usage, total_tokens; a file is `file:` and its name (which may hold dots). */
export function segmentsOf(path) {
  if (path.startsWith("file:")) return path.length > 5 ? ["file:", path.slice(5)] : ["file:"];
  return path.split(".").filter(Boolean);
}

/** A text of the lists (which are short phrases: "the time of this moment") as the explorer shows it, starting with a capital. */
function sentence(text) {
  const shown = String(text ?? "");
  return shown.charAt(0).toUpperCase() + shown.slice(1);
}

function entryOf(candidate, id, label) {
  return {
    id,
    label,
    path: candidate.path.replace(/\.$/, ""),
    info: sentence(candidate.info),
    valueType: candidate.valueType ?? "any",
    origin: candidate.origin ?? "manifest",
    candidate: candidate.complete ? candidate : null, // what a click puts in the field; a partial one (`data.`, `file:`) is only a branch
    reference: candidate.complete ? referenceText(candidate) : null,
    outside: Boolean(candidate.outside),
    when: candidate.when ?? null, // a guard value that is there only sometimes: when (its text says so too)
    children: [],
  };
}

/** Add a candidate under `parent` at its path, making the steps in between (a step no candidate names has no text and no reference). */
function place(parent, candidate, idBase) {
  const steps = segmentsOf(candidate.path);
  let at = parent;
  steps.forEach((step, i) => {
    const id = `${idBase}${steps.slice(0, i + 1).join("/")}`;
    let child = at.children.find((c) => c.label === step);
    const last = i === steps.length - 1;
    if (!child) {
      child = last ? entryOf(candidate, id, step) : { id, label: step, path: steps.slice(0, i + 1).join("."), info: "", valueType: "object", origin: candidate.origin ?? "manifest", candidate: null, reference: null, outside: false, children: [] };
      at.children.push(child);
    } else if (last) {
      Object.assign(child, entryOf(candidate, child.id, step), { children: child.children });
    }
    at = child;
  });
}

/** A root of the tree: a row like the values below it, with what tells it from them (`kind`, the kind's name as `sub`, an icon, the id of the node). */
function rootOf(fields) {
  return { id: "", path: "", info: "", valueType: "object", origin: "general", candidate: null, reference: null, outside: false, children: [], kind: "general", label: "", sub: "", icon: "action", nodeId: null, ...fields };
}

/**
 * The tree of the candidates: a root for each general source and for each node that leaves something to map, with the values below it.
 * A node with no value is not in the tree: an action or a pipeline whose definition declares no outputs has nothing to map (ADR-083).
 * `${now}` is a root that is itself a value (it has a `reference`).
 * @returns {{id: string, kind: "general"|"node", label: string, sub: string, icon: string, nodeId: string|null, children: object[], reference: string|null}[]}
 */
export function buildTree(candidates) {
  const roots = [];
  const byHead = new Map();
  for (const c of candidates) {
    const known = byHead.get(c.head);
    if (known) known.members.push(c);
    else byHead.set(c.head, { head: c.head, members: [c] });
  }
  for (const [head, label, icon] of GENERAL) {
    const found = byHead.get(head);
    if (!found) continue;
    byHead.delete(head);
    if (head === "") {
      const c = found.members[0];
      roots.push(rootOf({ ...entryOf({ ...c, path: c.insert }, "general:now", c.insert), icon }));
      continue;
    }
    const root = rootOf({ id: `general:${head}`, label: label(), icon });
    for (const c of found.members) place(root, { ...c, path: c.insert.slice(head.length) }, `${root.id}/`);
    roots.push(root);
  }
  for (const { head, members } of byHead.values()) {
    const first = members[0];
    if (!first.nodeId) continue; // secrets are never listed; anything else without a node is not a node
    const root = rootOf({ id: `node:${first.nodeId}`, kind: "node", label: head.slice("node:".length, -1), sub: first.kindLabel ?? first.kind ?? "", icon: first.groupIcon ?? "action", nodeId: first.nodeId });
    for (const c of members) place(root, { ...c, path: c.insert.slice(head.length) }, `${root.id}/`);
    // an action that declares no outputs leaves no data: only the fields every result has are left, which are no reason to list it
    if (members.some((m) => m.contract) && !root.children.some((c) => c.label === "data" && c.children.length)) continue;
    roots.push(root);
  }
  return roots;
}

/** An entry and everything below it, as a description only: the kind of a node is not a node yet, so none of its values has a reference to put in a field. */
function described(entry) {
  return { ...entry, candidate: null, reference: null, children: entry.children.map(described) };
}

/**
 * The catalogue of the kinds a graph can take: a root for each kind of `types` (the kinds the "+" menu offers, in that order), with the values a node of
 * that kind leaves, each with its text and type. They are the values `candidatesFor` gives a node of the kind, so they are those the node will have;
 * but they only describe: nothing in the catalogue has a reference, a click cannot put it in a field, until a node of the kind is in the graph.
 * A kind that leaves nothing is listed all the same, with a text that says so (one that links a definition says that the definition decides).
 * @param {{kind: string, label: string, links_to?: unknown, menu_icon?: string, icon?: string}[]} types
 * @param {{kinds: (kind: string) => object|undefined}} options
 */
export function kindRoots(types, { kinds }) {
  const pseudo = types.map((type) => ({ id: `kind:${type.kind}`, kind: type.kind, name: type.label, config: {} }));
  const found = buildTree(candidatesFor(pseudo, { exceptId: null, allowSecrets: false, kinds, contracts: () => null, answers: () => [], scope: "all" }).filter((c) => c.nodeId));
  return types.map((type) => {
    const own = found.find((r) => r.nodeId === `kind:${type.kind}`);
    const fields = { id: `kind:${type.kind}`, kind: "kind", label: type.label, sub: t("editor.mapping.kind_sub"), icon: type.menu_icon ?? type.icon ?? "action", nodeId: null };
    if (!own) return rootOf({ ...fields, info: type.links_to ? t("editor.mapping.kind_depends") : t("editor.mapping.node_has_none") });
    return described({ ...own, ...fields });
  });
}

/** The roots of the graph with the catalogue of the kinds after them (the roots alone when there are no `types`). */
export function withKinds(roots, types, options) {
  return types?.length ? [...roots, ...kindRoots(types, options)] : roots;
}

/**
 * The roots with `availability` set on every node's row and on each value below it (availability-model.js: whether the value is there for the reader).
 * The general sources, the catalogue of the kinds and the reader's own row get none, and without `states` the roots are returned as they are. Only a
 * description is added: no reference, no candidate and no text changes.
 * @param {ReturnType<typeof buildTree>} roots
 * @param {Map<string, string>|null} states the result of `availabilityAt`
 */
export function withAvailability(roots, states) {
  if (!states) return roots;
  const mark = (entry, state) => ({ ...entry, availability: state, children: entry.children.map((c) => mark(c, state)) });
  return roots.map((root) => (root.kind === "node" && states.has(root.nodeId) ? mark(root, states.get(root.nodeId)) : root));
}

/** The root of a node (by its id), or null when the node has nothing to map. */
export function rootOfNode(roots, nodeId) {
  return roots.find((r) => r.nodeId === nodeId) ?? null;
}

/**
 * The root of the declared inputs of the Trigger `nodeId`, as the root of a node: the values of the general root `input.` (the one list, `candidatesFor`) under the Trigger, so that the Mapping tab
 * can offer them from the Trigger like the outputs of another node. Null when the Trigger declares no input. The references are the same (`${input.NAME}`): only the way to them differs.
 */
export function rootOfTrigger(roots, nodeId, label = "") {
  const inputs = roots.find((r) => r.id === `general:input.`);
  return inputs && nodeId ? { ...inputs, id: `node:${nodeId}`, kind: "node", nodeId, label, sub: t("editor.mapping.root_inputs") } : null;
}

function textOf(entry) {
  return `${entry.label} ${entry.path} ${entry.info} ${entry.reference ?? ""}`.toLowerCase();
}

/**
 * The tree a search leaves: every word of `query` must be found, in the name of the node, in the path, in the reference or in the text of a value. A
 * root whose name matches shows all its values that match the rest of the words (all of them when there are none); a value that matches keeps the
 * steps above it. `open` is set on what a search found, so the user sees it.
 */
export function filterTree(roots, query) {
  const words = String(query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return roots;
  const keep = (entry, head, rest) => {
    const children = entry.children.map((c) => keep(c, head, rest)).filter(Boolean);
    const own = textOf(entry);
    const found = rest.every((w) => own.includes(w) || head.includes(w));
    return found || children.length ? { ...entry, children, open: children.length > 0 } : null;
  };
  const out = [];
  for (const root of roots) {
    const head = `${root.label} ${root.sub}`.toLowerCase();
    const named = words.filter((w) => head.includes(w));
    const rest = words.filter((w) => !head.includes(w));
    if (!rest.length) {
      out.push({ ...root, open: false }); // only the name matched: the node as it is, nothing opened
      continue;
    }
    const children = root.children.map((c) => keep(c, head, rest)).filter(Boolean);
    const own = root.reference && rest.every((w) => textOf(root).includes(w));
    if (children.length || own) out.push({ ...root, children, open: true, named: named.length > 0 });
  }
  return out;
}

/**
 * The rows the tree shows now: a row for each root and each value under an open one, with its depth, whether it can open and whether it is open.
 * @param {ReturnType<typeof buildTree>} roots
 * @param {Set<string>} openIds the ids of what the user opened
 * @param {boolean} [searching] a search is on: what it found (`open`) is open whatever the user did
 */
export function visibleRows(roots, openIds, searching = false) {
  const rows = [];
  const walk = (entry, depth, parent) => {
    const expandable = entry.children.length > 0;
    const open = expandable && (openIds.has(entry.id) || (searching && entry.open === true));
    rows.push({ id: entry.id, entry, depth, parent, expandable, open });
    if (open) for (const child of entry.children) walk(child, depth + 1, entry.id);
  };
  for (const root of roots) walk(root, 0, null);
  return rows;
}

/**
 * What a key does in the tree (WAI-ARIA tree pattern): the id of the row the focus moves to, and whether a row opens or closes.
 * @returns {{focus: string, toggle?: "open"|"close"}|null} null for a key the tree does not use
 */
export function keyStep(rows, currentId, key) {
  if (!rows.length) return null;
  const at = Math.max(0, rows.findIndex((r) => r.id === currentId));
  const row = rows[at];
  if (key === "ArrowDown") return { focus: rows[Math.min(at + 1, rows.length - 1)].id };
  if (key === "ArrowUp") return { focus: rows[Math.max(at - 1, 0)].id };
  if (key === "Home") return { focus: rows[0].id };
  if (key === "End") return { focus: rows[rows.length - 1].id };
  if (key === "ArrowRight") {
    if (row.expandable && !row.open) return { focus: row.id, toggle: "open" };
    if (row.expandable && row.open) return { focus: rows[at + 1].id };
    return { focus: row.id };
  }
  if (key === "ArrowLeft") {
    if (row.expandable && row.open) return { focus: row.id, toggle: "close" };
    return { focus: row.parent ?? row.id };
  }
  return null;
}

/** What Enter or a click does to a row: a value that can be put in a field is chosen; a branch opens or closes. */
export function activate(row) {
  if (row.entry.reference) return { choose: row.entry };
  return row.expandable ? { toggle: row.open ? "close" : "open" } : {};
}

/**
 * Whether a reference may go into a field: a prompt of an agent takes only the artifact and the inputs (agents/render.py), so a node's value or a
 * variable is copied instead. A field of a guard's place on a scope that is not a node (`"guard"`, ADR-177 §5.6) takes everything but the inputs and
 * the loop of the action that runs (the guard does not fire inside one action there), so those are copied. `scope` is what the field says of itself
 * (`data-reference-scope`).
 */
export function fitsField(entry, scope) {
  const insert = entry.candidate?.insert ?? "";
  if (scope === "guard") return !insert.startsWith("input.") && !insert.startsWith("loop.");
  if (scope !== "prompt") return true;
  return insert.startsWith("card.") || insert.startsWith("input.");
}
