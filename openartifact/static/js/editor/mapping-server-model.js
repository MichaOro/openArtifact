/* What the server's check says of each reference of a graph, kept for the Mapping tab without a DOM (ADR-164). The check (`GET .../check?scope=references`) answers findings; those that are about
 * a reference carry it (`reference: {key, text, source_id, about}`). This module turns the answer into verdicts that the tab can ask for by the node that holds a reference and its text, and
 * keeps one rule: a verdict is only as good as the graph it was made for. The answer is made for the graph as it was when it was asked (the snapshot), so a verdict is used only while the
 * node that holds the reference is unchanged and the set of nodes (their names, kinds and answer formats) is the same as then. Anything else is dropped until a new answer is there, and the
 * tab judges it by itself meanwhile (mapping-validity-model.js). Nothing is stored in the browser; the record lives as long as the editor does.
 *
 * Only what is about the data of a mapping is kept (`about: "data"`). The findings about the flow (`node_not_before`, `loop_*`, `node_elsewhere`) are never said in the Mapping tab. */

/** The codes of the check that say a reference names no node that can be found (the same as the editor's own `brokenOf`). */
export const BROKEN_CODES = ["node_missing", "reference_unknown_node", "name_ambiguous", "reference_malformed"];
/** The codes that say the node is there and the value is not (the same as the editor's own `unfit` verdicts), and the two of an action or pipeline node: the definition it runs declares no such output
 * (`output_missing`), or declares neither inputs nor outputs (`placement_no_contract`, ADR-169). */
export const UNFIT_CODES = ["node_no_result", "node_no_files", "not_a_list", "output_missing", "placement_no_contract"];

/** A value with its keys in order, so that two equal settings compare equal as text whatever order they were read in. */
function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (value !== null && typeof value === "object") return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])]));
  return value;
}

/** The settings of a node as text, without the keys that are no setting (a draft's mock and cases, a placement's number: they start with an underscore). */
function settingsOf(node) {
  return JSON.stringify(canonical(Object.fromEntries(Object.entries(node.config ?? {}).filter(([key]) => !key.startsWith("_")))));
}

/** What the answer to a question about the whole graph depends on besides the setting that holds a reference: which nodes there are, what they are called, what kind they are and what they
 * answer (an agent's own answer format). */
function worldOf(list) {
  return JSON.stringify(list.map((node) => [node.id, node.kind, node.name ?? "", canonical(node.config?.answer_format ?? null)]).sort((a, b) => (a[0] < b[0] ? -1 : 1)));
}

function listOf(nodes) {
  return [...(nodes instanceof Map ? nodes.values() : nodes)];
}

/**
 * The graph as it is when the check is asked for: a text that is the same for two graphs that make the same answer, and the settings of each node.
 * @param {Iterable<object>|Map<string, object>} nodes the nodes of the graph with their settings
 * @param {{id: string, reader: string, input_values: object}[]} [guards] the places of the guards of the graph that map the inputs of their actions (ADR-177): the check judges their
 *   references too (with the watched node as the one that holds them), so a change of them is a reason to ask again. A verdict is kept by the text of the reference, so one for a text a
 *   guard's place no longer holds is simply not asked for.
 * @returns {{signature: string, world: string, readers: Map<string, string>}} `signature` changes with anything a verdict depends on, so it says when a new question is worth asking
 */
export function snapshotOf(nodes, guards = []) {
  const list = listOf(nodes);
  const readers = new Map(list.map((node) => [node.id, settingsOf(node)]));
  const world = worldOf(list);
  const places = (guards ?? []).map((place) => [place.id, place.reader, canonical(place.input_values ?? {})]).sort((a, b) => (a[0] < b[0] ? -1 : 1));
  return { signature: JSON.stringify([world, [...readers].sort((a, b) => (a[0] < b[0] ? -1 : 1)), places]), world, readers };
}

/** The verdict of a reference that has more than one finding: what names no node first, then what does not fit. */
function weightOf(code) {
  const broken = BROKEN_CODES.indexOf(code);
  return broken >= 0 ? broken : BROKEN_CODES.length + UNFIT_CODES.indexOf(code);
}

/**
 * The answer of the check as a record.
 * @param {{world: string, readers: Map<string, string>}} snapshot the graph as it was when the check was asked for (`snapshotOf`)
 * @param {{code: string, node_id: string|null, reference?: {key: string, text: string, source_id: string|null, about: string}|null}[]} findings `findings` of the answer
 * @returns {{world: string, readers: Map<string, string>, said: Map<string, string>}} `said` is the code for each reference that the check judges, by the node that holds it and its text
 */
export function recordOf(snapshot, findings) {
  const said = new Map();
  for (const finding of findings ?? []) {
    const { reference, node_id: reader, code } = finding;
    if (!reference || reference.about !== "data" || !reader || ![...BROKEN_CODES, ...UNFIT_CODES].includes(code)) continue;
    const key = `${reader}\n${reference.text}`;
    if (!said.has(key) || weightOf(code) < weightOf(said.get(key))) said.set(key, code);
  }
  return { world: snapshot.world, readers: snapshot.readers, said };
}

/**
 * What the check says of a reference now, for the nodes as they are now.
 * @param {{world: string, readers: Map<string, string>, said: Map<string, string>}|null} record what `recordOf` made, or null when no answer has come
 * @param {Iterable<object>|Map<string, object>} nodes the nodes of the graph now
 * @returns {(reader: string, text: string) => {code: string}|undefined} the verdict of the reference `text` in the settings of the node `reader`, or nothing when the check says nothing of it or what it said is out of date
 */
export function verdictsFrom(record, nodes) {
  if (!record || !record.said.size) return () => undefined;
  const list = listOf(nodes);
  if (worldOf(list) !== record.world) return () => undefined; // a node came, went or was renamed, or an answer format changed: the answer was made for another graph
  const unchanged = new Set(list.filter((node) => record.readers.get(node.id) === settingsOf(node)).map((node) => node.id));
  return (reader, text) => {
    const code = unchanged.has(reader) ? record.said.get(`${reader}\n${text}`) : undefined;
    return code ? { code } : undefined;
  };
}
