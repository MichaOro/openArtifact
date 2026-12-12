/* The details of a mapping line in the Mapping tab (ADR-158, ADR-159): what the line is made of, and a button to remove each reference. `detailsOf` is the pure part: for each reference
 * of the line the reference as the editor shows it and where it sits (the node that holds it and the setting). `MappingDetails` is the panel that shows it, pinned next to the line
 * while it is selected. The panel changes nothing itself: Remove asks the editor, which writes the one setting and remembers the change (mapping-text-model.js, mapping-history.js). */
import { icon } from "../components/icons.js";
import { t, tn } from "../i18n.js";
import { typeOf } from "./node-types.js";
import { displayText } from "./reference-names.js";

let panels = 0; // the panels of a page are named by it: a page may hold more than one canvas

/** What a setting of a node is called in the node window (its key when the kind does not describe it). */
export function settingLabelOf(node, key) {
  return typeOf(node).settings?.find((setting) => setting.key === key)?.label ?? key;
}

/** What the place of a guard attached to a node is called where a setting would be named: the guard and the input of its action (ADR-177 P7). */
export function guardPlaceLabel(guard) {
  return t("editor.mapping_lines.guard_place", { guard: guard.name, input: guard.input });
}

/** What the place of a reference is called: the setting of the node that holds it, or the guard's place (`occurrence.guard`, mapping-lines-model.js `heldTextsOf`). */
export function placeLabelOf(node, occurrence, settingOf = settingLabelOf) {
  if (occurrence.guard) return guardPlaceLabel(occurrence.guard);
  return node ? settingOf(node, occurrence.key) : occurrence.key;
}

/** The words of a row: where the reference sits and the names of its buttons; a guard's place has its own (it is no setting of the node). */
function rowWords(occurrence, reference, node, setting) {
  const guard = Boolean(occurrence.guard);
  const words = { reference, node, setting };
  return {
    where: guard ? t("editor.mapping_lines.where_guard", words) : t("editor.mapping_lines.where", words),
    removeLabel: guard ? t("editor.mapping_edit.remove_label_guard", words) : t("editor.mapping_edit.remove_label", words),
    editLabel: guard ? t("editor.mapping_edit.edit_label_guard", words) : t("editor.mapping_edit.edit_label", words),
    ...(guard ? { guard: occurrence.guard.name } : {}),
  };
}

/**
 * What a verdict of mapping-validity-model.js says in plain words: its short label, what is wrong and what to do. Nothing for a reference that is fine.
 * @param {{state: string, code?: string, file?: string, files?: string[], field?: string, fields?: string[], lists?: string[], outputs?: string[], placement?: string, name?: string, shared?: boolean, valueType?: string, placeType?: string}} verdict
 * @param {{node?: string}} words `node` is how the node the reference names is called
 * @returns {{label: string, text: string, hint: string}|null}
 */
