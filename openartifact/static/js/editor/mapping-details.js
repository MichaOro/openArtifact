/* The details of a mapping line in the Mapping tab (ADR-158, ADR-159): what the line is made of, and a button to remove each reference. `detailsOf` is the pure part: for each reference
 * of the line the reference as the editor shows it and where it sits (the node that holds it and the setting). `MappingDetails` is the panel that shows it, pinned next to the line
 * while it is selected. The panel changes nothing itself: Remove asks the editor, which writes the one setting and remembers the change (mapping-text-model.js, mapping-history.js).
 * The same panel shows a selected CARD (ADR-181 addendum 1): its name and the two lists "gets from" and "gives to", one row for each line (`cardDetailsOf`, mapping-focus-model.js); a row points at its
 * line while the pointer or the keyboard is on it (`data-point-line`, read by canvas.js) and selects the line when it is pressed. */
import { icon } from "../components/icons.js";
import { t, tn } from "../i18n.js";
import { typeOf } from "./node-types.js";
import { displayText } from "./reference-names.js";

let panels = 0; // the panels of a page are named by it: a page may hold more than one canvas
const GAP = 12; // pixels between a selected card and its details
const MARK_COST = 600; // what hiding one sample of a line of the card costs the placement of its details, in the square pixels of a plain card it would cover (a sample is about 16 canvas units of line)

/**
 * Where the details of a selected card go. The panel stands beside the card, over its neighbours, and its lists are about those: so it goes beside the card (right of it, left of it, under it, over it, the
 * first of these that covers the least of the other cards) unless that covers something; then it goes to the place of the view where it covers the least, and of equal places the one nearest the card.
 * A card at the other end of one of the card's lines counts more (`weight` 4) than any other (1), and the card itself most of all (20); each point of `marks` (samples of the card's own lines) that the panel
 * would hide counts `MARK_COST`, so the lines the lists are about stay in sight. Nothing is measured but rectangles and points.
 * @param {{left: number, top: number, right: number, bottom: number}} card the selected card, in pixels of the view
 * @param {{left: number, top: number, right: number, bottom: number, weight?: number}[]} avoid the other cards that count
 * @param {{width: number, height: number}} panel the size of the panel
 * @param {{width: number, height: number}} view the size of the view the panel stays in
 * @param {{gap?: number, margin?: number, step?: number, marks?: {x: number, y: number}[]}} [options] the space between the card and the panel, the least space to the edge of the view, the grid the free places are looked for on, and the points of the lines of the card that should stay in sight
 * @returns {{x: number, y: number}} the top left corner of the panel
 */
