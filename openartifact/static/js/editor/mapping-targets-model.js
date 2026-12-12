/* Where a mapping can go in a node, without a DOM (ADR-160, ADR-161): the places of a node that take a reference, derived from what the server says of its settings. A mapping is a reference
 * in the text of a setting (`${node:ID.output}`), so a place is a setting whose text takes references, or a part of one; the picker of the Mapping tab lists the places of the node a value is
 * dragged to.
 *
 * What counts is decided by the type of the setting and its `references` flag, not by the name of a kind (ADR-079 addendum 1):
 *   - `text` and `lines` with `references` of `context` or `all` are places, when the setting is shown for the node (`shown_when`, as in the node window). The place is the whole text.
 *   - the settings that hold one `name = value` row for each thing they take (`ROW_SETTINGS`: the inputs of an agent, the fields of Edit Fields, the input files of a Code node) have a
 *     place for each row: the inputs the agent declares, the rows the text has and a new one (Edit Fields), a new line (files, which take a file only).
 *   - a `mapping` setting (the `input_values` of an action or pipeline node) has a place for each input the definition of the node declares (the version that runs), the text stored under the name
 *     of the input; a node with no definition, or one that declares no input, has none and says so (`inputs`);
 *   - a `rules` setting (the Switch) has the same places for the conditions of each rule, named by the rule and the condition within it;
 *   - a `conditions` setting has a place for the left and the right value of each condition (the right one only where the operator compares with something), a `changes` setting for the
 *     value of each row that takes one, a `fields` setting with a `value` (the Output of an action) for the value of each field and for a new field.
 *   - `references: "prompt"` (the prompts of an agent) is no place: a prompt takes the artifact and the inputs only, a node's value reaches an agent through its inputs.
 *   - `code` is no place: a reference appended to a query or a JSON text may break it (Edit Fields in JSON mode is one of them).
 *   - every other type (a select, a number, a switch, a credential ...) takes no reference.
 * A setting that takes its value from another definition (`inherits`) and has none of its own is listed but cannot take a reference: appending to the text that shows would overwrite it.
 * A setting of rows that has no row to map into yet (an agent that declares no input, an Artifact node without a change) is listed in `elsewhere`: the node window adds the row.
 * After the settings, a guard attached to the node (a node of an action, a stage or an action card of a pipeline) whose action declares inputs has a place for each of them (ADR-177 P7): the
 * text stored under the input's name in the mapping of the attachment, key `guard:<attachment id>`, grouped as "Guard "G"" with the shield (`guard`). It is written through the place's own route.
 *
 * Nothing here writes: mapping-text-model.js `insertIntoPlace` makes the new value of a setting from a place. */
import { t } from "../i18n.js";
import { conditionsOf } from "./conditions-model.js";
import { rowsOf, textAt } from "./mapping-text-model.js";
import { isShown } from "./settings-plan.js";

/** The settings that hold one `name = value` row for each thing they take, by the key of the setting (the description of a setting does not say that it holds rows), and how a row of each
 * is written: `input` the inputs of an agent, `field` the fields of Edit Fields, `file` the input files of a Code node. A reference appended to the end of such a text would land in the last
 * row, which is not what the user means. */
export const ROW_SETTINGS = new Map([
  ["inputs", "input"],
  ["fields", "field"],
  ["input_files", "file"],
]);

/** Why a node has no place (the picker and the message of a drop say it in words): `rows` the settings that take references hold rows and have none to map into yet, `inputs` the node takes the values
 * of the inputs of what it runs (a setting of the type `mapping`) and there is no definition or it declares no input, `prompt` it takes only prompts, `code` its only text is code, `inherited` its texts
 * are the definition's until the node sets one, `none` nothing in its settings takes a reference. */
export const REASONS = ["rows", "inputs", "prompt", "code", "inherited", "none"];

const TEXT_TYPES = ["text", "lines"];
const TAKES = ["context", "all"];

/** The longest text the window of an action or pipeline node takes for an input (the field of `MappingControl`). */
const INPUT_CHARS = 100_000; // the value mapped to an input is a content text (ADR-142, `field_schema.MAX_EXTRA_CHARS`)

/** What a setting holds for the node now: its stored value, else the default of the setting (what applies when nothing is stored). */
function valueOf(node, setting) {
  const stored = node.config?.[setting.key];
  return stored ?? setting.default ?? null;
}

const stateOf = (text) => (typeof text === "string" && text.trim() !== "" ? "text" : "empty");