export function verdictWords(verdict, { node = "" } = {}) {
  const { state, code } = verdict;
  if (state === "unchecked") return { label: t("editor.mapping_validity.state_unchecked"), text: t("editor.mapping_validity.unchecked"), hint: "" };
  if (state === "warning") {
    const type = (name) => t(`editor.mapping.type_${name === "boolean" ? "flag" : name}`);
    return { label: t("editor.mapping_validity.state_warning"), text: t("editor.mapping_validity.warning.type_conflict", { from: type(verdict.valueType), to: type(verdict.placeType) }), hint: "" };
  }
  if (state === "unfit") {
    const list = (items) => items.join(", ");
    const words = { node, file: verdict.file, field: verdict.field, files: list(verdict.files ?? []), lists: list(verdict.lists ?? []), fields: list(verdict.fields ?? []), outputs: list(verdict.outputs ?? []) };
    const empty = { node_no_files: !verdict.files?.length, not_a_list: !verdict.lists?.length, data_field_missing: !verdict.fields?.length, output_missing: !verdict.outputs?.length }[code];
    const declare = verdict.placement === "pipeline" ? "pipeline" : "action"; // where the outputs of the definition a node runs are declared: the Output node of an action, the Complete node of a pipeline
    const hint = { data_field_missing: "hint.data_field_missing", output_missing: `hint.output_missing_${declare}`, placement_no_contract: `hint.no_contract_${declare}` }[code] ?? "hint.unfit";
    return { label: t("editor.mapping_validity.state_unfit"), text: t(`editor.mapping_validity.unfit.${code}${empty ? "_none" : ""}`, words), hint: t(`editor.mapping_validity.${hint}`) };
  }
  if (state === "broken") {
    const key = code === "reference_unknown_node" && verdict.shared ? "reference_unknown_node_shared" : code === "node_missing" && verdict.name ? "node_missing_named" : code; // a name no node has (the check says so) is told by its name
    return { label: t("editor.mapping_validity.state_broken"), text: t(`editor.mapping_validity.broken.${key}`, { name: verdict.name ?? "" }), hint: t("editor.mapping_validity.hint.broken") };
  }
  return null;
}

/** The part of a row that says what is wrong with a reference (empty when nothing is). */
function stateOf(verdict, node) {
  const spoken = verdict ? verdictWords(verdict, { node }) : null;
  return { state: verdict?.state ?? "ok", stateLabel: spoken?.label ?? "", verdict: spoken?.text ?? "", hint: spoken?.hint ?? "" };
}

/**
 * What the details of a line say.
 * @param {{id: string, from: string, to: string, occurrences: {key: string, shown: string}[]}} line a line of `mappingOf`
 * @param {Map<string, object>|object[]} nodes the nodes of the graph
 * @param {{nameOf: (node: object) => string, settingOf: (node: object, key: string) => string}} words how a node and a setting of it are called
 * @param {{verdicts: object[]}} [judged] what `validityOf` says of the line: one verdict for each occurrence
 * @returns {{id: string, title: string, rows: {index: number, reference: string, node: string, setting: string, where: string, removeLabel: string, editLabel: string, guard?: string, state: string, stateLabel: string, verdict: string, hint: string}[]}}
 *   one row for each occurrence, in the order of the settings; `index` is the place of its occurrence in the line, `removeLabel` and `editLabel` the names of its buttons, `guard` the name of the
 *   guard whose place holds it (only then: `setting` then names the guard and the input, ADR-177 P7); `state` is `ok`, `unchecked`,
 *   `warning` or `unfit`, with its label, what is wrong and what to do in words
 */
export function detailsOf(line, nodes, { nameOf, settingOf }, judged = undefined) {
  const byId = nodes instanceof Map ? nodes : new Map(nodes.map((node) => [node.id, node]));
  const from = byId.get(line.from);
  const to = byId.get(line.to);
  const rows = line.occurrences.map((occurrence, index) => {
    const setting = placeLabelOf(to, occurrence, settingOf);
    const node = to ? nameOf(to) : "";
    const reference = displayText(occurrence.shown, byId);
    return {
      index,
      reference,
      node,
      setting,
      ...rowWords(occurrence, reference, node, setting),
      ...stateOf(judged?.verdicts?.[index], from ? nameOf(from) : ""),
    };
  });
  return { id: line.id, title: t("editor.view_tabs.line_title", { from: from ? nameOf(from) : "", to: to ? nameOf(to) : "" }), rows };
}

/**
 * What the details of a node's broken references say: the references of its settings that name a node that cannot be found. There is no line for them, so they are listed at the node that
 * holds them, with where each sits, why it is broken and what to do; a Remove button takes each out like any other reference.
 * @param {string} nodeId the node that holds them
 * @param {object[]} broken what `brokenOf` found for that node
 * @param {Map<string, object>|object[]} nodes the nodes of the graph
 * @param {{nameOf: (node: object) => string, settingOf: (node: object, key: string) => string}} words
 */
