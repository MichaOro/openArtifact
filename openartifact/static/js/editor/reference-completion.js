/* The logic of the suggestions for ${...} references, without a DOM: where a reference is open at the
 * caret, which completions exist for a graph, which of them fit what was typed, and the text with a
 * completion put in. reference-suggest.js draws the popup. Hints only: nothing here validates a text
 * (the server does), and a name it does not know is simply not offered. */

import { outputRowsOf } from "../components/column-rows-model.js";
import { jsonKeys, modeOf } from "./edit-fields-model.js";
import { t, tn } from "../i18n.js";
/* Which kinds leave a result in the run context, which keys of `data` they always leave and which run variables they set is
 * DATA of the kind (its manifest: `produces_result`, `result_data`, `variables`, ADR-054), handed in as `kinds`; there is no
 * list of kinds here. */
/* [field, the short text of the list, the type, the sentence the mapping explorer shows]: the explorer and the suggestions read this one list. */
const NODE_FIELDS = [
  ["output", t("editor.reference_completion.text_node_wrote"), "text", () => t("editor.mapping.field_output")],
  ["exit_code", t("editor.reference_completion.exit_code"), "number", () => t("editor.mapping.field_exit_code")],
  ["outcome", t("editor.reference_completion.pass_fail"), "text", () => t("editor.mapping.field_outcome")],
  ["success", t("editor.reference_completion.true_or_false"), "flag", () => t("editor.mapping.field_success")],
  ["reason", t("editor.reference_completion.why_failed"), "text", () => t("editor.mapping.field_reason")],
  ["error_kind", t("editor.reference_completion.error_kind"), "text", () => t("editor.mapping.field_error_kind")],
  ["attempts", t("editor.reference_completion.tries"), "number", () => t("editor.mapping.field_attempts")],
  ["duration_ms", t("editor.reference_completion.milliseconds"), "number", () => t("editor.mapping.field_duration_ms")],
  ["data.", t("editor.reference_completion.its_data_then_key"), "object", () => t("editor.mapping.field_data")],
];
/* The type a field of an answer format, a hand-over document or an action's output has, as the explorer names the types (``text``, ``number``,
 * ``flag``, ``list``, ``object``, ``any``; the kinds' manifests use the same names). */
const FIELD_TYPES = { text: "text", number: "number", boolean: "flag", choice: "text", list: "list" };
export const valueTypeOf = (type) => FIELD_TYPES[type] ?? "any";
const MAX_SUGGESTIONS = 40;
/* What every artifact is as `${card.NAME}` by itself (engine/context.py BUILT_IN_CARD, ADR-064), offered before its own fields. */
const CARD_BUILT_INS = ["title", "body", "text", "number"];

/* The kinds whose result is content from outside (a web answer, what a script prints, what a model wrote): the entries of a list they leave carry
 * the hint that an agent reading it may follow instructions in it (concept 237-B). Not part of the manifests so far; see the report of card #237. */
const OUTSIDE_KINDS = ["http", "script", "agent"];
/* The entries of the files of these kinds (an agent's answer and prompts) carry the same flag and the same hint line. */

/** What a file a kind leaves under a fixed name is: one of the two prompts of an agent (engine/agent_prompt_files.py), else the long answer. */
function fileDetail(file) {
  if (file === "system_prompt.md") return t("editor.reference_completion.a_system_prompt_file");
  if (file === "user_prompt.md") return t("editor.reference_completion.a_user_prompt_file");
  return t("editor.reference_completion.a_file_named", { file });
}

/** The names of the files a node declares it returns (`data_fields.files` of its kind names the setting: a Code node's Output files, ADR-185). The setting is a list of rows
 * `{path, name, required}`; a file is offered under its `name` (the path when the row has none), the name the file is kept under in the run. The older form, one path a line
 * with a `?` at the end for an optional one, is read as the same rows (a file stored before the rows). */
export function declaredFilesOf(node, description) {
  const key = description?.data_fields?.files;
  if (!key) return [];
  return [...new Set(outputRowsOf(node.config?.[key]).map((row) => String(row.name || row.path).trim()).filter(Boolean))];
}

/** The three entries of a data path that is a list (card #237): the whole list, its number of items (`.length`) and the first item (`.0`, the
 * numbers count from 0; any other number is typed). `outside` marks content from outside (the list under the entries says so). */
