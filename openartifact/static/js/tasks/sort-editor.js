/* The editor of a sort rule (ADR-107): ONE component for every place that edits the rules. It owns the set of rules the server has (`load`), the saving
 * (every change is sent at once, the whole set replaces the stored one, and the answer is drawn again) and the drawing of the editor of one rule
 * (`element`): the mode (Board default / Manual order / Own rule) and, for a rule, its criteria. A criterion is a row with the grip (drag it, or ArrowUp /
 * ArrowDown on it: `sortable.js`), its name, its direction and the bin; Status and Labels also open the custom order of their values (rows with the grip).
 *
 * The places that show it (the Sorting area of the board's settings: `sort-pane.js`; the Sorting area of a lane's own settings: `card-rules-dialog.js`)
 * `subscribe` and draw `element(...)` again whenever the set changes, so a change made in one place shows in the other, and so does the `board.sort`
 * event of another window. */
import { ActionMenu } from "../components/action-menu.js";
import { Sortable } from "../components/sortable.js";
import { icon } from "../components/icons.js";
import { available, added, describe, flipped, fullOrder, isCustom, moved, PHASES, removed, saveBody, withOrder } from "./sort-model.js";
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

/** The selection that stands for the board's default rule (a lane is selected by its id). */
export const BOARD = "board";

export class SortEditor {
  /** @param {{onChanged?: (sort: object) => void}} [hooks] called with the whole set after every change that was saved */
  constructor({ onChanged = () => {} } = {}) {
    this.onChanged = onChanged;
    this.sort = null;
    this.definitions = { states: [], labels: [], stateTitle: "" };
    this.openOrders = new Set(); // the criteria whose custom order is shown
    this.menu = new ActionMenu();
    this.listeners = new Set();
    this.error = make("p", "form-error so-error");
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
  }

  /** Call `listener` after every change of the set (loaded, saved, or sent by another window); returns what takes it away again. */
  subscribe(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  #notify() {
    for (const listener of this.listeners) listener(this.sort);
  }

  /** The values of the state and the labels (their ids, names and tones) and what the board calls the state: the custom orders list them. */
  setDefinitions({ states, labels }) {
    this.definitions = { states: states?.states ?? [], labels: labels?.labels ?? [], stateTitle: states?.title ?? "" };
    if (this.sort) this.#notify();
  }

  /** Take the set the server answered with (or sent as an event) and draw every place that shows it. */
  load(sort) {
    this.sort = sort;
    this.error.hidden = true;
    this.#notify();
  }

  /** The rule of a selection: the board's default or the lane with this id; null for a lane that is gone. */
  rule(selected) {
    return selected === BOARD ? this.sort?.default : (this.sort?.lanes.find((lane) => lane.id === selected) ?? null);
  }

  label(key) {
    return key === "state" ? this.definitions.stateTitle || t("nav.state.label") : t(`sort.criterion.${key}`);
  }