export function brokenDetailsOf(nodeId, broken, nodes, { nameOf, settingOf }) {
  const byId = nodes instanceof Map ? nodes : new Map(nodes.map((node) => [node.id, node]));
  const holder = byId.get(nodeId);
  const node = holder ? nameOf(holder) : "";
  const rows = broken.map((entry, index) => {
    const setting = placeLabelOf(holder, entry, settingOf);
    const reference = displayText(entry.shown, byId);
    return {
      index,
      reference,
      node,
      setting,
      ...rowWords(entry, reference, node, setting),
      ...stateOf({ ...entry, state: "broken" }, ""),
    };
  });
  return { id: `broken:${nodeId}`, title: tn("editor.mapping_validity.broken_title", broken.length, { node }), rows };
}

/** What a line is called to a screen reader: from where to where, what is on it and how many references it holds (every reference, not only the different ones). */
export function lineLabel(line, nodes, nameOf) {
  const byId = nodes instanceof Map ? nodes : new Map(nodes.map((node) => [node.id, node]));
  const [from, to] = [byId.get(line.from), byId.get(line.to)];
  return tn("editor.mapping_lines.line_label", line.occurrences.length, { from: from ? nameOf(from) : "", to: to ? nameOf(to) : "", label: line.label });
}

/** `lineLabel` and, after it, what is wrong with the line: how many of its references do not fit and how many need a look at their type (the verdicts of `validityOf`). */
export function lineLabelWithState(line, nodes, nameOf, judged) {
  const label = lineLabel(line, nodes, nameOf);
  const count = (state) => (judged?.verdicts ?? []).filter((verdict) => verdict.state === state).length;
  const [unfit, warning] = [count("unfit"), count("warning")];
  return [label, unfit ? tn("editor.mapping_validity.line_unfit", unfit) : "", warning ? tn("editor.mapping_validity.line_warning", warning) : ""].filter(Boolean).join(" ");
}