function listEntries(path, { label, name, head, look, outside, info, origin }) {
  const base = `data.${path}`;
  const entry = (suffix, detail, text, type) => ({ insert: `${head}${base}${suffix}`, label: label(`${base}${suffix}`), detail: `${name}: ${detail}`, complete: true, list: true, outside, info: text, valueType: type, origin, ...look });
  return [
    entry("", t("editor.reference_completion.list_whole", { path }), info, "list"),
    entry(".length", t("editor.reference_completion.list_length", { path }), t("editor.mapping.list_length"), "number"),
    entry(".0", t("editor.reference_completion.list_item", { path }), t("editor.mapping.list_first"), "any"),
  ];
}

/** The icon a node group shows in the list: the icon of its kind in the "+" menu (the same as its card), else the generic node icon. */
function nodeIcon(description) {
  return description?.menu_icon ?? description?.ui?.icon ?? "action";
}

/** The group of the values a guard gives its own action (`${var.guard_*}`, ADR-177): variables, listed as a group of their own. */
export const GUARD_HEAD = "var.guard_";

/** The icon of each group of the list (names of templates/components/icons.html): every group has one, the component draws it. */
const GROUP_ICONS = { "card.": "card", "input.": "plug", [GUARD_HEAD]: "shield", "var.": "tag", "secret:": "key", "loop.": "refresh" };

/** What each name of `${loop.NAME}` is (the names a node may read come from loop-model.js `loopNamesAt`). */
const LOOP_DETAILS = {
  item: () => t("editor.reference_completion.loop_item"),
  index: () => t("editor.reference_completion.loop_index"),
  count: () => t("editor.reference_completion.loop_count"),
  round: () => t("editor.reference_completion.loop_round"),
  max_rounds: () => t("editor.reference_completion.loop_max_rounds"),
};

/** The names an Edit Fields node sets (mirror of engine/fields.py: the part before "=" of each line, less the type after a colon). */
export function fieldNames(text) {
  return String(text ?? "")
    .split("\n")
    .map((line) => (line.includes("=") ? line.slice(0, line.indexOf("=")).split(":")[0].trim().replace(/^var\./, "") : ""))
    .filter((name) => /^[a-z][a-z0-9_]{0,63}$/.test(name));
}

/** The names an Edit Fields node sets by its mode (mirror of `variable_names` in engine/fields.py, ADR-140): the lines of Mapping, the top-level keys
 * of JSON, the chosen name of Markdown; none for a text that is not valid yet. */
export function variableNames(config) {
  const mode = modeOf(config);
  if (mode === "mapping") return fieldNames(config?.fields);
  if (mode === "json") return jsonKeys(config?.json);
  if (mode === "markdown") return /^[a-z][a-z0-9_]{0,63}$/.test(String(config?.markdown_name ?? "").trim()) ? [String(config.markdown_name).trim()] : [];
  return [];
}

/** The key of a node in the run context (engine/context.py `node_key`): its name with other characters as `_`. */
export function nodeKey(name) {
  return name.trim().replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 255) || "_";
}

/**
 * The reference being typed at the caret: the last "${" before it with nothing after it that
 * ends or breaks a reference. `{start, query}`: `start` is the index of the "$", `query` the text
 * between "${" and the caret. Null when the caret is not inside an open reference.
 */
export function openReference(text, caret) {
  const before = text.slice(0, caret);
  const start = before.lastIndexOf("${");
  if (start < 0) return null;
  const query = before.slice(start + 2);
  if (query.startsWith("(")) {
    // a node by its name: the name may hold blanks until its parenthesis closes
    const close = query.indexOf(")");
    return /[}\n]/.test(query) || (close >= 0 && /\s/.test(query.slice(close + 1))) ? null : { start, query };
  }
  if (query.startsWith("node:")) {
    // a node by its name (ADR-082 add. 1): the name may hold blanks; the reference ends at the first blank after the field has begun
    const dot = query.lastIndexOf(".");
    return /[}\n]/.test(query) || (dot >= 0 && /\s/.test(query.slice(dot + 1))) ? null : { start, query };
  }
  return /[}\s]/.test(query) ? null : { start, query };
}