/**
 * The places of a node.
 * @param {{config?: object}} node the node (its `config` holds the stored values)
 * @param {object[]} settings the settings of its kind as the server describes them (`type`, `references`, `shown_when`, `max_length`, `names`, `inherits`, `section`, and for the lists `value_types`, `limits`, `changes`, `max_fields`, `field_limits`)
 * @param {{rows?: Map<string, string>, agentInputs?: {name: string, description?: string, source?: string, type?: string}[], inputs?: {name: string, description?: string}[], guards?: object[]}} [options] `rows` the
 *   settings that hold rows (`ROW_SETTINGS`); `agentInputs` the inputs the agent of an agent node declares (its published version); `inputs` the inputs the definition an action or pipeline node
 *   runs declares (the version that runs); `guards` the places of the guards attached to the node that take inputs (`{id, guard, scopeType, inputs, input_values}`, guards/model.js `inputPlacesOf`)
 * @returns {{places: object[], elsewhere: {key: string, label: string}[], reason: string|null}} `places` in the order of the settings, each
 *   `{id, key, kind, label, group, words, section, level, multiline, maxLength, names, help, text, state, value, disabled, accepts}` and, by kind, `path` (inside the stored value), `dialect`,
 *   `rowName`, `create`; `kind` is `text` (the whole text), `row`, `new_row`, `files`, `path` or `new_field` (see `insertIntoPlace`); `disabled` is null or why the place takes nothing now;
 *   `elsewhere` the settings that take references and offer no place now; `reason` null when there is a place that can take a reference now, else one of `REASONS`
 */
export function placesOf(node, settings = [], { rows = ROW_SETTINGS, agentInputs = [], inputs = [], guards = [] } = {}) {
  const places = [];
  const elsewhere = [];
  let prompt = false;
  let bare = false;
  let code = false;
  for (const setting of settings) {
    if (setting.stored_in !== "config" || !isShown(settings, node, setting)) continue;
    const takes = TAKES.includes(setting.references);
    if (setting.references === "prompt") {
      prompt = true;
      continue;
    }
    let found = null;
    if (setting.type === "code") code ||= takes;
    else if (setting.type === "conditions") found = conditionPlaces(node, setting);
    else if (setting.type === "rules") found = rulePlaces(node, setting);
    else if (setting.type === "changes" && takes) found = changePlaces(node, setting);
    else if (setting.type === "fields" && setting.field_extra === "value") found = outputPlaces(node, setting);
    else if (setting.type === "mapping") {
      found = inputPlaces(node, setting, inputs);
      bare ||= !found.length; // the inputs of an action or pipeline node: nothing declared, so nothing to map into and nothing to add in the window either
      found = found.length ? found : null;
    }
    else if (TEXT_TYPES.includes(setting.type) && takes && rows.has(setting.key)) found = rowPlaces(node, setting, rows.get(setting.key), agentInputs);
    else if (TEXT_TYPES.includes(setting.type) && takes) places.push(placeOf(node, setting));
    if (found) places.push(...found);
    if (found && !found.length) elsewhere.push({ key: setting.key, label: setting.label });
  }
  for (const place of guards ?? []) places.push(...guardPlaces(place));
  const usable = places.some((place) => !place.disabled);
  const reason = usable ? null : places.length ? "inherited" : elsewhere.length ? "rows" : bare ? "inputs" : prompt ? "prompt" : code ? "code" : "none";
  return { places, elsewhere, reason };
}

/** What every place has, whatever part of a setting it is. */
function base(setting, value, extra) {
  return {
    key: setting.key,
    kind: "text",
    group: null,
    section: setting.section ?? "definition",
    level: setting.level ?? "core",
    multiline: false,
    maxLength: setting.max_length ?? null,
    names: null,
    help: "",
    state: "empty",
    value,
    disabled: null,
    accepts: null,
    ...extra,
  };
}

function placeOf(node, setting) {
  const value = valueOf(node, setting) ?? "";
  const stored = node.config?.[setting.key];
  const readable = typeof value === "string";
  const inherited = Boolean(setting.inherits) && (stored === undefined || stored === null);
  return base(setting, value, {
    id: setting.key,
    label: setting.label,
    words: setting.label,
    multiline: setting.type === "lines",
    names: setting.names ?? null,
    help: setting.help ?? "",
    text: readable ? value : "",
    state: stateOf(value),
    disabled: !readable ? "not_text" : inherited ? "inherited" : null,
  });
}

/** A place that is a part of a setting: a row, a condition, a field. */
function partOf(setting, value, { id, label, kind, ...extra }) {
  return base(setting, value, { id: `${setting.key}#${id}`, kind, label, group: setting.label, words: `${setting.label}: ${label}`, text: "", ...extra });
}

