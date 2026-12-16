/* What each reference of the graph says of itself in the Mapping tab, without a DOM: whether the node it names is there, and whether the value it names is still one that node leaves.
 * Nothing is stored: the verdicts are derived from what the editor already has (the nodes with their settings, the descriptions of the kinds, the answer format of an agent, the list of
 * values the explorer offers), once for each change of the graph, like the lines. Where the server's check has said something of a reference (`facts.server`, mapping-server-model.js, ADR-164)
 * its verdict wins; the editor judges what the server does not say, so the tab works before the check has answered and without it. The Mapping tab judges DATA only. Whether a node runs before
 * another one is the flow's business and stays with Definition and the check before publishing: `node_not_before`, `loop_*` and `node_elsewhere` are never said here.
 *
 * The states of one reference (`verdict.state`):
 *  - `ok`         nothing is wrong, or nothing can be told (a fixed field, a kind that is not described): no mark;
 *  - `unchecked`  the value depends on the run (the free data of a Code node, a key of a request's answer the manifest does not list): no mark, the details say so;
 *  - `warning`    the types are certain not to fit: a mark and a text, never a block;
 *  - `unfit`      the node is there but what the reference names is not (no result, no such file, not a list, a field the answer format no longer has, an output the action or pipeline it runs
 *                 does not declare): the line is drawn invalid.
 * A reference whose node is not there (`brokenOf`) has no line, because a line needs a source: it is marked at the node that holds it. The codes are those of the check
 * (graph/preflight.py): `node_missing`, `reference_unknown_node`, `name_ambiguous`, `reference_malformed`, `node_no_result`, `node_no_files`, `not_a_list`, `output_missing`, `placement_no_contract`;
 * `data_field_missing` (the check does not look at a field an answer format lost) and `type_conflict` are the editor's own. `output_missing` is also the editor's where it holds the contract of the
 * node (`facts.contract`); `placement_no_contract` is the check's alone. A false alarm is worse than none: only what the data decides is judged, and the cases that are left out are named where they are left out. */
import { declaredFilesOf, labelsFor, nodeKey, valueTypeOf } from "./reference-completion.js";
import { PROMPT_KEYS, heldTextsOf, referencesOf } from "./mapping-lines-model.js";
import { BROKEN_CODES, UNFIT_CODES } from "./mapping-server-model.js";

