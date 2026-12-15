/* The picker of the Mapping tab (ADR-160, ADR-161, ADR-163): where the user chooses, for a drag from one node to another or for the key M on a node, which value of the source node goes into which place of the
 * target node, sees what will be written, and confirms with Map. A split view: on the left the values of the source as the explorer's tree (the explorer's own model, mapping-picker-model.js),
 * on the right the places of the target (mapping-targets-model.js: a text, a row, a part of a condition, a field of an Output, or a new row, line or field), below the result and the buttons. Nothing is written before Map; Cancel, Escape, a press outside and a reload of the graph
 * close it and leave nothing behind, because no state of the editor was changed. It is a popover near the target, not a dialog: the canvas stays reachable. On a narrow screen it is a sheet in
 * two steps, the value first, then the place.
 *
 * The same picker edits a mapping that is there (`open` with an `edit` occurrence, ADR-163): it opens on the value and the place the reference stands in, the user changes the value, the place or
 * both, and the result shows each place before and after. Nothing is written before the button of the change either.
 *
 * It draws and asks; the write is the editor's (`create` and `edit`, mapping-edit.js), which answers `{ok: true}` or `{ok: false, message}` and keeps the choice on a refusal. */
import { icon } from "../components/icons.js";
import { t, tn } from "../i18n.js";
import { activate, keyStep } from "./mapping-model.js";
import { choiceOf, placeNear, suggestedName, takesEntry, valueCount, valueEntries, valueRoot, valueRows } from "./mapping-picker-model.js";
import { displayText } from "./reference-names.js";
import { filterPlaces } from "./mapping-targets-model.js";
import { entryOfOccurrence, openIdsFor, pathOfReference, placeOfOccurrence, planEdit } from "./mapping-edit-model.js";

const NARROW = "(max-width: 639px)"; // the explorer's breakpoint for its sheet (ADR-147)

let count = 0;

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

function button(className, label, text = null) {
  const el = make("button", className, text);
  el.type = "button";
  if (label) {
    el.title = label;
    el.setAttribute("aria-label", label);
  }
  return el;
}

/** The entry of the tree with this id, below `root`. */
function findEntry(root, id) {
  if (!root || !id) return null;
  const walk = (entry) => {
    if (entry.id === id) return entry;
    for (const child of entry.children) {
      const found = walk(child);
      if (found) return found;
    }
    return null;
  };
  for (const child of root.children) {
    const found = walk(child);
    if (found) return found;
  }
  return null;
}

export class MappingPicker {
  /**
   * @param {object} deps
   * @param {Map<string, object>} deps.nodes the nodes of the graph as the editor holds them
   * @param {() => object[]} deps.candidates the explorer's list of what can be mapped now (mapping-model.js `mappingCandidates`)
   * @param {(node: object) => {places: object[], elsewhere: object[], reason: string|null}} deps.placesOf the places of a node (mapping-targets-model.js)
   * @param {() => Set<string>} deps.sources the ids of the nodes that leave a value to map
   * @param {(node: object) => string} deps.nameOf how a node is called
   * @param {(what: {sourceId: string, targetId: string, placeId: string, entry: object, name: string|null}) => Promise<{ok: true}|{ok: false, message: string}>} deps.create the write
   * @param {(what: {occurrence: object, sourceId: string, targetId: string, placeId: string|null, entry: object|null, changed: boolean, name: string|null, expected: *[]}) => Promise<{ok: true}|{ok: false, message: string}>} deps.edit the write of a change of a mapping that is there
   * @param {(nodeId: string) => HTMLElement|null} deps.cardOf the card of a node (the picker is placed next to it and gives the focus back to it)
   */
  constructor(deps) {
    this.deps = deps;
    this.id = `mp-${(count += 1)}`;
    this.isOpen = false;
    this.#reset();
    this.#build();
    this.outside = (event) => {
      if (this.isOpen && !this.root.contains(event.target)) this.close({ restore: false });
    };
    window.addEventListener("resize", () => this.isOpen && this.#layout());
  }

  #reset() {
    this.sourceId = null;
    this.targetId = null;
    this.chosenId = null; // the id of the row of the tree that is chosen
    this.placeId = null; // the id of the place that is chosen
    this.nameTouched = false; // the user typed a name for a new field: the suggested one is not put in again
    this.valueQuery = "";
    this.placeQuery = "";
    this.openIds = new Set();
    this.focusId = null;
    this.placeFocus = null;
    this.step = 1;
    this.busy = false;
    this.opener = null;
    this.edit = null; // while a mapping that is there is edited: `{occurrence, initialId, currentPlaceId}`, the value and the place it stands for
    this.tree = null; // the root of the source's values, read when the picker opens or the source changes
  }

  // ── the element ────────────────────────────────────────────────────

  #build() {
    const id = this.id;
    this.root = make("section", "mp glass");
    this.root.id = id;
    this.root.hidden = true;
    this.root.dataset.mappingPicker = "";
    this.root.setAttribute("role", "dialog");
    this.root.setAttribute("aria-modal", "false");
    this.root.setAttribute("aria-labelledby", `${id}-title`);