// ── rows of name = value ───────────────────────────────────────────────

const isArtifactInput = (input) => input?.source === "artifact" || input?.type === "artifact";

function rowPlaces(node, setting, dialect, agentInputs) {
  const value = valueOf(node, setting) ?? "";
  const readable = typeof value === "string";
  const disabled = readable ? null : "not_text";
  const own = { dialect, multiline: false, disabled };
  if (dialect === "file") {
    // one reference to one file on a line: a line is added, an existing one is not appended to; only a file fits
    return [base(setting, value, { id: `${setting.key}#+`, key: setting.key, kind: "files", label: setting.label, words: setting.label, group: setting.label, ...own, multiline: true, text: readable ? value : "", state: stateOf(value), accepts: "file", help: setting.help ?? "" })];
  }
  const rows = rowsOf(value, dialect);
  const found = [];
  if (dialect === "input") {
    for (const input of agentInputs) {
      if (!input?.name || isArtifactInput(input)) continue; // the artifact input is how the card gets into the prompt: nothing to map
      const row = rows.find((each) => each.name === input.name);
      found.push(partOf(setting, value, { ...own, id: input.name, kind: "row", rowName: input.name, label: input.name, help: input.description ?? "", text: row?.value ?? "", state: stateOf(row?.value) }));
    }
    return found;
  }
  for (const row of rows) found.push(partOf(setting, value, { ...own, id: row.name, kind: "row", rowName: row.name, label: row.name, help: row.type ?? "", text: row.value, state: stateOf(row.value) }));
  found.push(partOf(setting, value, { ...own, id: "+", kind: "new_row", label: setting.label, words: setting.label, create: { max: 64 } }));
  return found;
}

// ── the inputs of an action or pipeline node ───────────────────────────

/** One place for each declared input: the text stored under its name in the object `input_values` (the server leaves out an input that has no text, so a name that is not there is an empty place). */
function inputPlaces(node, setting, inputs) {
  const stored = valueOf(node, setting) ?? {};
  const object = stored !== null && typeof stored === "object" && !Array.isArray(stored);
  const seen = new Set();
  const found = [];
  for (const input of inputs) {
    if (typeof input?.name !== "string" || !input.name || seen.has(input.name)) continue;
    seen.add(input.name);
    const has = object && input.name in stored;
    const text = has ? stored[input.name] : "";
    const readable = typeof text === "string";
    found.push(partOf(setting, stored, { id: input.name, kind: "path", path: [input.name], label: input.name, help: input.description ?? "", maxLength: INPUT_CHARS, text: readable ? text : "", state: stateOf(text), disabled: !object || !readable ? "not_text" : null }));
  }
  return found;
}

// ── the inputs of the action of a guard attached to the node (ADR-177 P7) ──

/** One place for each input the action of the guard declares, like the inputs of an action node: the text stored under its name in the attachment's mapping (`input_values`, only the filled
 * names are stored). `referenceScope` is what the place may read (ADR-177 §5.6): `all` on a node of an action, `guard` elsewhere (no `input.`, no `loop.`). */
function guardPlaces({ id, guard, scopeType, inputs = [], input_values: stored = {} }) {
  const object = stored !== null && typeof stored === "object" && !Array.isArray(stored);
  const group = t("editor.mapping_create.guard_group", { guard });
  const setting = { key: `guard:${id}`, label: group };
  const seen = new Set();
  const found = [];
  for (const input of inputs) {
    if (typeof input?.name !== "string" || !input.name || seen.has(input.name)) continue;
    seen.add(input.name);
    const text = object && input.name in stored ? stored[input.name] : "";
    const readable = typeof text === "string";
    const label = t("editor.mapping_create.guard_input", { input: input.name });
    found.push(
      base(setting, object ? stored : {}, {
        id: `guard:${id}#${input.name}`,
        kind: "path",
        path: [input.name],
        label,
        group,
        words: `${group}: ${label}`,
        help: input.description ?? "",
        maxLength: INPUT_CHARS,
        text: readable ? text : "",
        state: stateOf(text),
        disabled: object && readable ? null : "not_text",
        guard: { attachmentId: id, name: guard, input: input.name },
        referenceScope: scopeType === "node" ? "all" : "guard",
      }),
    );
  }
  return found;
}

// ── conditions, changes, the fields of an Output ────────────────────────