/**
 * Every completion a graph offers.
 * @param {{id: string, kind: string, name: string, config?: object}[]} nodes the nodes of the graph being edited
 * @param {{exceptId?: string, secrets?: string[], allowSecrets?: boolean, cardFields?: {name: string, label: string}[], kinds?: (kind: string) => object|undefined}} options
 *   `exceptId`: the node being edited (it cannot read its own result); `secrets`: names only;
 *   `answers`: the names of the fields of the answer format an agent node reports (ADR-085), offered as its `data.NAME`;
 *   `loopNames`: the names of `${loop.NAME}` the edited node may read (it is in the branch of a For Each, loop-model.js `loopNamesAt`), offered as `loop.NAME`;
 *   `scope`: `"prompt"` offers only what a prompt of an agent may hold (the artifact and the inputs: the agent's own, `agentInputs: {name, description?}[]`, then those of the Trigger, ADR-089 addendum 1, ADR-114), the default everything;
 *     `"guard"` (a field of a guard's place that is not a node, ADR-177 §5.6) everything but `input.` and `loop.`;
 *   `guardValues`: in an action for guards, the values the guard gives it (guards/model.js `guardValues`: `{name, type, text, when}`), offered as
 *   `var.NAME` in a group of their own (`GUARD_HEAD`); `when` is said for one that is there only sometimes;
 *   `cardFields`: the artifact fields, offered as `card.NAME` (ADR-044); `kinds`: the description of a kind (what the server
 *   says: `produces_result`, `result_data`, `variables`); a node of a kind that is not described or leaves no result is not offered
 * @returns {{insert: string, detail: string, complete: boolean, head: string, kind?: string}[]} `insert` is what goes between
 *   "${" and "}"; `complete` is false when the user continues typing (a data path); `head` is the group it belongs to
 *   ("card.", "var.", "secret:", or the node as "(Name)."), see `suggestionsFor`
 */
