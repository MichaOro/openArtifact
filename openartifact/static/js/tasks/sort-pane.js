/* The "Sorting" area of the board's settings (ADR-107): how the cards of a lane are ordered. Left the board's default and the lanes, each with its mode
 * (Board default, Manual order, Own rule); right the editor of the one that is chosen: the mode and, for a rule, its criteria. A criterion is a row with the
 * grip (drag it, or ArrowUp / ArrowDown on it: `sortable.js`), its name, its direction and the bin; Status and Labels also open the custom order of their
 * values (rows with the grip). Every change is sent at once (the whole set replaces the stored one) and the answer is drawn again: the dialog's Save belongs
 * to the rules and is not needed here, like the Status and Labels areas. */
import { ActionMenu } from "../components/action-menu.js";
import { Sortable } from "../components/sortable.js";
import { icon } from "../components/icons.js";
import { available, added, describe, flipped, fullOrder, isCustom, moved, removed, saveBody, withOrder } from "./sort-model.js";
import { saveSort } from "./sort-api.js";
import { applyTone } from "./card-marks.js";
import { t } from "../i18n.js";

const make = (tag, className = "", text = "") => Object.assign(document.createElement(tag), { className, textContent: text });

function iconButton(name, label, onClick) {
  const button = make("button", "icon-button icon-button--sm");
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(icon(name));
  button.addEventListener("click", onClick);
  return button;
}

const BOARD = "board";

export class SortPane {
  /**
   * @param {HTMLElement} root the element the pane draws into
   * @param {{onChanged?: (sort: object) => void}} [hooks] called with the whole set after every change that was saved
   */
  constructor(root, { onChanged = () => {} } = {}) {
    this.root = root;
    this.onChanged = onChanged;
    this.sort = null;
    this.definitions = { states: [], labels: [], stateTitle: "" };
    this.selected = BOARD;
    this.openOrders = new Set(); // the criteria whose custom order is shown
    this.menu = new ActionMenu();
    this.error = make("p", "form-error");
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
    root.replaceChildren();
  }

  /** The values of the state and the labels (their ids, names and tones) and what the board calls the state: the custom orders list them. */
  setDefinitions({ states, labels }) {
    this.definitions = { states: states?.states ?? [], labels: labels?.labels ?? [], stateTitle: states?.title ?? "" };
    if (this.sort) this.#draw();
  }

  /** Draw the set the server answered with. */
  load(sort) {
    this.sort = sort;
    if (this.selected !== BOARD && !sort.lanes.some((lane) => lane.id === this.selected)) this.selected = BOARD;
    this.error.hidden = true;
    this.#draw();
  }