    const header = make("header", "mp__header");
    this.title = make("h2", "mp__title", t("editor.mapping_create.title"));
    this.title.id = `${id}-title`;
    this.fromSelect = this.#select(`${id}-from`, t("editor.mapping_create.from"));
    this.toSelect = this.#select(`${id}-to`, t("editor.mapping_create.to"));
    const nodes = make("div", "mp__nodes");
    const arrow = make("span", "mp__arrow", "→");
    arrow.setAttribute("aria-hidden", "true");
    nodes.append(this.#labelled(this.fromSelect), arrow, this.#labelled(this.toSelect));
    this.closeButton = button("icon-button icon-button--sm", t("common.close"));
    this.closeButton.append(icon("x"));
    header.append(this.title, nodes, this.closeButton);

    // the two steps of the sheet on a narrow screen (they are hidden when both halves are side by side)
    this.steps = make("div", "mp__steps");
    this.stepOne = button("button button--ghost button--sm", null, t("editor.mapping_create.step_value"));
    this.stepTwo = button("button button--ghost button--sm", null, t("editor.mapping_create.step_place"));
    this.steps.append(this.stepOne, this.stepTwo);

    this.valuePane = make("section", "mp__pane");
    this.valueHeading = make("h3", "mp__heading");
    this.valueHeading.id = `${id}-value-heading`;
    this.valueSearch = this.#search(`${id}-value-search`, t("editor.mapping_create.search_values"), `${id}-tree`);
    this.treeEl = make("div", "mp__tree");
    this.treeEl.id = `${id}-tree`;
    this.treeEl.setAttribute("role", "tree");
    this.treeEl.setAttribute("aria-labelledby", this.valueHeading.id);
    this.valueNote = make("p", "mp__note");
    this.valueNote.setAttribute("role", "status");
    this.valuePane.append(this.valueHeading, this.valueSearch, this.treeEl, this.valueNote);

    this.placePane = make("section", "mp__pane");
    this.placeHeading = make("h3", "mp__heading");
    this.placeHeading.id = `${id}-place-heading`;
    this.placeSearch = this.#search(`${id}-place-search`, t("editor.mapping_create.search_places"), `${id}-places`);
    this.listEl = make("div", "mp__places");
    this.listEl.id = `${id}-places`;
    this.listEl.setAttribute("role", "listbox");
    this.listEl.setAttribute("aria-labelledby", this.placeHeading.id);
    this.placeNote = make("p", "mp__note");
    this.placeNote.setAttribute("role", "status");
    // the name of a new field or row: shown while a place that makes one is chosen, prefilled, the user's to change
    this.nameBox = make("div", "mp__create");
    this.nameBox.hidden = true;
    this.nameInput = make("input", "mp__name-input field__control");
    this.nameInput.type = "text";
    this.nameInput.id = `${id}-name`;
    this.nameInput.autocomplete = "off";
    this.nameInput.spellcheck = false;
    const nameLabel = make("label", "mp__create-label", t("editor.mapping_create.name_label"));
    nameLabel.htmlFor = this.nameInput.id;
    this.nameHint = make("p", "mp__create-hint");
    this.nameHint.id = `${id}-name-hint`;
    this.nameProblem = make("p", "mp__create-problem");
    this.nameProblem.id = `${id}-name-problem`;
    this.nameProblem.setAttribute("role", "status");
    this.nameInput.setAttribute("aria-describedby", `${this.nameHint.id} ${this.nameProblem.id}`);
    this.nameBox.append(nameLabel, this.nameInput, this.nameHint, this.nameProblem);
    this.placePane.append(this.placeHeading, this.placeSearch, this.listEl, this.nameBox, this.placeNote);

    const body = make("div", "mp__body");
    body.append(this.valuePane, this.placePane);

    const footer = make("footer", "mp__footer");
    this.result = make("div", "mp__result");
    this.result.setAttribute("role", "status");
    this.result.setAttribute("aria-live", "polite");
    this.resultHead = make("span", "mp__result-head");
    this.resultText = make("code", "mp__result-text");
    this.resultNote = make("span", "mp__result-note");
    this.preview = make("ul", "mp__preview");
    this.preview.hidden = true;
    this.result.append(this.resultHead, this.resultText, this.preview, this.resultNote);
    this.errorEl = make("p", "mp__error");
    this.errorEl.setAttribute("role", "alert");
    this.errorEl.hidden = true;
    const buttons = make("div", "mp__buttons");
    this.cancelButton = button("button button--ghost", null, t("common.cancel"));
    this.backButton = button("button button--ghost mp__back", null, t("common.back"));
    this.nextButton = button("button button--primary mp__next", null, t("editor.mapping_create.next"));
    this.mapButton = button("button button--primary mp__map", null, t("editor.mapping_create.map"));
    buttons.append(this.cancelButton, this.backButton, this.nextButton, this.mapButton);
    footer.append(this.result, this.errorEl, buttons);

    this.root.append(header, this.steps, body, footer);
    document.body.append(this.root);
    this.#wire();
  }