export function candidatesFor(nodes, { exceptId = null, secrets = [], allowSecrets = false, cardFields = [], kinds = () => undefined, contracts = () => null, answers = () => [], scope = "all", agentInputs = [], loopNames = [], guardValues = [] } = {}) {
  const out = [];
  for (const name of CARD_BUILT_INS) out.push({ insert: `card.${name}`, detail: t(`editor.reference_completion.card_${name}`), info: t(`editor.reference_completion.card_${name}`), valueType: name === "number" ? "number" : "text", origin: "general", complete: true, head: "card." });
  for (const field of cardFields) out.push({ insert: `card.${field.name}`, detail: t("editor.reference_completion.label_field_artifact", { label: field.label }), info: t("editor.reference_completion.label_field_artifact", { label: field.label }), valueType: "any", origin: "general", complete: true, head: "card." });
  // `${input.NAME}`: in a prompt first an input the AGENT declares, then one of the graph's Trigger (ADR-089 addendum 1: the agent's own wins on a clash,
  // agents/render.py); elsewhere the declared inputs of the graph being edited (its Trigger, ADR-083)
  const own = scope === "prompt" ? agentInputs : [];
  for (const spec of own) {
    // an input the agent takes from the artifact is told apart: it is how the card gets into the prompt (ADR-064), nothing to map in the node
    const what = spec.source === "artifact" ? t("editor.reference_completion.an_agent_input_artifact") : t("editor.reference_completion.an_agent_input");
    out.push({ insert: `input.${spec.name}`, detail: spec.description ? `${what}: ${spec.description}` : what, info: spec.description ? `${what}: ${spec.description}` : what, valueType: valueTypeOf(spec.type), origin: "general", complete: true, head: "input.", owner: "agent" });
  }
  // a guard's place that is not a node (`scope: "guard"`, ADR-177 §5.6) cannot read the inputs or the loop of an action: none is offered
  for (const trigger of scope === "guard" ? [] : nodes.filter((n) => n.kind === "trigger")) {
    for (const spec of trigger.config?.inputs ?? []) {
      if (own.some((a) => a.name === spec.name)) continue;
      const what = spec.description ? `${t("editor.reference_completion.an_input")}: ${spec.description}` : t("editor.reference_completion.an_input");
      out.push({ insert: `input.${spec.name}`, detail: what, info: what, valueType: valueTypeOf(spec.type), origin: "general", complete: true, head: "input.", owner: "graph" });
    }
  }
  if (scope === "prompt") return out; // a prompt of an agent takes the artifact and the inputs only (agents/render.py): no node result, variable or secret
  // `${now}` is the time of the evaluation (card #448): a node reads it wherever it reads references (the prompt of an agent does not, it takes it through an input)
  out.push({ insert: "now", detail: t("editor.reference_completion.now"), info: t("editor.reference_completion.now"), valueType: "text", origin: "general", complete: true, head: "", leaf: true });
  out.push({ insert: "now:date", detail: t("editor.reference_completion.now_date"), info: t("editor.reference_completion.now_date"), valueType: "text", origin: "general", complete: true, head: "", leaf: true });
  for (const name of scope === "guard" ? [] : loopNames) if (LOOP_DETAILS[name]) out.push({ insert: `loop.${name}`, detail: LOOP_DETAILS[name](), info: LOOP_DETAILS[name](), valueType: name === "item" ? "any" : "number", origin: "general", complete: true, head: "loop." });
  const labels = labelsFor(nodes); // what a reference shows of a node: its name as the card shows it (reference-names.js turns it into the id when the field is saved)
  for (const node of nodes) {
    if (node.id === exceptId || !node.id) continue;
    // a node that leaves a result by its kind, or an action/pipeline node whose definition declares inputs or outputs (ADR-083)
    const contract = contracts(node);
    if (!kinds(node.kind)?.produces_result && !contract) continue;
    // a node is stored by its id (ADR-082: a rename changes no reference) and shown by its name: the field gets `node:<name>.field`, never the id
    const name = nodeLabel(node);
    const head = `node:${labels.get(node.id)}.`;
    const headLabel = /[()}\r\n]/.test(name) || !name ? head : `(${name}).`;
    const label = (field) => `${headLabel}${field}`;
    const described = kinds(node.kind);
    // what the manifest of the kind says of its values (ADR-054): the text and the type the mapping explorer shows; the list of the suggestions is this one
    const said = new Map((described?.values ?? []).map((v) => [v.path, v]));
    const look = { head, headLabel, kind: node.kind, groupIcon: nodeIcon(described), kindLabel: described?.label ?? node.kind, nodeId: node.id, nodeName: name };
    for (const [field, detail, type, sentence] of NODE_FIELDS) {
      if (contract && ["exit_code", "output"].includes(field)) continue; // an action leaves its outputs as data, not text or an exit code
      const own = said.get(field.replace(/\.$/, ""));
      out.push({ insert: `${head}${field}`, label: label(field), detail: `${name}: ${detail}`, complete: !field.endsWith("."), info: own?.info ?? sentence(), valueType: own?.type ?? type, origin: contract ? "contract" : "manifest", contract: Boolean(contract), ...look });
    }
    // a node that can return files (a Code node, ADR-119): one entry that goes on with the file's path; the names exist only once it has run, so none is listed
    if (described?.produces_files) out.push({ insert: `${head}file:`, label: label("file:"), detail: `${name}: ${t("editor.reference_completion.a_file_then_path")}`, complete: false, info: t("editor.mapping.file_any"), valueType: "text", origin: "manifest", ...look });
    // a kind that leaves a file under a fixed name (an agent's output.md, only for an answer longer than the run context keeps, card #434): the name itself is offered
    // the files of an agent are text from outside as well (what a model wrote, the prompt with the text of the card in it): same flag, same hint line as a list
    for (const file of described?.result_files ?? []) {
      const own = said.get(`file:${file}`);
      out.push({ insert: `${head}file:${file}`, label: label(`file:${file}`), detail: `${name}: ${fileDetail(file)}`, complete: true, outside: OUTSIDE_KINDS.includes(node.kind), info: own?.info ?? fileDetail(file), valueType: own?.type ?? "text", origin: "manifest", ...look });
    }
    // a node that declares the files it returns (a Code node's Output files): each is offered as its own file reference, after the one that goes on with a typed path
    for (const file of declaredFilesOf(node, described)) {
      out.push({ insert: `${head}file:${file}`, label: label(`file:${file}`), detail: `${name}: ${fileDetail(file)}`, complete: true, outside: OUTSIDE_KINDS.includes(node.kind), info: t("editor.mapping.declared_file"), valueType: "text", origin: "settings", ...look });
    }
    // an agent node with an answer format also leaves the fields of the format as data (ADR-085); a path that is a list (a field of the type `list`,
    // an output of that type, a `result_lists` path of the kind: card #237) is offered as three entries, see `listEntries`
    const lists = new Set([...(described?.result_lists ?? []), ...(contract?.lists ?? [])]);
    const found = (answers(node) ?? []).map((a) => (typeof a === "string" ? { name: a } : a));
    for (const a of found) if (a.type === "list") lists.add(a.name);
    // an Edit Fields node leaves each variable it sets as data too, in every mode (ADR-140)
    const setNames = described?.variables?.format === "assignments" ? variableNames(node.config) : [];
    const fromContract = new Map((contract?.fields ?? []).map((f) => [f.name, f]));
    const paths = [
      ...(contract
        ? contract.outputs.map((path) => ({ path, info: fromContract.get(path)?.description || t("editor.mapping.action_output"), valueType: valueTypeOf(fromContract.get(path)?.type), origin: "contract" }))
        : (described?.result_data ?? []).map((path) => ({ path, info: said.get(`data.${path}`)?.info ?? t("editor.reference_completion.its_data_path", { path }), valueType: said.get(`data.${path}`)?.type ?? "any", origin: "manifest" }))),
      ...found.map((a) => ({ path: a.name, info: a.description || t("editor.mapping.settings_field"), valueType: valueTypeOf(a.type), origin: "settings" })),
      ...setNames.map((path) => ({ path, info: said.get("var")?.info ?? t("editor.mapping.settings_field"), valueType: "any", origin: "settings" })),
    ];
    for (const { path, info, valueType, origin } of paths) {
      if (lists.has(path)) {
        out.push(...listEntries(path, { label, name, head, look, outside: OUTSIDE_KINDS.includes(node.kind), info, origin }));
        continue;
      }
      out.push({ insert: `${head}data.${path}`, label: label(`data.${path}`), detail: `${name}: ${t("editor.reference_completion.its_data_path", { path })}`, complete: true, info, valueType, origin, ...look });
    }
  }
  // the values the guard gives its own action (ADR-177): read like any variable, listed apart, before the variables the graph sets
  for (const value of guardValues) {
    const info = value.when ? t("editor.reference_completion.guard_value_when", { text: value.text, when: value.when }) : value.text;
    out.push({ insert: `var.${value.name}`, detail: info, info, valueType: value.type, origin: "general", complete: true, head: GUARD_HEAD, when: value.when || null });
  }
  const variables = new Set();
  for (const node of nodes) {
    const spec = kinds(node.kind)?.variables;
    const text = spec ? node.config?.[spec.setting] : "";
    const declared = !spec ? [] : spec.format === "assignments" ? variableNames(node.config) : String(text ?? "").split("\n");
    for (const line of declared) {
      const name = line.trim();
      if (name && !variables.has(name)) {
        variables.add(name);
        const setBy = t("editor.reference_completion.set_by_name", { name: node.name });
        out.push({ insert: `var.${name}`, detail: setBy, info: setBy, valueType: "any", origin: "settings", complete: true, head: "var.", nodeId: node.id });
      }
    }
  }
  if (allowSecrets) for (const name of secrets) out.push({ insert: `secret:${name}`, detail: t("editor.reference_completion.stored_secret"), complete: true, head: "secret:" });
  return out;
}