export function detailsSpotOf(card, avoid, panel, view, { gap = 12, margin = 4, step = 40, marks = [] } = {}) {
  const { width: w, height: h } = panel;
  const keep = (x, y) => ({ x: Math.max(margin, Math.min(x, view.width - w - margin)), y: Math.max(margin, Math.min(y, view.height - h - margin)) });
  const cost = (spot) => {
    let sum = 0;
    for (const other of [{ ...card, weight: 20 }, ...avoid]) {
      const across = Math.min(spot.x + w, other.right) - Math.max(spot.x, other.left);
      const down = Math.min(spot.y + h, other.bottom) - Math.max(spot.y, other.top);
      if (across > 0 && down > 0) sum += (other.weight ?? 1) * across * down;
    }
    for (const mark of marks) if (mark.x > spot.x && mark.x < spot.x + w && mark.y > spot.y && mark.y < spot.y + h) sum += MARK_COST;
    return sum;
  };
  const beside = [keep(card.right + gap, card.top), keep(card.left - gap - w, card.top), keep(card.left, card.bottom + gap), keep(card.left, card.top - gap - h)];
  let best = beside[0];
  let least = cost(best);
  for (const spot of beside.slice(1)) {
    const cover = cost(spot);
    if (cover < least) [best, least] = [spot, cover];
  }
  if (least === 0) return best;
  const centre = { x: (card.left + card.right) / 2, y: (card.top + card.bottom) / 2 };
  const far = (spot) => Math.hypot(spot.x + w / 2 - centre.x, spot.y + h / 2 - centre.y);
  let nearest = Infinity; // among equal places out in the view the nearest to the card wins; a place beside the card is not given up for an equal one
  // the places looked at: every stop of a grid over the view, and the edges of the view and of every other card (a place just clear of one is a place a grid would miss)
  const xs = new Set([margin, view.width - w - margin]);
  const ys = new Set([margin, view.height - h - margin]);
  for (let x = margin; x <= view.width - w - margin; x += step) xs.add(x);
  for (let y = margin; y <= view.height - h - margin; y += step) ys.add(y);
  for (const other of avoid) {
    xs.add(other.right + gap).add(other.left - gap - w);
    ys.add(other.bottom + gap).add(other.top - gap - h);
  }
  const grid = [];
  for (const y of ys) for (const x of xs) grid.push(keep(x, y));
  for (const spot of grid) {
    const cover = cost(spot);
    if (cover < least) [best, least, nearest] = [spot, cover, far(spot)];
    else if (cover === least && nearest < Infinity && far(spot) < nearest - 1) [best, nearest] = [spot, far(spot)];
  }
  return best;
}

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
    const words = { node, file: verdict.file, field: verdict.field, files: list(verdict.files ?? []), lists: list(verdict.lists ?? []), fields: list(verdict.fields ?? []), outputs: list(verdict.outputs ?? []), inputs: list(verdict.inputs ?? []) };
    const empty = { node_no_files: !verdict.files?.length, not_a_list: !verdict.lists?.length, data_field_missing: !verdict.fields?.length, output_missing: !verdict.outputs?.length, input_missing: !verdict.inputs?.length }[code];
    const declare = verdict.placement === "pipeline" ? "pipeline" : verdict.placement === "script" ? "script" : "action"; // where the outputs of the definition a node runs are declared: the Output node of an action, the Complete node of a pipeline
    const hint = { data_field_missing: "hint.data_field_missing", output_missing: `hint.output_missing_${declare}`, placement_no_contract: `hint.no_contract_${declare}`, input_missing: "hint.input_missing" }[code] ?? "hint.unfit";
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
   * @param {{onClose: () => void, onRemove?: (index: number) => void, onEdit?: (index: number) => void, onPick?: (lineId: string) => void}} options `onClose` is called when the close button or Escape in the panel
   *   asks to end the selection, `onRemove` and `onEdit` with the `index` of a row (see `detailsOf`) when its Remove or Edit button is pressed, `onPick` with the line of a row of a card's lists
   */
  constructor(viewport, { onClose, onRemove, onEdit, onPick }) {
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
    this.onPick = onPick;
    viewport.append(this.element);
  }

  /** Show the details, with the panel's corner at `point` (pixels in the viewport) as far as it fits; the details of a card (`groups`) are put beside the rectangle `point` gives instead. */
  show(details, point) {
    const key = JSON.stringify(details);
    if (this.shown !== key) {
      const row = this.#focusedRow();
      const picked = this.#focusedPick();
      this.shown = key;
      this.element.replaceChildren(this.#head(details), details.groups ? this.#groups(details) : this.#list(details));
      if (row !== null) this.focusRemove(row); // a row went or changed under the focus: the focus stays in the panel, at the same place or the last one
      if (picked !== null) this.focusRow(picked);
    }
    this.element.classList.toggle("ge-mapline-details--card", Boolean(details.groups)); // the lists of a card may be taller than the details of a line
    this.element.hidden = false;
    this.place(point);
  }

  /** Put the panel at `point` (pixels in the viewport), kept inside the viewport. Given the rectangle of a card (`left`, `top`, `right`, `bottom`, and `avoid`, the other cards) it goes where it covers the least of them (`detailsSpotOf`), beside the card where it can. */
  place(point) {
    if (this.element.hidden) return;
    const { clientWidth: width, clientHeight: height } = this.viewport;
    const { offsetWidth: w, offsetHeight: h } = this.element;
    if (point.right !== undefined) {
      const { x, y } = detailsSpotOf(point, point.avoid ?? [], { width: w, height: h }, { width, height }, { gap: GAP, marks: point.marks ?? [] });
      this.element.style.left = `${x}px`;
      this.element.style.top = `${y}px`;
      return;
    }
    this.element.style.left = `${Math.max(4, Math.min(point.x, width - w - 4))}px`;
    this.element.style.top = `${Math.max(4, Math.min(point.y, height - h - 4))}px`;
  }

  /** The index of the row whose Remove button has the focus, else null. */
  #focusedRow() {
    const button = document.activeElement;
    if (!button || !this.element.contains(button) || !button.dataset.remove) return null;
    return Number(button.dataset.remove);
  }

  /** The index (among the rows of a card's lists) of the row that has the focus, else null. */
  #focusedPick() {
    const row = document.activeElement?.closest?.("[data-point-line]");
    if (!row || !this.element.contains(row)) return null;
    return [...this.element.querySelectorAll("[data-point-line]")].indexOf(row);
  }

  /** Give the focus to a row of a card's lists (the last one when there is no such row). Resolves to whether there was one. */
  focusRow(index = 0) {
    const rows = [...this.element.querySelectorAll("[data-point-line]")];
    const row = rows[Math.min(index, rows.length - 1)];
    row?.focus({ preventScroll: true });
    return Boolean(row);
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

  /** The lists of a card: the lines that come to it and those that leave it, each row a button that points at its line and selects it when it is pressed. */
  #groups(details) {
    const wrap = document.createElement("div");
    wrap.className = "ge-mapline-details__groups";
    for (const group of details.groups) {
      const heading = document.createElement("p");
      heading.className = "ge-mapline-details__group";
      heading.id = `${this.id}-${group.key}`;
      heading.textContent = tn(`editor.mapping_focus.${group.key}`, group.rows.length);
      const list = document.createElement("ul");
      list.className = "ge-mapline-details__list ge-mapline-details__lines";
      list.setAttribute("aria-labelledby", heading.id);
      for (const row of group.rows) {
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = `ge-mapline-details__row${row.state === "ok" ? "" : ` is-${row.state}`}`;
        button.dataset.pointLine = row.lineId;
        button.setAttribute("aria-label", row.name);
        button.addEventListener("click", () => this.onPick?.(row.lineId));
        const head = document.createElement("span"); // the other card and what is on the line, on one line while they fit
        head.className = "ge-mapline-details__line";
        const other = document.createElement("span");
        other.className = "ge-mapline-details__other";
        const arrow = document.createElement("span");
        arrow.className = "ge-mapline-details__arrow";
        arrow.setAttribute("aria-hidden", "true");
        arrow.textContent = group.key === "gets" ? "←" : "→";
        other.append(arrow, document.createTextNode(row.other));
        const label = document.createElement("code");
        label.className = "ge-mapline-details__ref";
        label.textContent = row.label;
        head.append(other, label);
        const where = document.createElement("span");
        where.className = "ge-mapline-details__where";
        where.append(document.createTextNode(`${t("editor.mapping_focus.in")} `));
        row.places.forEach((place, at) => {
          if (at) where.append(document.createTextNode(", "));
          if (place.guard) where.append(icon("shield", "ge-mapline-details__glyph")); // the place of a guard attached to the node, not a setting of it (ADR-177 P7)
          where.append(document.createTextNode(place.label));
        });
        button.append(head, where);
        if (row.state !== "ok") {
          const state = document.createElement("span");
          state.className = `ge-mapline-details__state is-${row.state}`;
          state.append(icon(row.state === "warning" ? "alert-triangle" : "alert-circle", "ge-mapline-details__glyph"), document.createTextNode(row.stateLabel));
          button.append(state);
        }
        item.append(button);
        list.append(item);
      }
      wrap.append(heading, list);
    }
    return wrap;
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
