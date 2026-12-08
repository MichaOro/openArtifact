/* The picker of the Mapping tab (ADR-160): where the user chooses, for a drag from one node to another or for the key M on a node, which value of the source node goes into which place of the
 * target node, sees what will be written, and confirms with Map. A split view: on the left the values of the source as the explorer's tree (the explorer's own model, mapping-picker-model.js),
 * on the right the places of the target (mapping-targets-model.js), below the result and the buttons. Nothing is written before Map; Cancel, Escape, a press outside and a reload of the graph
 * close it and leave nothing behind, because no state of the editor was changed. It is a popover near the target, not a dialog: the canvas stays reachable. On a narrow screen it is a sheet in
 * two steps, the value first, then the place.
 *
 * It draws and asks; the write is the editor's (`create`, mapping-edit.js), which answers `{ok: true}` or `{ok: false, message}` and keeps the choice on a refusal. */
import { icon } from "../components/icons.js";
import { t, tn } from "../i18n.js";
import { activate, keyStep } from "./mapping-model.js";
import { choiceOf, placeNear, valueCount, valueEntries, valueRoot, valueRows } from "./mapping-picker-model.js";
import { filterPlaces, placesOf } from "./mapping-targets-model.js";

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
   * @param {(node: object) => object[]} deps.settingsOf the settings of a node's kind as the server describes them
   * @param {() => Set<string>} deps.sources the ids of the nodes that leave a value to map
   * @param {(node: object) => string} deps.nameOf how a node is called
   * @param {(what: {targetId: string, key: string, entry: object}) => Promise<{ok: true}|{ok: false, message: string}>} deps.create the write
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
    this.placeKey = null; // the key of the place that is chosen
    this.valueQuery = "";
    this.placeQuery = "";
    this.openIds = new Set();
    this.focusId = null;
    this.placeFocus = null;
    this.step = 1;
    this.busy = false;
    this.opener = null;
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
    this.placePane.append(this.placeHeading, this.placeSearch, this.listEl, this.placeNote);

    const body = make("div", "mp__body");
    body.append(this.valuePane, this.placePane);

    const footer = make("footer", "mp__footer");
    this.result = make("div", "mp__result");
    this.result.setAttribute("role", "status");
    this.result.setAttribute("aria-live", "polite");
    this.resultHead = make("span", "mp__result-head");
    this.resultText = make("code", "mp__result-text");
    this.resultNote = make("span", "mp__result-note");
    this.result.append(this.resultHead, this.resultText, this.resultNote);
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
    this.valueSearch.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "Enter") {
        event.preventDefault();
        this.#focusRow(this.focusId ?? this.#rows()[0]?.id);
      }
    });
    this.placeSearch.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "Enter") {
        event.preventDefault();
        this.#focusOption(this.placeFocus ?? this.#visiblePlaces()[0]?.key);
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
      if (option) this.#choosePlace(option.dataset.key);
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
  open({ sourceId, targetId = null, opener = null }) {
    if (this.isOpen) this.close({ restore: false });
    this.#reset();
    this.sourceId = sourceId;
    this.targetId = targetId && targetId !== sourceId ? targetId : null;
    this.opener = opener ?? this.deps.cardOf(sourceId);
    this.tree = valueRoot(this.deps.candidates(), sourceId);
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
    const back = this.opener;
    this.isOpen = false;
    this.root.hidden = true;
    document.removeEventListener("pointerdown", this.outside, true);
    this.treeEl.replaceChildren();
    this.listEl.replaceChildren();
    this.valueSearch.value = this.placeSearch.value = "";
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
    return node ? placesOf(node, this.deps.settingsOf(node)) : null;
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
    return this.#places()?.places.find((place) => place.key === this.placeKey) ?? null;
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
    this.fromSelect.replaceChildren(...nodes.filter((node) => sources.has(node.id) && node.id !== this.targetId).map((node) => this.#option(node, node.id === this.sourceId)));
    const targets = nodes.filter((node) => node.id !== this.sourceId && !placesOf(node, this.deps.settingsOf(node)).reason);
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
    else this.valueNote.textContent = "";
    if (hadFocus && this.focusId) this.#focusRow(this.focusId, false);
  }

  #renderPlaces() {
    const hadFocus = this.listEl.contains(document.activeElement);
    const found = this.#places();
    const places = this.#visiblePlaces();
    if (!places.some((place) => place.key === this.placeFocus)) this.placeFocus = (places.find((place) => place.key === this.placeKey) ?? places[0])?.key ?? null;
    this.listEl.replaceChildren(
      ...places.map((place, index) => {
        const chosen = place.key === this.placeKey;
        const el = make("div", `mp__place${chosen ? " is-chosen" : ""}${place.disabled ? " is-disabled" : ""}`);
        el.id = `${this.id}-place-${index}`;
        el.dataset.key = place.key;
        el.setAttribute("role", "option");
        el.setAttribute("aria-selected", String(chosen));
        el.tabIndex = place.key === this.placeFocus ? 0 : -1;
        const state = place.disabled ? t(`editor.mapping_create.place_${place.disabled}`) : t(`editor.mapping_create.state_${place.state}`);
        el.append(make("span", "mp__label", place.label), make("span", `mp__state mp__state--${place.disabled ? "disabled" : place.state}`, place.disabled ? t("editor.mapping_create.state_unavailable") : state));
        const detail = place.disabled ? state : place.help;
        if (detail) {
          const info = make("span", "mp__info", detail);
          info.id = `${el.id}-info`;
          el.append(info);
          el.setAttribute("aria-describedby", info.id);
        }
        if (place.disabled) el.setAttribute("aria-disabled", "true");
        el.setAttribute("aria-label", `${place.label}, ${place.disabled ? t("editor.mapping_create.state_unavailable") : state}`);
        return el;
      }),
    );
    // the note under the list: why there is nothing, or what is mapped elsewhere
    if (!found) this.placeNote.textContent = t("editor.mapping_create.choose_target");
    else if (found.reason && !found.places.length) this.placeNote.textContent = t(`editor.mapping_create.node_${found.reason}`, { node: this.deps.nameOf(this.#target()), settings: found.elsewhere.map((s) => s.label).join(", ") });
    else if (this.placeQuery.trim() && !places.length) this.placeNote.textContent = t("editor.mapping.no_match");
    else if (found.elsewhere.length) this.placeNote.textContent = t("editor.mapping_create.elsewhere", { settings: found.elsewhere.map((s) => s.label).join(", ") });
    else this.placeNote.textContent = "";
    this.listEl.toggleAttribute("aria-disabled", !found);
    if (hadFocus && this.placeFocus) this.#focusOption(this.placeFocus, false);
  }

  /** The result line, and which buttons can be pressed: what a Map would write, said before it is written. */
  #updateResult() {
    const entry = this.#chosenEntry();
    const place = this.#chosenPlace();
    const choice = choiceOf({ entry, place, nodes: this.deps.nodes });
    const target = this.#target();
    if (choice.ready) {
      this.resultHead.textContent = t("editor.mapping_create.result", { node: this.deps.nameOf(target), setting: place.label });
      this.resultText.textContent = choice.shown;
      this.resultNote.textContent = choice.appended ? t("editor.mapping_create.result_appended") : t("editor.mapping_create.result_whole");
    } else {
      this.resultHead.textContent = "";
      this.resultText.textContent = "";
      const why = !target && choice.why !== "no_value" ? "no_target" : choice.why;
      this.resultNote.textContent = t(`editor.mapping_create.why_${why}`, { limit: choice.limit, length: choice.length, node: target ? this.deps.nameOf(target) : "" });
    }
    this.mapButton.disabled = !choice.ready || this.busy;
    this.nextButton.disabled = !entry;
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
      this.placeKey = null;
    }
    this.tree = valueRoot(this.deps.candidates(), id);
    this.chosenId = null;
    this.openIds = new Set();
    this.focusId = null;
    this.valueQuery = this.valueSearch.value = "";
    this.opener = this.deps.cardOf(id) ?? this.opener;
    this.#fill();
  }

  #changeTarget(id) {
    this.targetId = id && id !== this.sourceId ? id : null;
    this.placeQuery = this.placeSearch.value = "";
    this.placeFocus = null;
    this.placeKey = null; // the place is always the user's choice: a reference that lands in a place nobody chose would be a surprise
    this.#fill();
  }

  #choosePlace(key) {
    const place = this.#places()?.places.find((each) => each.key === key);
    if (!place || place.disabled) return;
    this.placeKey = key;
    this.placeFocus = key;
    this.errorEl.hidden = true;
    this.#renderPlaces();
    this.#updateResult();
  }

  #chooseValue(entry) {
    this.chosenId = entry.id;
    this.errorEl.hidden = true;
    this.#renderTree();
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

  #focusOption(key, scroll = true) {
    if (!key) return;
    this.placeFocus = key;
    const option = [...this.listEl.children].find((el) => el.dataset.key === key);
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
    const keys = this.#visiblePlaces().map((place) => place.key);
    const at = Math.max(0, keys.indexOf(event.target.closest("[role=option]")?.dataset.key ?? this.placeFocus));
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
    const entry = this.#chosenEntry();
    const place = this.#chosenPlace();
    if (this.busy || !this.isOpen || !choiceOf({ entry, place, nodes: this.deps.nodes }).ready) return;
    this.busy = true;
    this.#updateResult();
    const targetId = this.targetId;
    let answer;
    try {
      answer = await this.deps.create({ targetId, key: place.key, entry });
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
}