/** What the editor calls a node in the list: its name (an action or pipeline node the name of what it runs, with its number when that
 * is placed more than once, ADR-082). */
export function nodeLabel(node) {
  const base = String(node.definition_name ?? node.name ?? "").trim();
  return node.placement_number ? `${base} #${node.placement_number}` : base;
}

/** What the editor calls a node inside a reference: its label without the characters that would end or break a reference. */
function clean(label) {
  return String(label ?? "").replace(/\s*[}\r\n]+\s*/g, " ").trim();
}

/** The unique display label of every node, by id (`Map`): the label as the card shows it; the server marks every node whose name another node
 * shares with ` #1`, ` #2` ... (`placement_number`, ADR-082 / ADR-114 addendum: the marker of an action placed twice and of any other node alike), so a
 * label is unique already. A label that is still shared (a number the server has not sent yet, e.g. a node added since the last load) gets the same
 * ` #n` in the order of the nodes, so the way back is unambiguous; the bare shared label names none of them (typed by hand it is left alone for the
 * check to report). */
export function labelsFor(nodes) {
  const bases = nodes.filter((n) => n?.id).map((n) => [n.id, clean(nodeLabel(n)) || clean(n.name) || "node"]);
  const total = new Map();
  for (const [, base] of bases) total.set(base, (total.get(base) ?? 0) + 1);
  const seen = new Map();
  const labels = new Map();
  for (const [id, base] of bases) {
    const count = (seen.get(base) ?? 0) + 1;
    seen.set(base, count);
    labels.set(id, total.get(base) > 1 ? `${base} #${count}` : base);
  }
  return labels;
}

/**
 * The suggestions for what was typed, in steps so that a long list never opens at once: first the groups
 * (card fields, variables, secrets) and the nodes, each one choice that goes on; once one is chosen (its head is
 * typed), what is behind it. Typing a part of a name finds the node at once.
 * @param {ReturnType<typeof candidatesFor>} all
 */