  #select(id, label) {
    const select = make("select", "field__control mp__select");
    select.id = id;
    select.dataset.label = label;
    return select;
  }

  #labelled(select) {
    const wrap = make("span", "mp__field");
    const label = make("label", "mp__field-label", select.dataset.label); // beside the select, not around it: a label around a select takes the chosen option into its name
    label.htmlFor = select.id;
    wrap.append(label, select);
    return wrap;
  }

  #search(id, label, controls) {
    const input = make("input", "mp__search field__control");
    input.type = "search";
    input.id = id;
    input.autocomplete = "off";
    input.setAttribute("aria-label", label);
    input.placeholder = t("editor.mapping.search_placeholder");
    input.setAttribute("aria-controls", controls);
    return input;
  }

  #wire() {
    this.closeButton.addEventListener("click", () => this.close());
    this.cancelButton.addEventListener("click", () => this.close());
    this.mapButton.addEventListener("click", () => this.#map());
    this.nextButton.addEventListener("click", () => this.#goTo(2));
    this.backButton.addEventListener("click", () => this.#goTo(1));
    this.stepOne.addEventListener("click", () => this.#goTo(1));
    this.stepTwo.addEventListener("click", () => this.#goTo(2));
    this.fromSelect.addEventListener("change", () => this.#changeSource(this.fromSelect.value));
    this.toSelect.addEventListener("change", () => this.#changeTarget(this.toSelect.value || null));
    this.valueSearch.addEventListener("input", () => {
      this.valueQuery = this.valueSearch.value;
      this.#renderTree();
    });
    this.placeSearch.addEventListener("input", () => {
      this.placeQuery = this.placeSearch.value;
      this.#renderPlaces();
    });
    this.nameInput.addEventListener("input", () => {
      this.nameTouched = true;
      this.errorEl.hidden = true;
      this.#updateResult();
    });
    this.valueSearch.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "Enter") {
        event.preventDefault();
        this.#focusRow(this.focusId ?? this.#rows()[0]?.id);
      }
    });
    this.placeSearch.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "Enter") {
        event.preventDefault();
        this.#focusOption(this.placeFocus ?? this.#visiblePlaces()[0]?.id);
      }
    });
    this.treeEl.addEventListener("keydown", (event) => this.#treeKey(event));
    this.treeEl.addEventListener("click", (event) => {
      const row = event.target.closest("[role=treeitem]");
      if (row) this.#activateRow(row.dataset.rowId);
    });
    this.listEl.addEventListener("keydown", (event) => this.#listKey(event));
    this.listEl.addEventListener("click", (event) => {
      const option = event.target.closest("[role=option]");
      if (option) this.#choosePlace(option.dataset.id);
    });
    this.root.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        this.close();
      } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        this.#map(); // Ctrl+Enter confirms from anywhere in the picker; a plain Enter only chooses
      }
    });
  }

  // ── opening and closing ────────────────────────────────────────────

  /**
   * Open the picker for a value of `sourceId`. With a `targetId` the node it goes into is chosen already (a drag ended on it); without one the user chooses it (the key M, the node menu, a press on
   * the anchor). `opener` is the element the focus goes back to.
   */
  open({ sourceId, targetId = null, opener = null, edit = null }) {
    if (this.isOpen) this.close({ restore: false });
    this.#reset();
    this.sourceId = sourceId;
    this.targetId = targetId && targetId !== sourceId ? targetId : null;
    this.opener = opener ?? this.deps.cardOf(sourceId);
    this.tree = valueRoot(this.deps.candidates(), sourceId, this.deps.nodes.get(sourceId)?.kind === "trigger");
    if (edit) this.#startEdit(edit);
    this.title.textContent = t(edit ? "editor.mapping_edit.picker_title" : "editor.mapping_create.title");
    this.mapButton.textContent = t(edit ? "editor.mapping_edit.apply" : "editor.mapping_create.map");
    this.isOpen = true;
    this.root.hidden = false;
    document.addEventListener("pointerdown", this.outside, true);
    this.#fill();
    this.#layout();
    // a drag has chosen the node: the value comes first; the key and the menu leave the node to choose
    requestAnimationFrame(() => {
      if (!this.isOpen) return;
      if (this.targetId) this.#focusRow(this.focusId) || this.valueSearch.focus();
      else this.toSelect.focus();
    });
  }

  /** The picker opens on a mapping that is there: the value of its source and the place it stands in are chosen, and the tree is open to the value. */
  #startEdit(occurrence) {
    this.edit = { occurrence, initialId: null, currentPlaceId: null };
    this.#chooseInitialValue();
    const current = this.#places() ? placeOfOccurrence(this.#places().places, occurrence) : null;
    this.edit.currentPlaceId = current?.id ?? null;
    this.placeId = this.placeFocus = this.edit.currentPlaceId;
  }

  /** The value the reference names is the chosen one (when the tree lists it), and the tree is open to it. */
  #chooseInitialValue() {
    const entry = entryOfOccurrence(this.tree, this.edit.occurrence);
    this.edit.initialId = entry?.id ?? null;
    this.chosenId = this.edit.initialId;
    this.focusId = this.edit.initialId;
    this.openIds = new Set(entry ? openIdsFor(this.tree, entry) : []);
  }

  /** Whether the value is another than the one the reference names: always when it comes from another node. */
  #valueChanged() {
    return !this.edit || this.sourceId !== this.edit.occurrence.from || this.chosenId !== this.edit.initialId;
  }

  /** The nodes of the graph changed (a sync of the canvas): the picker goes when the node it maps from or into is gone, else it shows what the places hold now. */
  nodesChanged() {
    if (!this.isOpen) return;
    if (!this.#source() || (this.targetId && !this.#target())) return this.close({ restore: false });
    this.#renderPlaces();
    this.#updateResult();
    return undefined;
  }

  /** Close without writing anything; the focus goes back to where the user was (not after a press outside, which has its own target). */
  close({ restore = true } = {}) {
    if (!this.isOpen) return;
    const hadFocus = this.root.contains(document.activeElement);
    const back = typeof this.opener === "function" ? this.opener() : this.opener;
    this.isOpen = false;
    this.root.hidden = true;
    document.removeEventListener("pointerdown", this.outside, true);
    this.treeEl.replaceChildren();
    this.listEl.replaceChildren();
    this.valueSearch.value = this.placeSearch.value = this.nameInput.value = "";
    this.#reset();
    if (restore && (hadFocus || document.activeElement === document.body)) back?.focus?.({ preventScroll: true });
  }

  // ── what the picker is made of now ─────────────────────────────────

  #source() {
    return this.deps.nodes.get(this.sourceId) ?? null;
  }

  #target() {
    return this.targetId ? (this.deps.nodes.get(this.targetId) ?? null) : null;
  }

  /** The places of the target, or null while no node is chosen. */
  #places() {
    const node = this.#target();
    return node ? this.deps.placesOf(node) : null;
  }

  #visiblePlaces() {
    return filterPlaces(this.#places()?.places ?? [], this.placeQuery);
  }

  #rows() {
    return valueRows(this.tree, this.valueQuery, this.openIds);
  }

  #chosenEntry() {
    return findEntry(this.tree, this.chosenId);
  }

  #chosenPlace() {
    return this.#places()?.places.find((place) => place.id === this.placeId) ?? null;
  }

  // ── drawing ────────────────────────────────────────────────────────

  #fill() {
    const source = this.#source();
    const target = this.#target();
    this.valueHeading.textContent = t("editor.mapping_create.value_heading", { node: source ? this.deps.nameOf(source) : "" });
    this.placeHeading.textContent = target ? t("editor.mapping_create.place_heading", { node: this.deps.nameOf(target) }) : t("editor.mapping_create.place_heading_none");
    this.#fillSelects();
    this.#renderTree();
    this.#renderPlaces();
    this.#updateResult();
    this.errorEl.hidden = true;
    this.#layout();
  }

  #fillSelects() {
    const nodes = [...this.deps.nodes.values()];
    const sources = this.deps.sources();
    const [now, reader] = [this.edit?.occurrence.from, this.edit?.occurrence.reader]; // the nodes of the mapping that is edited stay in the lists whatever they leave or take now
    this.fromSelect.replaceChildren(...nodes.filter((node) => (sources.has(node.id) || node.id === now) && node.id !== this.targetId).map((node) => this.#option(node, node.id === this.sourceId)));
    const targets = nodes.filter((node) => node.id !== this.sourceId && (node.id === reader || !this.deps.placesOf(node).reason));
    const placeholder = make("option", "", t("editor.mapping_create.choose_node"));
    placeholder.value = "";
    placeholder.selected = !this.targetId;
    this.toSelect.replaceChildren(placeholder, ...targets.map((node) => this.#option(node, node.id === this.targetId)));
  }

  #option(node, selected) {
    const option = make("option", "", this.deps.nameOf(node));
    option.value = node.id;
    option.selected = selected;
    return option;
  }

  #renderTree() {
    const hadFocus = this.treeEl.contains(document.activeElement);
    const rows = this.#rows();
    const searching = Boolean(this.valueQuery.trim());
    if (!rows.some((row) => row.id === this.focusId)) this.focusId = rows[0]?.id ?? null;
    const sizes = new Map();
    const positions = new Map();
    const visit = (entries, parent) => {
      sizes.set(parent, entries.length);
      entries.forEach((entry, at) => {
        positions.set(entry.id, at + 1);
        visit(entry.children, entry.id);
      });
    };
    visit(valueEntries(this.tree, this.valueQuery), null);
    this.treeEl.replaceChildren(
      ...rows.map((row, index) => {
        const { entry } = row;
        const el = make("div", `mp__row${entry.reference ? " mp__row--value" : ""}${entry.id === this.chosenId ? " is-chosen" : ""}`);
        el.id = `${this.id}-row-${index}`;
        el.dataset.rowId = row.id;
        el.setAttribute("role", "treeitem");
        el.setAttribute("aria-level", String(row.depth + 1));
        el.setAttribute("aria-setsize", String(sizes.get(row.parent) ?? 1));
        el.setAttribute("aria-posinset", String(positions.get(row.id) ?? 1));
        if (row.expandable) el.setAttribute("aria-expanded", String(row.open));
        if (entry.reference) el.setAttribute("aria-selected", String(entry.id === this.chosenId));
        el.tabIndex = row.id === this.focusId ? 0 : -1;
        el.style.setProperty("--mp-depth", String(row.depth));
        const typeLabel = t(`editor.mapping.type_${entry.valueType}`);
        const name = make("span", "mp__name");
        const caret = make("span", "mp__caret");
        if (row.expandable) caret.append(icon("chevron-right"));
        name.append(caret, make("span", "mp__label", entry.label));
        el.append(name);
        if (entry.reference) el.append(make("span", `mp__type mp__type--${entry.valueType}`, typeLabel));
        if (entry.origin === "settings") {
          const badge = make("span", "mp__badge", t("editor.mapping.origin_settings"));
          badge.title = t("editor.mapping.origin_settings_title");
          el.append(badge);
        }
        if (entry.info) {
          const info = make("span", "mp__info", entry.info);
          info.id = `${el.id}-info`;
          el.append(info);
          el.setAttribute("aria-describedby", info.id);
        }
        el.setAttribute("aria-label", `${entry.label}${entry.reference ? `, ${typeLabel}` : ""}`);
        if (entry.reference) el.title = entry.reference;
        return el;
      }),
    );
    if (!this.tree) this.valueNote.textContent = t("editor.mapping_create.no_values", { node: this.#source() ? this.deps.nameOf(this.#source()) : "" });
    else if (searching && !rows.length) this.valueNote.textContent = t("editor.mapping.no_match");
    else if (searching) this.valueNote.textContent = tn("editor.mapping.found", valueCount(this.tree, this.valueQuery));
    else if (this.edit && this.sourceId === this.edit.occurrence.from && !this.edit.initialId && !this.chosenId) this.valueNote.textContent = t("editor.mapping_edit.unlisted", { reference: displayText(this.edit.occurrence.shown, this.deps.nodes) });
    else this.valueNote.textContent = "";
    if (hadFocus && this.focusId) this.#focusRow(this.focusId, false);
  }

  /** What a place is called in the list: a place that makes a field or a line says so; the others have the name of their setting or of their part. */
  #labelOf(place) {
    if (place.kind === "new_field") return t("editor.mapping_create.new_output_field");
    if (place.kind === "new_row") return t("editor.mapping_create.new_row");
    if (place.kind === "files") return t("editor.mapping_create.new_file");
    return place.label;
  }

  #renderPlaces() {
    const hadFocus = this.listEl.contains(document.activeElement);
    const found = this.#places();
    const places = this.#visiblePlaces();
    const entry = this.#chosenEntry();
    if (!places.some((place) => place.id === this.placeFocus)) this.placeFocus = (places.find((place) => place.id === this.placeId) ?? places[0])?.id ?? null;
    this.listEl.replaceChildren(
      ...places.map((place, index) => {
        const chosen = place.id === this.placeId;
        const unfit = !place.disabled && !takesEntry(place, entry); // the place takes a file only and the value chosen is none: it stays choosable, so that the reason is read
        const current = this.#isCurrent(place);
        const el = make("div", `mp__place${chosen ? " is-chosen" : ""}${place.disabled ? " is-disabled" : ""}${unfit ? " is-unfit" : ""}${current ? " is-current" : ""}`);
        el.id = `${this.id}-place-${index}`;
        el.dataset.id = place.id;
        el.setAttribute("role", "option");
        el.setAttribute("aria-selected", String(chosen));
        el.tabIndex = place.id === this.placeFocus ? 0 : -1;
        const makes = Boolean(place.create) || place.kind === "files";
        const reason = place.disabled ? t(`editor.mapping_create.place_${place.disabled}`, { limit: place.create?.limit }) : "";
        const state = place.disabled ? t("editor.mapping_create.state_unavailable") : t(`editor.mapping_create.state_${makes ? "new" : place.state}`);
        el.append(make("span", "mp__label", this.#labelOf(place)));
        if (place.group) {
          const group = make("span", "mp__group", place.group);
          if (place.guard) group.prepend(icon("shield", "mp__glyph")); // the place of a guard attached to the node, not a setting of it (ADR-177 P7)
          el.append(group);
        }
        el.append(make("span", `mp__state mp__state--${place.disabled ? "disabled" : makes ? "new" : place.state}`, state));
        if (current) el.append(make("span", "mp__current", t("editor.mapping_edit.current_place")));
        const detail = place.disabled ? reason : unfit ? t("editor.mapping_create.place_accepts_file") : place.help;
        if (detail) {
          const info = make("span", "mp__info", detail);
          info.id = `${el.id}-info`;
          el.append(info);
          el.setAttribute("aria-describedby", info.id);
        }
        if (place.disabled) el.setAttribute("aria-disabled", "true");
        el.setAttribute("aria-label", `${this.#labelOf(place)}${place.group ? `, ${place.group}` : ""}, ${state}${current ? `, ${t("editor.mapping_edit.current_place")}` : ""}`);
        return el;
      }),
    );
    // the note under the list: why there is nothing, or what has no row yet
    if (!found) this.placeNote.textContent = t("editor.mapping_create.choose_target");
    else if (found.reason && !found.places.length) this.placeNote.textContent = t(`editor.mapping_create.node_${found.reason}`, { node: this.deps.nameOf(this.#target()), settings: found.elsewhere.map((s) => s.label).join(", ") });
    else if (this.placeQuery.trim() && !places.length) this.placeNote.textContent = t("editor.mapping.no_match");
    else if (found.elsewhere.length) this.placeNote.textContent = t("editor.mapping_create.elsewhere", { settings: found.elsewhere.map((s) => s.label).join(", ") });
    else if (this.edit && this.targetId === this.edit.occurrence.reader && this.edit.currentPlaceId === null) this.placeNote.textContent = t("editor.mapping_edit.place_not_offered");
    else this.placeNote.textContent = "";
    this.listEl.toggleAttribute("aria-disabled", !found);
    if (hadFocus && this.placeFocus) this.#focusOption(this.placeFocus, false);
  }

  /** Whether `place` is the place the mapping that is edited stands in now. */
  #isCurrent(place) {
    return Boolean(this.edit) && this.targetId === this.edit.occurrence.reader && place.id === this.edit.currentPlaceId;
  }

  /** What the change that is edited writes now, or why it cannot be written (mapping-edit-model.js). */
  #editChoice() {
    const entry = this.#chosenEntry();
    const changed = this.#valueChanged();
    if (changed && !entry) return { ready: false, why: "no_value" };
    if (!this.targetId) return { ready: false, why: "no_target" };
    const place = this.#chosenPlace();
    return planEdit({ occurrence: this.edit.occurrence, entry, changed, nodes: this.deps.nodes, targetId: this.targetId, placeId: this.placeId, placesOf: this.deps.placesOf, sourceName: this.#sourceName(), name: place?.create ? this.nameInput.value : null });
  }

  /** The name box under the list: shown for a place that makes a field or a row, with the suggested name until the user types one. */
  #syncName(place, entry) {
    const makes = Boolean(place?.create);
    this.nameBox.hidden = !makes;
    if (!makes) return;
    this.nameHint.textContent = t(place.dialect === "field" ? "editor.mapping_create.name_hint_lower" : "editor.mapping_create.name_hint", { max: place.create.max });
    const named = entry ?? (this.edit ? { path: pathOfReference(this.edit.occurrence.ref) } : null); // a value the tree does not list is named by its reference
    if (!this.nameTouched) this.nameInput.value = suggestedName({ entry: named, place, sourceName: this.#sourceName() });
  }

  #sourceName() {
    const source = this.#source();
    return source ? this.deps.nameOf(source) : "";
  }

  /** The result line, and which buttons can be pressed: what a Map would write, said before it is written. */
  #updateResult() {
    const entry = this.#chosenEntry();
    const place = this.#chosenPlace();
    this.#syncName(place, entry);
    if (this.edit) return this.#updateEditResult(place);
    this.preview.hidden = true;
    const choice = choiceOf({ entry, place, nodes: this.deps.nodes, sourceName: this.#sourceName(), name: place?.create ? this.nameInput.value : null });
    const target = this.#target();
    this.nameProblem.textContent = "";
    this.nameInput.removeAttribute("aria-invalid");
    if (choice.ready) {
      this.resultHead.textContent = place.kind === "new_field" ? t("editor.mapping_create.result_new_field_head", { node: this.deps.nameOf(target) }) : t("editor.mapping_create.result", { node: this.deps.nameOf(target), setting: place.words });
      this.resultText.textContent = choice.shown;
      this.resultNote.textContent = t(`editor.mapping_create.${this.#noteKey(place, choice)}`);
    } else {
      this.resultHead.textContent = "";
      this.resultText.textContent = "";
      const why = !target && choice.why !== "no_value" ? "no_target" : choice.why;
      const words = t(`editor.mapping_create.why_${why === "name_invalid" && place?.dialect === "field" ? "name_invalid_lower" : why}`, { limit: choice.limit, length: choice.length, max: place?.create?.max, node: target ? this.deps.nameOf(target) : "" });
      this.resultNote.textContent = words;
      if (choice.why?.startsWith("name_")) {
        this.nameProblem.textContent = words;
        this.nameInput.setAttribute("aria-invalid", "true");
      }
    }
    this.mapButton.disabled = !choice.ready || this.busy;
    this.nextButton.disabled = !entry;
  }

  /** The result of a change: each place before and after, and which buttons can be pressed. */
  #updateEditResult(place) {
    const choice = this.#editChoice();
    const target = this.#target();
    this.nameProblem.textContent = "";
    this.nameInput.removeAttribute("aria-invalid");
    this.resultText.textContent = "";
    this.preview.replaceChildren();
    this.preview.hidden = !choice.ready;
    if (choice.ready) {
      this.resultHead.textContent = t(choice.kind === "move" ? "editor.mapping_edit.result_move" : "editor.mapping_edit.result_replace");
      for (const part of choice.preview) {
        const node = this.deps.nodes.get(part.nodeId);
        const item = make("li", `mp__preview-item mp__preview-item--${part.role}`);
        item.append(make("span", "mp__preview-where", t(`editor.mapping_edit.preview_${part.role}`, { node: node ? this.deps.nameOf(node) : "", setting: part.words })));
        if (part.before) item.append(make("span", "mp__preview-label", t("editor.mapping_edit.before")), make("code", "mp__preview-before", part.before));
        item.append(make("span", "mp__preview-label", t("editor.mapping_edit.after")), make("code", "mp__preview-after", part.after || t("editor.mapping_edit.empty")));
        this.preview.append(item);
      }
      this.resultNote.textContent = choice.kind === "move" ? t(`editor.mapping_create.${this.#noteKey(place ?? {}, choice)}`) : t("editor.mapping_edit.result_replaced");
    } else {
      this.resultHead.textContent = "";
      const why = !target && choice.why !== "no_value" ? "no_target" : choice.why;
      const words = t(`editor.mapping_create.why_${why}`, { limit: choice.limit, length: choice.length, max: place?.create?.max, node: target ? this.deps.nameOf(target) : "" });
      this.resultNote.textContent = words;
      if (choice.why?.startsWith("name_")) {
        this.nameProblem.textContent = words;
        this.nameInput.setAttribute("aria-invalid", "true");
      }
    }
    this.mapButton.disabled = !choice.ready || this.busy;
    this.nextButton.disabled = !this.#chosenEntry() && this.#valueChanged();
  }

  /** The sentence under the result: what happens to what is there. */
  #noteKey(place, choice) {
    if (place.kind === "new_field") return "result_new_field";
    if (place.kind === "new_row") return "result_new_row";
    if (place.kind === "files") return "result_new_line";
    return choice.appended ? "result_appended" : "result_whole";
  }

  /** Where the picker stands: next to the target (else the source), below its card, above it or beside it, where it fits (`placeNear`); on a narrow screen a sheet at the bottom of the window. */
  #layout() {
    if (!this.isOpen) return;
    const narrow = window.matchMedia(NARROW).matches;
    this.root.classList.toggle("mp--narrow", narrow);
    this.root.dataset.step = narrow ? String(this.step) : "both";
    this.stepOne.setAttribute("aria-pressed", String(this.step === 1));
    this.stepTwo.setAttribute("aria-pressed", String(this.step === 2));
    this.stepOne.setAttribute("aria-current", this.step === 1 ? "step" : "false");
    this.stepTwo.setAttribute("aria-current", this.step === 2 ? "step" : "false");
    this.backButton.hidden = !narrow || this.step === 1;
    this.nextButton.hidden = !narrow || this.step === 2;
    this.mapButton.hidden = narrow && this.step === 1;
    if (narrow) {
      this.root.style.left = this.root.style.top = "";
      return;
    }
    const card = this.deps.cardOf(this.targetId ?? this.sourceId);
    const rect = card?.getBoundingClientRect();
    if (!rect) return;
    const size = this.root.getBoundingClientRect();
    const at = placeNear(rect, { width: size.width, height: size.height }, { width: window.innerWidth, height: window.innerHeight });
    this.root.style.left = `${at.left}px`;
    this.root.style.top = `${at.top}px`;
  }

  #goTo(step) {
    this.step = step;
    this.#layout();
    if (step === 2) (this.placeFocus ? this.#focusOption(this.placeFocus) : this.placeSearch.focus());
    else (this.focusId ? this.#focusRow(this.focusId) : this.valueSearch.focus());
  }

  // ── choosing ───────────────────────────────────────────────────────

  #changeSource(id) {
    if (!id || id === this.sourceId) return;
    this.sourceId = id;
    if (this.targetId === id) {
      this.targetId = null; // a node does not map into itself: the place goes with the node
      this.placeId = null;
    }
    this.tree = valueRoot(this.deps.candidates(), id, this.deps.nodes.get(id)?.kind === "trigger");
    this.chosenId = null;
    this.nameTouched = false; // the value the name is made from is another one
    this.focusId = null;
    this.valueQuery = this.valueSearch.value = "";
    if (this.edit && id === this.edit.occurrence.from) this.#chooseInitialValue(); // back to the node the mapping comes from: the value it names is chosen again
    else this.openIds = new Set();
    this.opener = this.edit ? this.opener : (this.deps.cardOf(id) ?? this.opener);
    this.#fill();
  }

  #changeTarget(id) {
    this.targetId = id && id !== this.sourceId ? id : null;
    this.placeQuery = this.placeSearch.value = "";
    this.placeFocus = null;
    this.placeId = this.edit && this.targetId === this.edit.occurrence.reader ? this.edit.currentPlaceId : null; // the place is always the user's choice, but back in the node that holds the reference it is the place the reference stands in
    this.nameTouched = false;
    this.#fill();
  }

  #choosePlace(id) {
    const place = this.#places()?.places.find((each) => each.id === id);
    if (!place || place.disabled) return;
    if (this.placeId !== id) this.nameTouched = false; // another place: its own suggestion
    this.placeId = id;
    this.placeFocus = id;
    this.errorEl.hidden = true;
    this.#renderPlaces();
    this.#updateResult();
  }

  #chooseValue(entry) {
    this.chosenId = entry.id;
    this.errorEl.hidden = true;
    this.#renderTree();
    this.#renderPlaces(); // a place that takes a file only is marked while the value is none
    this.#updateResult();
  }

  // ── the keys and the focus ─────────────────────────────────────────

  #focusRow(id, scroll = true) {
    if (!id) return false;
    this.focusId = id;
    const row = [...this.treeEl.children].find((el) => el.dataset.rowId === id);
    for (const el of this.treeEl.children) el.tabIndex = el === row ? 0 : -1;
    row?.focus({ preventScroll: true });
    if (scroll) row?.scrollIntoView?.({ block: "nearest" });
    return Boolean(row);
  }

  #focusOption(id, scroll = true) {
    if (!id) return;
    this.placeFocus = id;
    const option = [...this.listEl.children].find((el) => el.dataset.id === id);
    for (const el of this.listEl.children) el.tabIndex = el === option ? 0 : -1;
    option?.focus({ preventScroll: true });
    if (scroll) option?.scrollIntoView?.({ block: "nearest" });
  }

  #treeKey(event) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const current = event.target.closest("[role=treeitem]")?.dataset.rowId ?? this.focusId;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      this.#activateRow(current);
      return;
    }
    const step = keyStep(this.#rows(), current, event.key);
    if (!step) return;
    event.preventDefault();
    if (step.toggle) this.#toggle(current, step.toggle === "open");
    this.#focusRow(step.focus);
  }

  #toggle(id, open) {
    if (open) this.openIds.add(id);
    else this.openIds.delete(id);
    this.focusId = id;
    this.#renderTree();
  }

  /** Enter, Space or a click on a row: a value is chosen, a branch opens or closes. */
  #activateRow(id) {
    const row = this.#rows().find((each) => each.id === id);
    if (!row) return;
    const action = activate(row);
    this.focusId = id;
    if (action.choose) this.#chooseValue(action.choose);
    else if (action.toggle) this.#toggle(id, action.toggle === "open");
    this.#focusRow(id, false);
  }

  #listKey(event) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const keys = this.#visiblePlaces().map((place) => place.id);
    const at = Math.max(0, keys.indexOf(event.target.closest("[role=option]")?.dataset.id ?? this.placeFocus));
    const to = { ArrowDown: Math.min(at + 1, keys.length - 1), ArrowUp: Math.max(at - 1, 0), Home: 0, End: keys.length - 1 }[event.key];
    if (to !== undefined) {
      event.preventDefault();
      this.#focusOption(keys[to]);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      this.#choosePlace(keys[at]);
    }
  }

  // ── the write ──────────────────────────────────────────────────────

  async #map() {
    if (this.edit) return this.#mapEdit();
    const entry = this.#chosenEntry();
    const place = this.#chosenPlace();
    const name = place?.create ? this.nameInput.value : null;
    if (this.busy || !this.isOpen || !choiceOf({ entry, place, nodes: this.deps.nodes, sourceName: this.#sourceName(), name }).ready) return;
    this.busy = true;
    this.#updateResult();
    const targetId = this.targetId;
    let answer;
    try {
      answer = await this.deps.create({ sourceId: this.sourceId, targetId, placeId: place.id, entry, name });
    } finally {
      this.busy = false;
    }
    if (answer.ok) {
      this.close({ restore: false }); // (a reload of the graph may have closed it already)
      this.deps.cardOf(targetId)?.focus?.({ preventScroll: true });
      return;
    }
    if (!this.isOpen) return; // the graph was reloaded meanwhile
    this.errorEl.textContent = answer.message;
    this.errorEl.hidden = false;
    this.#updateResult();
  }

  /** Map for a change of a mapping that is there: the editor writes it as the user saw it, or says why not and the choice stays. */
  async #mapEdit() {
    const plan = this.#editChoice();
    if (this.busy || !this.isOpen || !plan.ready) return;
    const place = this.#chosenPlace();
    this.busy = true;
    this.#updateResult();
    const { occurrence } = this.edit;
    let answer;
    try {
      answer = await this.deps.edit({ occurrence, sourceId: this.sourceId, targetId: this.targetId, placeId: this.placeId, entry: this.#chosenEntry(), changed: this.#valueChanged(), name: place?.create ? this.nameInput.value : null, expected: plan.patches.map((patch) => patch.after) });
    } finally {
      this.busy = false;
    }
    if (answer.ok) {
      this.close({ restore: false }); // the editor puts the focus on the line that was changed
      return;
    }
    if (!this.isOpen) return; // the graph was reloaded meanwhile
    this.errorEl.textContent = answer.message;
    this.errorEl.hidden = false;
    this.#updateResult();
  }
}