export class MappingDetails {
  /**
   * @param {HTMLElement} viewport the element the panel is placed in (positioned: the panel's coordinates are its own)
   * @param {{onClose: () => void, onRemove?: (index: number) => void, onEdit?: (index: number) => void}} options `onClose` is called when the close button or Escape in the panel asks to end the selection,
   *   `onRemove` and `onEdit` with the `index` of a row (see `detailsOf`) when its Remove or Edit button is pressed
   */
  constructor(viewport, { onClose, onRemove, onEdit }) {
    this.viewport = viewport;
    this.id = `ge-mapline-details-${++panels}`;
    this.shown = null; // what the panel holds now, as text: it is drawn again only when it differs, so a screen reader is not told the same twice
    this.element = document.createElement("div");
    this.element.className = "ge-mapline-details";
    this.element.id = this.id;
    this.element.hidden = true;
    this.element.setAttribute("role", "region");
    this.element.setAttribute("aria-live", "polite");
    this.element.setAttribute("aria-label", t("editor.mapping_lines.details"));
    this.element.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      onClose();
    });
    this.onClose = onClose;
    this.onRemove = onRemove;
    this.onEdit = onEdit;
    viewport.append(this.element);
  }

  /** Show the details, with the panel's corner at `point` (pixels in the viewport) as far as it fits. */
  show(details, point) {
    const key = JSON.stringify(details);
    if (this.shown !== key) {
      const row = this.#focusedRow();
      this.shown = key;
      this.element.replaceChildren(this.#head(details), this.#list(details));
      if (row !== null) this.focusRemove(row); // a row went or changed under the focus: the focus stays in the panel, at the same place or the last one
    }
    this.element.hidden = false;
    this.place(point);
  }

  /** Put the panel at `point` (pixels in the viewport), kept inside the viewport. */
  place(point) {
    if (this.element.hidden) return;
    const { clientWidth: width, clientHeight: height } = this.viewport;
    const { offsetWidth: w, offsetHeight: h } = this.element;
    this.element.style.left = `${Math.max(4, Math.min(point.x, width - w - 4))}px`;
    this.element.style.top = `${Math.max(4, Math.min(point.y, height - h - 4))}px`;
  }

  /** The index of the row whose Remove button has the focus, else null. */
  #focusedRow() {
    const button = document.activeElement;
    if (!button || !this.element.contains(button) || !button.dataset.remove) return null;
    return Number(button.dataset.remove);
  }

  /** The Edit button of row `index`, or null when the panel has no such row (the picker gives the focus back to it). */
  editButton(index) {
    return this.element.querySelector(`[data-edit="${Number(index)}"]`);
  }

  /** Give the focus to the Remove button of row `index` (the last one when there is no such row). Resolves to whether there was a button. */
  focusRemove(index = 0) {
    const buttons = [...this.element.querySelectorAll("[data-remove]")];
    const button = buttons[Math.min(index, buttons.length - 1)];
    button?.focus({ preventScroll: true });
    return Boolean(button);
  }

  hide() {
    this.shown = null;
    this.element.hidden = true;
  }

  get isOpen() {
    return !this.element.hidden;
  }

  #head(details) {
    const head = document.createElement("div");
    head.className = "ge-mapline-details__head";
    const title = document.createElement("strong");
    title.className = "ge-mapline-details__title";
    title.textContent = details.title;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "icon-button icon-button--sm";
    close.setAttribute("aria-label", t("editor.mapping_lines.close_details"));
    close.title = t("editor.mapping_lines.close_details");
    close.append(icon("x"));
    close.addEventListener("click", () => this.onClose());
    head.append(title, close);
    return head;
  }

  /** What is wrong with a reference: a shape (an icon) and a word before the sentence, so that it is told from a reference that is fine by more than its colour. */
  #state(row) {
    const state = document.createElement("p");
    state.className = `ge-mapline-details__state is-${row.state}`;
    const glyph = icon({ unfit: "alert-circle", broken: "alert-circle", warning: "alert-triangle", unchecked: "info" }[row.state] ?? "info", "ge-mapline-details__glyph");
    const label = document.createElement("strong");
    label.textContent = row.stateLabel;
    state.append(glyph, label, document.createTextNode(` ${row.verdict}`));
    if (row.hint) {
      const hint = document.createElement("span");
      hint.className = "ge-mapline-details__hint";
      hint.textContent = row.hint;
      state.append(hint);
    }
    return state;
  }

  #list(details) {
    const list = document.createElement("ul");
    list.className = "ge-mapline-details__list";
    list.setAttribute("aria-label", tn("editor.mapping_lines.references", details.rows.length));
    for (const row of details.rows) {
      const item = document.createElement("li");
      const reference = document.createElement("code");
      reference.className = "ge-mapline-details__ref";
      reference.textContent = row.reference;
      const where = document.createElement("span");
      where.className = "ge-mapline-details__where";
      if (row.guard) where.append(icon("shield", "ge-mapline-details__glyph")); // the place of a guard attached to the node, not a setting of it (ADR-177 P7)
      where.append(document.createTextNode(row.where));
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "button button--ghost button--sm ge-mapline-details__edit";
      edit.dataset.edit = String(row.index);
      edit.textContent = t("editor.mapping_edit.edit");
      edit.setAttribute("aria-label", row.editLabel);
      edit.addEventListener("click", () => this.onEdit?.(row.index));
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "button button--ghost button--sm ge-mapline-details__remove";
      remove.dataset.remove = String(row.index);
      remove.textContent = t("editor.mapping_edit.remove");
      remove.setAttribute("aria-label", row.removeLabel);
      remove.addEventListener("click", () => this.onRemove?.(row.index));
      item.append(reference, where);
      if (row.verdict) item.append(this.#state(row));
      item.append(edit, remove);
      list.append(item);
    }
    return list;
  }
}