/** Settings whose text is run or sent as written (a script, a query): never read as references (graph/readable_references.py `LITERAL_KEYS`). */
const LITERAL_KEYS = new Set(["code", "query"]);
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const ID_FORM = new RegExp(`^node:${UUID}\\.`);
const FIELD = /^(?<name>.+?)\.(?:output|exit_code|outcome|reason|data|success|attempts|duration_ms|error_kind|file:)/;
/** A reference that names a node: by id, by the key of its name, by its name in brackets or by the readable form. */
const NAMES_A_NODE = /^(?:node[.:]|\()/;

/** The kinds whose `data` is shaped by the user, so the check cannot tell which keys are lists (graph/preflight.py `_FREE_DATA_KINDS`). */
const FREE_DATA_KINDS = new Set(["script"]);

/** What an agent's data holds besides the fields of its answer format: the names the answer format may not use (graph/field_schema.py `RESERVED_NAMES["agent_data"]`), the files
 * of a long answer and the documents of Hand Over Tools. The manifest lists only a few of them (`result_data`), so this is the complete list a removed field is told from. */
const AGENT_OWN_DATA = "agent_id agent_version provider model usage finish_reason attempts status iterations max_iterations limit_reached fallback fallback_used tools repaired answer_calls files handovers".split(" ");

const ok = () => ({ state: "ok" });

function listOf(nodes) {
  return [...(nodes instanceof Map ? nodes.values() : nodes)];
}

/** The part of a readable reference that is the node's name (`Fetch` of `node:Fetch.data.x`). */
function readableName(body) {
  const rest = body.slice("node:".length);
  return FIELD.exec(rest)?.groups.name ?? rest;
}

/**
 * Every reference of the graph that names a node that cannot be found, with where it sits.
 * @param {Iterable<object>|Map<string, object>} nodes the nodes of the graph with their settings as they are stored
 * @param {{kinds: (kind: string) => object|undefined, server?: (reader: string, text: string) => {code: string}|undefined, guards?: object[]}} facts the descriptions of the kinds, what the check says of a
 *   reference, and the places of the guards attached to the nodes (`heldTextsOf` of mapping-lines-model.js: a broken reference there is told at the watched node, with its `guard`)
 * @returns {{reader: string, key: string, path: (string|number)[], index: number, shown: string, span: [number, number], code: string, name?: string, shared?: boolean, guard?: object}[]} `reader` is the node whose setting `key` holds the
 *   reference; `code` is the check's: `node_missing` (an id no node has any more), `reference_unknown_node` (the readable form of a name no node has, or that more than one has; `shared` says
 *   which), `name_ambiguous` (a name two nodes that leave a result have), `reference_malformed` (a reference that names a node and is spelt wrong). A name that no node has, written as
 *   `${node.KEY...}` or `${(Name)...}`, is not listed unless the check says that no node of any action has it (`node_missing`): it may be a node of another action, which the editor cannot see.
 *   The order is that of the nodes, their settings and their texts.
 */
export function brokenOf(nodes, { kinds, server, guards = [] }) {
  const list = listOf(nodes);
  const byId = new Set(list.map((node) => node.id));
  const producing = new Map();
  for (const node of list) {
    if (!kinds(node.kind)?.produces_result) continue; // the engine counts the nodes that leave a result (a trigger or an output of the same name is no second one)
    const key = nodeKey(node.name ?? "");
    producing.set(key, (producing.get(key) ?? 0) + 1);
  }
  const labels = [...labelsFor(list).values()];
  /** What the editor itself says of one reference: an entry for the broken ones, else null. */
  const ownOf = (where, shown, ref) => {
    if (ref) {
      if (ref.kind !== "node") return null;
      if (ref.nodeId) return byId.has(ref.nodeId) ? null : { ...where, code: "node_missing" };
      return (producing.get(ref.name) ?? 0) > 1 ? { ...where, code: "name_ambiguous", name: ref.name } : null;
    }
    const body = shown.slice(2, -1);
    if (!NAMES_A_NODE.test(body)) return null; // a malformed card, input, variable or loop reference is no mapping between nodes
    if (body.startsWith("node:") && !ID_FORM.test(body)) {
      const name = readableName(body);
      if (labels.filter((label) => label === name).length === 1) return null; // it names one node: the save writes the id
      return { ...where, code: "reference_unknown_node", name, shared: labels.some((label) => label.startsWith(`${name} #`) && /^\d+$/.test(label.slice(name.length + 2))) };
    }
    return { ...where, code: "reference_malformed" };
  };
  const found = [];
  for (const reader of list) {
    for (const { key, path, text, guard } of heldTextsOf(reader, guards)) {
      if (LITERAL_KEYS.has(key) || !text.includes("${")) continue;
      for (const { shown, ref, index } of referencesOf(text)) {
        const where = { reader: reader.id, key, path, index, shown, span: [index, index + shown.length], ...(guard ? { guard } : {}) };
        const own = ownOf(where, shown, ref);
        const said = server?.(reader.id, shown)?.code;
        if (!said) {
          if (own) found.push(own); // the check says nothing of it (it was not asked, or it is out of date): the editor's own verdict stands
        } else if (BROKEN_CODES.includes(said)) {
          // the server's verdict wins; what the editor knows of the words (the name a reference is written with) it keeps
          found.push({ ...(own ?? { ...where, ...(ref?.kind === "node" && !ref.nodeId ? { name: ref.name } : {}) }), code: said });
        } // else: the check says the node is there and the value is not (`unfit`): the reference is not broken
      }
    }
  }
  return found;
}

/**
 * The values the explorer offers, as the two questions the verdicts ask: whether a value (or a step on the way to one) is listed, and its type. The list is the one the suggestions of a
 * field read (`candidatesFor`), so what the Mapping tab calls known is what the editor offers.
 * @param {{nodeId?: string, insert: string, head?: string, valueType?: string}[]} candidates what `candidatesFor` lists
 * @returns {{listed: (nodeId: string, path: string) => boolean, valueType: (nodeId: string, path: string) => string|undefined}} `path` is `data.x`, `file:name` or a fixed field
 */
export function valueIndexOf(candidates) {
  const types = new Map();
  for (const candidate of candidates) {
    if (!candidate.nodeId || !candidate.head || !candidate.insert.startsWith(candidate.head)) continue;
    types.set(`${candidate.nodeId}|${candidate.insert.slice(candidate.head.length)}`, candidate.valueType);
  }
  return {
    listed: (nodeId, path) => [...types.keys()].some((key) => key === `${nodeId}|${path}` || key.startsWith(`${nodeId}|${path}.`)),
    valueType: (nodeId, path) => types.get(`${nodeId}|${path}`),
  };
}

/** The types a value of the kind `from` is certain not to fit in a field of the type `to`: an output is a text that the type reads (graph/field_schema.py `coerce`), so a list or an
 * object is no number and no true or false, a true or false is no number, and a number is no true or false. A text may hold anything the type reads, and every value is a text or a list. */
const CONFLICTS = { number: new Set(["list", "object", "flag"]), boolean: new Set(["list", "object", "number"]) };

/** Whether a value of the type `from` (as the explorer names the types) can never be read as `to` (a type of a field of an Output). Anything not known is no conflict. */
export function typeConflictOf(from, to) {
  return Boolean(from && to && CONFLICTS[to]?.has(from));
}

/** The path of a value as the explorer's list names it: `data.x`, `file:name`, else the field. */
function valueKey(ref) {
  if (ref.field === "file") return `file:${ref.file}`;
  return ref.field === "data" && ref.path.length ? ["data", ...ref.path].join(".") : ref.field;
}

/** The names of the output values a Code node declares (the setting its kind's `data_fields` names), else null: a node that declares none keeps its free data, nothing about it is judged. Once it declares
 * some, they are what the Mapping tab holds it to: a reference to a key it does not declare (a value renamed or removed) does not fit, though the key still works when the code sets it (ADR-185). */
function declaredOutputsOf(target, description) {
  if (!FREE_DATA_KINDS.has(target.kind) || !description.data_fields?.setting) return null;
  const list = target.config?.[description.data_fields.setting];
  const names = (Array.isArray(list) ? list : []).map((field) => field?.name || field?.variable).filter(Boolean); // a row that names only its variable is named like it (the server fills it in)
  return names.length ? names : null;
}

/** The keys of `data` an agent's result can hold and the fields of its format, when the format is known; else null. */
function agentData(target, description, facts) {
  if (target.kind !== "agent") return null;
  const format = facts.format?.(target);
  if (!Array.isArray(format)) return null; // not read yet, or not readable: the editor cannot tell
  const names = format.map((field) => field.name);
  const fixed = (description.result_data ?? []).map((path) => path.split(".")[0]);
  return { keys: new Set([...AGENT_OWN_DATA, ...fixed, ...names]), names, lists: new Set(format.filter((field) => field.type === "list").map((field) => field.name)) };
}

/** The keys of `data` that are lists, when the editor can tell (graph/preflight.py `_list_fields`); else null. */
function listsOf(target, description, agent) {
  if (target.kind === "agent") return agent?.lists ?? null;
  if (FREE_DATA_KINDS.has(target.kind) || !(description.result_data ?? []).length) return null;
  return new Set(description.result_lists ?? []);
}

/** The type of the field of an Output that holds this reference as its whole value, else null: only then the type decides what is read of the value. */
function placeTypeOf(reader, occurrence, facts) {
  const setting = facts.kinds(reader.kind)?.settings?.find((s) => s.key === occurrence.key);
  if (setting?.type !== "fields" || setting.field_extra !== "value" || occurrence.path.length !== 2 || occurrence.path[1] !== "value") return null;
  const field = reader.config?.[occurrence.key]?.[occurrence.path[0]];
  return typeof field?.value === "string" && field.value.trim() === occurrence.shown ? (field.type ?? null) : null;
}

/** What the check says of a reference that does not fit, for a reference the editor judges ok or only warns of: the words need the names of the files and lists, which the kind and its answer format give. */
function unfitFromServer(code, occurrence, target, facts) {
  const { ref } = occurrence;
  const description = facts.kinds(target.kind) ?? {};
  if (code === "output_missing") return { state: "unfit", code, field: ref.path?.[0], outputs: facts.contract?.(target)?.outputs ?? [], placement: target.kind };
  if (code === "placement_no_contract") return { state: "unfit", code, placement: target.kind };
  if (code === "node_no_files") return { state: "unfit", code, file: ref.file, files: description.result_files ?? [] };
  if (code === "not_a_list") {
    const agent = agentData(target, description, facts);
    return { state: "unfit", code, field: ref.path?.[0], lists: [...(listsOf(target, description, agent) ?? [])] };
  }
  return { state: "unfit", code };
}

/** What one reference that makes a line says of itself: the server's verdict where the check has one and the reference does not fit, else the editor's own (see the states at the top). */
function verdictOf(occurrence, target, reader, facts) {
  const own = judgeByEditor(occurrence, target, reader, facts);
  const said = facts.server?.(reader.id, occurrence.shown)?.code;
  if (!said || !UNFIT_CODES.includes(said)) return own; // the check says nothing of it, or that it is broken (that is `brokenOf`'s, a reference that has a line is not): the editor's own verdict stands
  if (own.state === "unfit" && said !== "placement_no_contract") return own; // the editor's own unfit verdict has the better words (a field the answer format lost); the check's word wins for a placement with no contract
  return unfitFromServer(said, occurrence, target, facts);
}

/** What the editor alone says of a reference to the result of an action or pipeline node: only that the output it names is not one the definition declares, and only where the editor holds what the
 * definition declares (`facts.contract`; a contract that is not read yet, or could not be, is not judged). The check says the rest (`placement_no_contract`, and the files). */
function judgePlacement(occurrence, target, facts) {
  const { ref } = occurrence;
  const contract = facts.contract?.(target);
  if (!contract || ref.field !== "data" || !ref.path.length || contract.outputs.includes(ref.path[0])) return ok();
  return { state: "unfit", code: "output_missing", field: ref.path[0], outputs: contract.outputs, placement: target.kind };
}

/** What the editor alone says of `${input.NAME}`, whose source is the Trigger: the Trigger holds what it declares, so a name it does not declare any more (removed or renamed) does not fit
 * (`input_missing`, the check's code); a declared input has a type, which is told from the type of the field it fills as for any other value. */
function judgeInput(occurrence, target, reader, facts) {
  const declared = target.config?.inputs ?? [];
  const spec = declared.find((input) => input.name === occurrence.ref.name);
  if (!spec && reader.kind === "agent" && PROMPT_KEYS.has(occurrence.key) && facts.agentInputs?.(reader)?.includes(occurrence.ref.name)) return ok(); // the agent's own input wins in its prompts
  if (!spec) return { state: "unfit", code: "input_missing", field: occurrence.ref.name, inputs: declared.map((input) => input.name) };
  const placeType = placeTypeOf(reader, occurrence, facts);
  const valueType = valueTypeOf(spec.type);
  return typeConflictOf(valueType, placeType) ? { state: "warning", code: "type_conflict", valueType, placeType } : ok();
}

/** What the editor alone says of one reference that makes a line. */
function judgeByEditor(occurrence, target, reader, facts) {
  if (occurrence.ref.kind === "input") return judgeInput(occurrence, target, reader, facts);
  const description = facts.kinds(target.kind);
  const { ref } = occurrence;
  if (!description) return ok(); // not described
  if (["action", "pipeline"].includes(description.behaviour)) return judgePlacement(occurrence, target, facts); // the contract is another graph's: judged where the editor holds it
  if (ref.field === "file") {
    const declared = FREE_DATA_KINDS.has(target.kind) ? declaredFilesOf(target, description) : [];
    if (declared.length) return declared.includes(ref.file) ? ok() : { state: "unfit", code: "node_no_files", file: ref.file, files: declared }; // a Code node that declares its files: those are its files
    const named = description.result_files ?? [];
    if (named.length) return named.includes(ref.file) ? ok() : { state: "unfit", code: "node_no_files", file: ref.file, files: named };
    return description.produces_files ? { state: "unchecked" } : { state: "unfit", code: "node_no_files", file: ref.file, files: [] }; // a Code node's and a Workbench's depend on the run
  }
  if (description.produces_result === false) return { state: "unfit", code: "node_no_result" };
  let found = ok();
  if (ref.field === "data" && ref.path.length) {
    const first = ref.path[0];
    const outputs = declaredOutputsOf(target, description);
    if (outputs && first !== "files" && !outputs.includes(first)) return { state: "unfit", code: "output_missing", field: first, outputs, placement: target.kind };
    const agent = agentData(target, description, facts);
    if (agent && !agent.keys.has(first)) return { state: "unfit", code: "data_field_missing", field: first, fields: agent.names };
    const lists = listsOf(target, description, agent);
    if (ref.path.length === 2 && ref.path[1] === "length" && lists && !lists.has(first)) return { state: "unfit", code: "not_a_list", field: first, lists: [...lists] };
    if (!agent && !facts.listed?.(target.id, `data.${first}`)) found = { state: "unchecked" };
  }
  const placeType = placeTypeOf(reader, occurrence, facts);
  const valueType = facts.valueType?.(target.id, valueKey(ref));
  if (typeConflictOf(valueType, placeType)) return { state: "warning", code: "type_conflict", valueType, placeType };
  return found;
}

const WORST = ["ok", "unchecked", "warning", "unfit"];

/**
 * The verdicts of a graph.
 * @param {Iterable<object>|Map<string, object>} nodes the nodes of the graph
 * @param {{lines: {id: string, from: string, to: string, occurrences: object[]}[]}} model what `mappingOf` made of the same nodes
 * @param {{kinds: (kind: string) => object|undefined, format?: (node: object) => {name: string, type: string}[]|null, listed?: (nodeId: string, path: string) => boolean,
 *   valueType?: (nodeId: string, path: string) => string|undefined, contract?: (node: object) => {outputs: string[]}|null}} facts `kinds` gives the description of a kind (what the server says: `produces_result`, `result_files`, `result_data`, ...),
 *   `format` the answer format of an agent node when it is known (its own, or its agent's), `listed` whether the explorer lists a value (`data.x`, `file:name`) and `valueType` its type,
 *   `contract` the names of the outputs the definition of an action or pipeline node declares, or null when the editor has not read them (so nothing is said),
 *   `server` what the check says of the reference `text` in the settings of the node `reader` (`verdictsFrom` of mapping-server-model.js), `guards` the places of the guards the model's lines
 *   were read with (`mappingOf(nodes, guards)`), so their broken references are told too
 * @returns {{broken: object[], brokenBy: Map<string, object[]>, lines: Map<string, {state: string, verdicts: ({state: string, code?: string})[]}>}} `broken` are the references of `brokenOf`,
 *   `brokenBy` the same for each node that holds them, `lines` for each line the verdict of each of its occurrences (in their order) and the worst of them as the state of the line
 */
export function validityOf(nodes, model, facts) {
  const list = listOf(nodes);
  const byId = new Map(list.map((node) => [node.id, node]));
  const broken = brokenOf(list, facts);
  const brokenBy = new Map();
  for (const entry of broken) brokenBy.set(entry.reader, [...(brokenBy.get(entry.reader) ?? []), entry]);
  const lines = new Map();
  for (const line of model.lines) {
    const target = byId.get(line.from);
    const reader = byId.get(line.to);
    const verdicts = line.occurrences.map((occurrence, index) => ({ index, ...(target && reader ? verdictOf(occurrence, target, reader, facts) : ok()) }));
    const state = verdicts.reduce((worst, v) => (WORST.indexOf(v.state) > WORST.indexOf(worst) ? v.state : worst), "ok");
    lines.set(line.id, { state: state === "unchecked" ? "ok" : state, verdicts });
  }
  return { broken, brokenBy, lines };
}