  #label(key) {
    return key === "state" ? this.definitions.stateTitle || t("nav.state.label") : t(`sort.criterion.${key}`);
  }

  #words() {
    return { label: (key) => this.#label(key), descending: t("sort.descending"), then: t("sort.then") };
  }

  #current() {
    return this.selected === BOARD ? this.sort.default : this.sort.lanes.find((lane) => lane.id === this.selected);
  }

  /** The state of the mode as the list says it: "Board default", "Manual order" or the rule in words. */
  #modeText(rule, { board = false } = {}) {
    if (rule.mode === "rule" && rule.criteria.length) return describe(rule.criteria, this.#words());
    if (rule.mode === "default" && !board) return t("sort.mode_default");
    return t("sort.mode_manual");
  }

  #draw() {
    const list = make("ul", "so-list");
    list.append(this.#item(BOARD, t("sort.board_default"), this.#modeText(this.sort.default, { board: true })));
    for (const lane of this.sort.lanes) list.append(this.#item(lane.id, lane.name, this.#modeText(lane)));
    const layout = make("div", "so-layout");
    layout.append(list, this.#editor());
    this.root.replaceChildren(make("p", "field__help", t("sort.intro")), layout, this.error);
  }

  #item(id, name, mode) {
    const item = make("li", "so-item");
    const button = make("button", "so-item__button");
    button.type = "button";
    button.dataset.sortItem = id;
    button.setAttribute("aria-pressed", String(id === this.selected));
    button.append(make("span", "so-item__name", name), make("span", "so-item__mode", mode));
    button.addEventListener("click", () => {
      this.selected = id;
      this.#draw();
    });
    item.append(button);
    return item;
  }

  #editor() {
    const rule = this.#current();
    const board = this.selected === BOARD;
    const name = board ? t("sort.board_default") : rule.name;
    const editor = make("section", "so-editor");
    editor.append(make("h3", "so-editor__title", name));
    const label = make("label", "field__label", t("sort.mode_label"));
    const select = make("select", "field__control so-mode");
    select.dataset.sortMode = "";
    const modes = board ? ["manual", "rule"] : ["default", "manual", "rule"];
    for (const value of modes) select.append(Object.assign(make("option", "", t(`sort.mode_${value}`)), { value, selected: value === rule.mode }));
    // a rule needs a criterion: choosing "Own rule" on an empty one starts with the title
    select.addEventListener("change", () => this.#set({ mode: select.value, ...(select.value === "rule" && rule.criteria.length === 0 ? { criteria: added([], "title") } : {}) }));
    label.append(select);
    editor.append(label);
    if (rule.mode === "rule") editor.append(this.#criteria(rule));
    else if (rule.mode === "default") editor.append(make("p", "field__help", t("sort.default_hint")));
    else editor.append(make("p", "field__help", t("sort.manual_hint")));
    return editor;
  }

  #criteria(rule) {
    const box = make("div", "so-criteria");
    const rows = make("ul", "so-rows");
    rule.criteria.forEach((criterion) => rows.append(this.#row(criterion, rule)));
    new Sortable(rows, { handle: ".so-grip", onMove: (from, to) => this.#set({ criteria: moved(rule.criteria, from, to) }) });
    box.append(rows);
    const left = available(rule.criteria);
    const add = make("button", "button button--ghost button--sm so-add");
    add.type = "button";
    add.dataset.sortAdd = "";
    add.append(icon("plus"), make("span", "", t("sort.add_criterion")));
    add.setAttribute("aria-haspopup", "menu");
    add.disabled = left.length === 0;
    add.addEventListener("click", () =>
      this.menu.toggle(
        add,
        left.map((key) => ({ label: this.#label(key), onSelect: () => this.#set({ criteria: added(rule.criteria, key) }) })),
        t("sort.add_criterion"),
      ),
    );
    box.append(add, make("p", "field__help", t("sort.then_hint")));
    return box;
  }

  #row(criterion, rule) {
    const row = make("li", "so-row");
    row.dataset.criterion = criterion.key;
    const grip = make("button", "icon-button icon-button--sm so-grip");
    grip.type = "button";
    grip.setAttribute("aria-label", t("sort.grip_label", { name: this.#label(criterion.key) }));
    grip.title = t("sort.grip_label", { name: this.#label(criterion.key) });
    grip.append(icon("grip"));
    const name = make("span", "so-row__name", this.#label(criterion.key));
    const desc = criterion.direction === "desc";
    const direction = make("button", "button button--ghost button--sm so-direction");
    direction.type = "button";
    direction.dataset.sortDirection = criterion.direction;
    direction.setAttribute("aria-label", t("sort.direction_label", { name: this.#label(criterion.key), direction: desc ? t("sort.descending_word") : t("sort.ascending_word") }));
    direction.append(icon(desc ? "arrow-down" : "arrow-up"), make("span", "", desc ? t("sort.descending_word") : t("sort.ascending_word")));
    direction.addEventListener("click", () => this.#set({ criteria: flipped(rule.criteria, criterion.key) }));
    row.append(grip, name, direction);
    if (isCustom(criterion.key)) {
      const open = this.openOrders.has(`${this.selected}:${criterion.key}`);
      const toggle = make("button", "button button--ghost button--sm so-order-toggle");
      toggle.type = "button";
      toggle.setAttribute("aria-expanded", String(open));
      toggle.dataset.sortOrderToggle = criterion.key;
      toggle.append(icon(open ? "chevron-down" : "chevron-right"), make("span", "", t("sort.order")));
      toggle.addEventListener("click", () => {
        const key = `${this.selected}:${criterion.key}`;
        if (this.openOrders.has(key)) this.openOrders.delete(key);
        else this.openOrders.add(key);
        this.#draw();
      });
      row.append(toggle);
    }
    const bin = iconButton("trash", t("sort.remove_criterion", { name: this.#label(criterion.key) }), () => {
      const criteria = removed(rule.criteria, criterion.key);
      this.#set({ criteria, ...(criteria.length === 0 ? { mode: "manual" } : {}) }); // the last criterion gone: nothing is sorted any more
    });
    bin.classList.add("is-danger");
    row.append(bin);
    if (isCustom(criterion.key) && this.openOrders.has(`${this.selected}:${criterion.key}`)) row.append(this.#order(criterion, rule));
    return row;
  }

  /** The custom order of a criterion: the values first to last, each row with the grip; the ones the user has not placed follow in the order of the settings. */
  #order(criterion, rule) {
    const definitions = criterion.key === "state" ? this.definitions.states : this.definitions.labels;
    const ids = fullOrder(criterion, definitions);
    const names = new Map(definitions.map((d) => [d.id, d]));
    const wrap = make("div", "so-order");
    wrap.dataset.sortOrder = criterion.key;
    const rows = make("ul", "so-rows so-order__rows");
    for (const id of ids) {
      const value = names.get(id);
      const item = make("li", "so-row so-order__row");
      item.dataset.valueId = id;
      const grip = make("button", "icon-button icon-button--sm so-order-grip");
      grip.type = "button";
      grip.setAttribute("aria-label", t("sort.grip_label", { name: value.name }));
      grip.title = t("sort.grip_label", { name: value.name });
      grip.append(icon("grip"));
      const dot = make("span", "st-row__dot");
      applyTone(dot, value);
      dot.setAttribute("aria-hidden", "true");
      applyTone(item, value);
      item.append(grip, dot, make("span", "so-row__name", value.name));
      rows.append(item);
    }
    new Sortable(rows, { handle: ".so-order-grip", onMove: (from, to) => this.#set({ criteria: withOrder(rule.criteria, criterion.key, moved(ids, from, to)) }) });
    wrap.append(rows);
    if (criterion.key === "labels") wrap.append(make("p", "field__help", t("sort.labels_hint")));
    return wrap;
  }

  /** Change the chosen rule and send the whole set. */
  async #set(changes) {
    const lanes = this.sort.lanes.map((lane) => (lane.id === this.selected ? { ...lane, ...changes } : lane));
    const board = this.selected === BOARD ? { ...this.sort.default, ...changes } : this.sort.default;
    const body = saveBody(board, lanes);
    try {
      const sort = await saveSort(body);
      this.load(sort);
      this.onChanged(sort);
      return true;
    } catch (error) {
      const message = error.detail ?? error.message ?? t("sort.could_not_save");
      this.load(this.sort); // the editor shows what the server still has
      this.error.textContent = message;
      this.error.hidden = false;
      return false;
    }
  }
}
