/* The first register of an Edit Fields node's window (ADR-140): the mode (Mapping, JSON or Markdown) and the input of that mode. The window
 * (node-window.js) owns the title, the registers, the footer and *Done* / *Cancel*, and the second register (*Settings*) draws what this one does not
 * hold; this fills the register and says what it needs from the window, as conditions-panel.js does for the If node:
 *
 *   element   the register's content
 *   focus()   where the focus starts (the input of the mode)
 *   dirty()   whether anything differs from what the node stores
 *   save()    saves what changed (a setting each); resolves when stored, throws the server's refusal after showing it at the field it is about
 *
 * The inputs are the rows of Mapping (components/field-rows.js: a name, a type and a value each; the setting stays the text of lines) and the controls of the
 * settings (setting-controls.js): the code field of JSON (with the check of the text as it
 * is typed, edit-fields-model.js, and the line of the problem) and the text field of Markdown (with copy and expand). All of them are made once and
 * the ones of the other modes are hidden, so a text typed in one mode is still there when the user comes back; only the mode's fields are used.
 */
import { createControl } from "./setting-controls.js";
import { HELD, MODES, formatRows, jsonProblem, parseRows } from "./edit-fields-model.js";
import { registerNodeWindow } from "./node-window-model.js";
import { FieldRows } from "../components/field-rows.js";
import { infoTip } from "../components/info-tip.js";
import { suggestReferences } from "./reference-suggest.js";
import { ReferenceNames } from "./reference-names.js";
import { t } from "../i18n.js";

/** The settings this register holds, in the order they are saved. */
const KEYS = ["fields", "json", "markdown_name", "markdown", "mode"];

/** The settings each mode shows. */
const OF_MODE = { mapping: ["fields"], json: ["json"], markdown: ["markdown_name", "markdown"] };

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

/** The rows of the Mapping mode as a labelled field: the label and its help like every field of the editor, the rows below. The stored text is the lines;
 * what the window compares and saves is the text of the rows (`formatRows`), so a node nobody changed is not written again. */
function mappingField(setting, text, valueTypes, source, onInput) {
  const names = source ? new ReferenceNames(() => source.nodes()) : null;
  const rows = new FieldRows({
    text,
    label: setting.label,
    valueTypes,
    names,
    decorate: source ? (input) => suggestReferences(input, source, { allowSecrets: false }) : null,
    onInput,
  });
  const box = make("div", "ge-setting");
  const labelled = make("div", "field");
  const head = make("div", "field__head");
  const label = make("span", "field__label", setting.label);
  label.id = "edit-fields-rows-label";
  head.append(label);
  if (setting.help) head.append(infoTip(setting.help, { label: setting.label }).button);
  rows.element.setAttribute("role", "group");
  rows.element.setAttribute("aria-labelledby", label.id);
  labelled.append(head, rows.element);
  box.append(labelled);
  return { rows, element: box, input: { focus: () => rows.focus() }, fail: (message) => rows.fail(message), isDirty: () => false };
}

/** The sentence for a problem of the JSON text: where, then what. */
export function problemText(problem) {
  return `${t("editor.edit_fields.at", { line: problem.line, column: problem.column })}: ${t(`editor.edit_fields.problem.${problem.code}`, problem.params)}`;
}

/**
 * @param {object} context what the window gives a register (see conditions-panel.js)
 */
export function buildEditFieldsPanel({ node, type, editor, source }) {
  const setting = (key) => type.settings.find((s) => s.key === key);
  const stored = (key) => node.config?.[key] ?? setting(key).default ?? "";
  const state = Object.fromEntries(KEYS.map((key) => [key, stored(key)]));
  state.fields = formatRows(parseRows(state.fields)); // the text in the form of the rows: a node nobody changed is not written again
  const baseline = { ...state };
  const controls = {};
  const parts = {};
  const element = make("div", "ef-wrap");
  element.dataset.editFields = "";

  const shown = () => (MODES.includes(state.mode) ? state.mode : "mapping");
  const show = () => {
    for (const mode of MODES) parts[mode].hidden = mode !== shown();
  };
  const own = (key) => async (value) => {
    state[key] = value;
    if (key === "mode") show();
    return null;
  };
  for (const key of KEYS) {
    if (key === "fields") continue;
    controls[key] = createControl(setting(key), state[key], own(key), source);
  }
  controls.fields = mappingField(setting("fields"), stored("fields"), stored("value_types"), source, () => {
    state.fields = controls.fields.rows.text();
  });
  controls.mode.input.dataset.editFieldsMode = "";
  element.append(controls.mode.element);
  for (const mode of MODES) {
    const part = make("div", "ef-mode");
    part.dataset.mode = mode;
    for (const key of OF_MODE[mode]) part.append(controls[key].element);
    if (mode !== "mapping") part.append(make("p", "cd-note", t(`editor.edit_fields.${mode}_file_note`)));
    parts[mode] = part;
    element.append(part);
  }
  show();

  // the JSON is checked as it is typed: the problem and its line stand under the field until it is fixed
  const check = () => {
    const problem = jsonProblem(controls.json.input.value);
    controls.json.fail(problem ? problemText(problem) : null);
  };
  controls.json.input.addEventListener("input", check);
  check();

  return {
    element,
    focus: () => (shown() === "mapping" ? controls.fields : shown() === "json" ? controls.json : controls.markdown_name).input.focus(),
    dirty: () => KEYS.some((key) => state[key] !== baseline[key]) || KEYS.some((key) => controls[key].isDirty()),
    /** Save what changed, a setting each; a refusal is shown at its field and thrown, so the window says it and stays open. */
    async save() {
      for (const key of KEYS) {
        if (state[key] === baseline[key]) continue;
        const message = await editor.saveSetting(node, setting(key), state[key]);
        if (message) {
          controls[key].fail(message);
          throw new Error(message);
        }
        baseline[key] = state[key];
      }
    },
  };
}

registerNodeWindow({
  kind: "set",
  main: {
    key: "fields",
    label: () => t("editor.edit_fields.heading"),
    holds: HELD,
    build: buildEditFieldsPanel,
  },
  about: () => t("editor.node_window.set_about"),
});