  #words() {
    return { label: (key) => this.label(key), descending: t("sort.descending"), then: t("sort.then") };
  }

  /** The state of a rule as the lists say it: "Board default", "Manual order" or the rule in words. */
  modeText(rule, { board = false } = {}) {
    if (rule.mode === "rule" && rule.criteria.length) return describe(rule.criteria, this.#words());
    if (rule.mode === "default" && !board) return t("sort.mode_default");
    return t("sort.mode_manual");
  }

  /**
   * The editor of one rule.
   * @param {string} selected `BOARD` or the id of a lane
   * @param {{heading?: string | null}} [options] `heading`: the title above it (the lane's name for the list of the board's settings; none where the dialog says it)
   */
  element(selected, { heading = null } = {}) {
    const rule = this.rule(selected);
    const editor = make("section", "so-editor");
    editor.dataset.sortEditor = selected;
    if (!rule) return editor;
    const board = selected === BOARD;
    if (heading) editor.append(make("h3", "so-editor__title", heading));
    const label = make("label", "field__label", t("sort.mode_label"));
    const select = make("select", "field__control so-mode");
    select.dataset.sortMode = "";
    const modes = board ? ["manual", "rule"] : ["default", "manual", "rule"];
    for (const value of modes) select.append(Object.assign(make("option", "", t(`sort.mode_${value}`)), { value, selected: value === rule.mode }));
    // a rule needs a criterion: choosing "Own rule" on an empty one starts with the title
    select.addEventListener("change", () => this.#set(selected, { mode: select.value, ...(select.value === "rule" && rule.criteria.length === 0 ? { criteria: added([], "title") } : {}) }));
    label.append(select);
    editor.append(label);
    if (rule.mode === "rule") editor.append(this.#criteria(selected, rule));
    else if (rule.mode === "default") editor.append(make("p", "field__help", t("sort.default_hint_now", { rule: this.modeText(this.sort.default, { board: true }) })));
    else editor.append(make("p", "field__help", t("sort.manual_hint")));
    editor.append(this.error);
    return editor;
  }

  #criteria(selected, rule) {
    const box = make("div", "so-criteria");
    const rows = make("ul", "so-rows");
    rule.criteria.forEach((criterion) => rows.append(this.#row(selected, criterion, rule)));
    new Sortable(rows, { handle: ".so-grip", onMove: (from, to) => this.#set(selected, { criteria: moved(rule.criteria, from, to) }) });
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
        left.map((key) => ({ label: this.label(key), onSelect: () => this.#set(selected, { criteria: added(rule.criteria, key) }) })),
        t("sort.add_criterion"),
      ),
    );
    box.append(add, make("p", "field__help", t("sort.then_hint")));
    return box;
  }

  #row(selected, criterion, rule) {
    const row = make("li", "so-row");
    row.dataset.criterion = criterion.key;
    const grip = make("button", "icon-button icon-button--sm so-grip");
    grip.type = "button";
    grip.setAttribute("aria-label", t("sort.grip_label", { name: this.label(criterion.key) }));
    grip.title = t("sort.grip_label", { name: this.label(criterion.key) });
    grip.append(icon("grip"));
    const name = make("span", "so-row__name", this.label(criterion.key));
    const desc = criterion.direction === "desc";
    const direction = make("button", "button button--ghost button--sm so-direction");
    direction.type = "button";
    direction.dataset.sortDirection = criterion.direction;
    direction.setAttribute("aria-label", t("sort.direction_label", { name: this.label(criterion.key), direction: desc ? t("sort.descending_word") : t("sort.ascending_word") }));
    direction.append(icon(desc ? "arrow-down" : "arrow-up"), make("span", "", desc ? t("sort.descending_word") : t("sort.ascending_word")));
    direction.addEventListener("click", () => this.#set(selected, { criteria: flipped(rule.criteria, criterion.key) }));
    row.append(grip, name, direction);
    const orderKey = `${selected}:${criterion.key}`;
    if (isCustom(criterion.key)) {
      const open = this.openOrders.has(orderKey);
      const toggle = make("button", "button button--ghost button--sm so-order-toggle");
      toggle.type = "button";
      toggle.setAttribute("aria-expanded", String(open));
      toggle.dataset.sortOrderToggle = criterion.key;
      toggle.append(icon(open ? "chevron-down" : "chevron-right"), make("span", "", t("sort.order")));
      toggle.addEventListener("click", () => {
        if (this.openOrders.has(orderKey)) this.openOrders.delete(orderKey);
        else this.openOrders.add(orderKey);
        this.#notify();
      });
      row.append(toggle);
    }
    const bin = iconButton("trash", t("sort.remove_criterion", { name: this.label(criterion.key) }), () => {
      const criteria = removed(rule.criteria, criterion.key);
      this.#set(selected, { criteria, ...(criteria.length === 0 ? { mode: "manual" } : {}) }); // the last criterion gone: nothing is sorted any more
    });
    bin.classList.add("is-danger");
    row.append(bin);
    if (isCustom(criterion.key) && this.openOrders.has(orderKey)) row.append(this.#order(selected, criterion, rule));
    return row;
  }

  /** The custom order of a criterion: the values first to last, each row with the grip; the ones the user has not placed follow in the order of the settings. */
  #order(selected, criterion, rule) {
    const definitions =
      criterion.key === "state"
        ? this.definitions.states
        : criterion.key === "phase"
          ? PHASES.map((id) => ({ id, name: t(`cards_rules.phase.${id}`), tone: "neutral" })) // what a lane can mean: three fixed values
          : this.definitions.labels;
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
    new Sortable(rows, { handle: ".so-order-grip", onMove: (from, to) => this.#set(selected, { criteria: withOrder(rule.criteria, criterion.key, moved(ids, from, to)) }) });
    wrap.append(rows);
    if (criterion.key === "labels") wrap.append(make("p", "field__help", t("sort.labels_hint")));
    return wrap;
  }

  /** Change the rule of a selection and send the whole set. */
  async #set(selected, changes) {
    const lanes = this.sort.lanes.map((lane) => (lane.id === selected ? { ...lane, ...changes } : lane));
    const board = selected === BOARD ? { ...this.sort.default, ...changes } : this.sort.default;
    try {
      const sort = await saveSort(saveBody(board, lanes));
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