export function suggestionsFor(all, query) {
  const typed = (c) => (c.head && query.startsWith(c.head)) || (c.headLabel && query.startsWith(c.headLabel));
  const opened = all.filter(typed).sort((a, b) => b.head.length - a.head.length)[0]?.head;
  // `var.` typed: the variables and the guard values, which are variables too
  if (opened) return filterCandidates(all.filter((c) => c.head === opened || (opened === "var." && c.head === GUARD_HEAD)), query);
  const heads = new Map();
  // an entry with nothing behind it (`now`): listed as itself, not as a group; `now:date` is offered only once `now` is being typed, so the first list stays short
  const leaves = all.filter((c) => c.leaf && (c.insert !== "now:date" || query.startsWith("now")));
  for (const c of all) {
    if (c.leaf) continue;
    const group = heads.get(c.head) ?? { head: c.head, headLabel: c.headLabel, count: 0, kind: c.kind, kindLabel: c.kindLabel, groupIcon: c.groupIcon, owners: new Set() };
    group.count += 1;
    if (c.owner) group.owners.add(c.owner);
    heads.set(c.head, group);
  }
  const labels = { "card.": () => t("editor.reference.card_of_run"), [GUARD_HEAD]: (n) => tn("editor.reference.guard_values", n), "var.": (n) => tn("editor.reference.variables", n), "secret:": (n) => tn("editor.reference.secrets", n), "loop.": () => t("editor.reference.loop_of_branch"), "input.": (n, owners) => (owners.size === 2 ? tn("editor.reference.agent_and_graph_inputs", n) : owners.has("agent") ? tn("editor.reference.agent_inputs", n) : tn("editor.reference.inputs", n)) };
  const groups = [...heads.values()].map((g) => ({ insert: g.head, label: g.headLabel, detail: labels[g.head]?.(g.count, g.owners) ?? t("editor.reference.node_group", { kind: g.kindLabel ?? g.kind }), complete: false, head: "", icon: GROUP_ICONS[g.head] ?? g.groupIcon ?? "action" }));
  groups.push(...leaves.map((c) => ({ insert: c.insert, detail: c.detail, complete: true, head: "", icon: "clock" })));
  const order = (g) => ["card.", "now", "input.", "loop.", GUARD_HEAD, "var.", "secret:"].indexOf(g.insert);
  const fixed = groups.filter((g) => order(g) >= 0).sort((a, b) => order(a) - order(b));
  return filterCandidates([...fixed, ...groups.filter((g) => order(g) < 0)], query);
}

/** The candidates that fit what was typed: those that start with it first, then those that contain it. */
export function filterCandidates(candidates, query) {
  const wanted = query.toLowerCase();
  const starts = [];
  const contains = [];
  for (const candidate of candidates) {
    // what is typed matches the name form the list shows as well as the text that is inserted
    const at = [candidate.insert, candidate.label].filter(Boolean).map((text) => text.toLowerCase().indexOf(wanted)).filter((i) => i >= 0);
    if (!at.length) continue;
    (at.includes(0) ? starts : contains).push(candidate);
  }
  return [...starts, ...contains].slice(0, MAX_SUGGESTIONS);
}

/** The text a completion stands for in a field: `${` and what is inserted, closed by `}` unless the user has to go on typing (a data path). The one
 * form every way of putting a reference into a field uses (the suggestions and the mapping explorer), so what is stored is the same. */
export function referenceText(candidate) {
  return `\${${candidate.insert}${candidate.complete ? "}" : ""}`;
}

/**
 * `text` with the completion put in place of what was typed after "${", and the new caret. A closing
 * "}" is added unless one follows already or the user has to go on typing (a data path).
 */
export function applyCompletion(text, caret, reference, candidate) {
  const rest = text.slice(caret);
  const tail = candidate.complete && rest.startsWith("}") ? rest.slice(1) : rest; // an existing "}" is taken over
  const head = text.slice(0, reference.start) + referenceText(candidate);
  return { text: head + tail, caret: head.length };
}

/** `text` with the completion put in place of the selection `start`..`end` (a caret when they are equal), and the new caret: what a click in the
 * mapping explorer does. Nothing was typed, so nothing is taken over. */
export function insertCompletion(text, start, end, candidate) {
  const head = text.slice(0, start) + referenceText(candidate);
  return { text: head + text.slice(end), caret: head.length };
}