function conditionPlaces(node, setting) {
  const tree = valueOf(node, setting);
  const found = [];
  const walk = (item, path) => {
    if (item?.type === "group" && Array.isArray(item.items)) item.items.forEach((inner, at) => walk(inner, [...path, "items", at]));
    else if (item?.type === "condition") found.push({ item, path });
  };
  walk(tree, []);
  const unary = (condition) => Boolean(setting.value_types?.[condition.value_type]?.find((operator) => operator.name === condition.operator)?.unary);
  const order = new Map(conditionsOf(tree).map((condition, at) => [condition, at + 1]));
  return found.flatMap(({ item, path }) =>
    ["left", "right"].map((side) => {
      const text = textAt(tree, [...path, side]);
      return partOf(setting, tree, {
        id: [...path, side].join("."),
        kind: "path",
        path: [...path, side],
        label: t(`editor.mapping_create.condition_${side}`, { n: order.get(item) }),
        maxLength: setting.limits?.max_value_length ?? null,
        text: text ?? "",
        state: stateOf(text),
        disabled: text === undefined ? "not_text" : side === "right" && unary(item) ? "unary" : null,
      });
    }),
  );
}

/** The places of the conditions of every rule of a Switch: the path leads through the list (`[rule, "conditions", "items", at, "left"]`), so what is written back is the whole list with its ids. */
function rulePlaces(node, setting) {
  const rules = valueOf(node, setting);
  if (!Array.isArray(rules)) return [];
  const unary = (condition) => Boolean(setting.value_types?.[condition.value_type]?.find((operator) => operator.name === condition.operator)?.unary);
  return rules.flatMap((rule, ruleAt) => {
    const tree = rule?.conditions;
    const found = [];
    const walk = (item, path) => {
      if (item?.type === "group" && Array.isArray(item.items)) item.items.forEach((inner, at) => walk(inner, [...path, "items", at]));
      else if (item?.type === "condition") found.push({ item, path });
    };
    walk(tree, []);
    const order = new Map(conditionsOf(tree).map((condition, at) => [condition, at + 1]));
    const name = String(rule?.name ?? "").trim();
    return found.flatMap(({ item, path }) =>
      ["left", "right"].map((side) => {
        const whole = [ruleAt, "conditions", ...path, side];
        const text = textAt(rules, whole);
        return partOf(setting, rules, {
          id: whole.join("."),
          kind: "path",
          path: whole,
          label: t(`editor.mapping_create.rule_condition_${side}`, { rule: name ? `${ruleAt + 1} (${name})` : String(ruleAt + 1), n: order.get(item) }),
          maxLength: setting.limits?.max_value_length ?? null,
          text: text ?? "",
          state: stateOf(text),
          disabled: text === undefined ? "not_text" : side === "right" && unary(item) ? "unary" : null,
        });
      }),
    );
  });
}

function changePlaces(node, setting) {
  const list = valueOf(node, setting);
  if (!Array.isArray(list)) return [];
  const specs = new Map((setting.changes ?? []).map((spec) => [spec.key, spec]));
  const found = [];
  list.forEach((row, at) => {
    const spec = specs.get(row?.change);
    if (!spec?.value) return; // a change with no value (Archive, Pin) has nothing to map into
    const text = typeof row.value === "string" ? row.value : row.value === undefined ? "" : undefined;
    const label = `${at + 1}. ${spec.label}${spec.field && row.field ? `: ${row.field}` : ""}`;
    found.push(partOf(setting, list, { id: String(at), kind: "path", path: [at, "value"], label, help: spec.help ?? "", text: text ?? "", state: stateOf(text), disabled: text === undefined ? "not_text" : null }));
  });
  return found;
}

function outputPlaces(node, setting) {
  const list = valueOf(node, setting) ?? [];
  if (!Array.isArray(list)) return [];
  const limit = setting.max_fields ?? 30;
  const found = list.map((field, at) => {
    const text = typeof field?.value === "string" ? field.value : field?.value === undefined ? "" : undefined;
    return partOf(setting, list, { id: String(field?.name ?? at), kind: "path", path: [at, "value"], label: String(field?.name ?? at), help: field?.description ?? "", maxLength: setting.field_limits?.extra_chars ?? null, text: text ?? "", state: stateOf(text), disabled: text === undefined ? "not_text" : null });
  });
  found.push(partOf(setting, list, { id: "+", kind: "new_field", label: setting.label, words: setting.label, create: { max: setting.field_limits?.name_chars ?? 32, limit }, disabled: list.length >= limit ? "full" : null }));
  return found;
}

/** The places whose label, group, key or help holds every word of `query` (all of them when there is none). */
export function filterPlaces(places, query) {
  const words = String(query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return places;
  return places.filter((place) => {
    const own = `${place.label} ${place.group ?? ""} ${place.key} ${place.help}`.toLowerCase();
    return words.every((word) => own.includes(word));
  });
}
