/* Rows of a few columns, each a text or a switch, reordered by a handle, removed by a bin, with an "Add" under them (the input files of a Code node as
 * `Name | Value`, its output files as `File | Name | Required`). It looks like the list of fields of an Output (schema-fields.js, field-rows.js: the same row
 * styles `sf__*` and the same grid) and works on the pure rows of `column-rows-model.js`; it knows nothing of the node: it takes rows and tells its owner
 * when they change, and the owner decides what is stored.
 *
 *   const rows = new ColumnRows({ rows, columns, label, addLabel, max, onInput, onSettle });
 *   parent.append(rows.element);   rows.value()   rows.fail(message)   rows.focus()
 *
 * A column is `{key, kind: "text"|"switch", area, head, label(n), placeholder?, maxLength?, decorate?(input), display?(text), stored?(text)}`: `area` is
 * the grid area the stylesheet knows (name, type, extra, required), `head` the words above the column, `label(n)` the accessible name of the field of row
 * `n`, `decorate` is called with each text field (the editor adds the `${...}` suggestions), `display`/`stored` show a name where the value holds an id.
 * `onInput()` is called at every change; `onSettle()` when the owner may save: a switch, an add, a bin, a move, and a text field that is left or confirmed. */
import { Checkbox } from "./checkbox.js";
import { addRow, blankRow, columnPlan, moveRow, removeRow, setRow } from "./column-rows-model.js";
import { icon } from "./icons.js";
import { moveButtons } from "./move-buttons.js";
import { Sortable } from "./sortable.js";
import { t } from "../i18n.js";

function element(tag, className, text = null) {
  const el = document.createElement(tag);
  el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

export class ColumnRows {
  /**
   * @param {{rows?: object[], columns: object[], label?: string, addLabel?: string, max?: number, startEmpty?: boolean,
   *   onInput?: () => void, onSettle?: () => void}} options
   *   `label`: the accessible name of the list; `addLabel`: the words of the button that adds a row; `max`: the most rows; `startEmpty`: no row is made while
   *   there is none (else one empty row to type in)
   */
  constructor({ rows = [], columns, label = "", addLabel = "", max = 50, startEmpty = false, onInput = () => {}, onSettle = () => {} } = {}) {
    this.columns = columns;
    this.max = max;
    this.onInput = onInput;
    this.onSettle = onSettle;
    this.list = rows.length || startEmpty ? rows.map((row) => ({ ...row })) : [blankRow(columns)];
    this.element = element("div", "sf sf--wide fr");
    const plan = columnPlan(columns);
    const style = this.element.style;
    style.setProperty("--sf-cols", plan.template);
    style.setProperty("--sf-row", plan.row);
    for (const name of ["--sf-row-d", "--sf-row-e", "--sf-row-c"]) style.setProperty(name, plan.empty);
    this.head = element("div", "sf__head");
    this.head.setAttribute("aria-hidden", "true"); // the inputs name themselves; the heads only tell a seeing user what each column is
    this.head.replaceChildren(
      ...columns.map((column) => {
        const head = element("span", `sf__h sf__h--${column.area}`, column.head);
        head.style.gridArea = column.area;
        return head;
      }),
    );
    this.rows = element("ul", "sf__list");
    if (label) this.rows.setAttribute("aria-label", label);
    this.add = element("button", "button button--ghost button--sm sf__add");
    this.add.type = "button";
    this.add.append(icon("plus"), element("span", "", addLabel || t("components.column_rows.add")));
    this.add.addEventListener("click", () => this.addOne());
    this.error = element("p", "field__error");
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
    this.live = element("p", "visually-hidden");
    this.live.setAttribute("aria-live", "polite");
    this.element.append(this.head, this.rows, this.add, this.error, this.live);
    new Sortable(this.rows, { handle: ".sf__grip", onMove: (from, to, by) => this.move(from, to, by) });
    this.draw();
  }

  /** The rows as they stand (a text column holds what the field shows: the owner turns a shown name back with `column.stored`). */
  value() {
    return this.list.map((row) => ({ ...row }));
  }

  /** Show why the owner or the server refused the rows (null: clear it). The rows stay as they are. */
  fail(message) {
    this.error.textContent = message ?? "";
    this.error.hidden = !message;
  }

  focus() {
    (this.rows.querySelector("input") ?? this.add).focus();
  }

  draw() {
    this.rows.replaceChildren(...this.list.map((row, index) => this.row(row, index)));
    this.add.disabled = this.list.length >= this.max;
  }

  row(row, index) {
    const item = element("li", "sf__row");
    const grip = element("button", "icon-button icon-button--sm sf__grip");
    grip.type = "button";
    grip.title = t("components.column_rows.drag_help");
    grip.setAttribute("aria-label", t("components.column_rows.drag", { n: index + 1 }));
    grip.append(icon("grip"));
    const cells = this.columns.map((column) => (column.kind === "switch" ? this.switch(column, row, index) : this.text(column, row, index)));
    const bin = element("button", "icon-button icon-button--sm sf__more");
    bin.type = "button";
    bin.title = t("components.column_rows.remove", { n: index + 1 });
    bin.setAttribute("aria-label", bin.title);
    bin.append(icon("trash"));
    bin.addEventListener("click", () => this.remove(index));
    // the arrows are for a small or touch screen (the stylesheet shows them there); they do what a drag or the arrow keys on the handle do
    const arrows = moveButtons({ name: String(index + 1), index, last: this.list.length - 1, onMove: (step) => this.move(index, index + step, step < 0 ? "up" : "down") });
    arrows.up.classList.add("fr__move", "fr__up");
    arrows.down.classList.add("fr__move", "fr__down");
    const tools = element("span", "fr__tools");
    tools.append(arrows.up, arrows.down, bin);
    item.append(grip, ...cells, tools);
    return item;
  }

  text(column, row, index) {
    const input = element("input", `field__control sf__${column.area}`);
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.value = column.display ? column.display(row[column.key] ?? "") : (row[column.key] ?? "");
    if (column.maxLength) input.maxLength = column.maxLength;
    if (column.placeholder) input.placeholder = column.placeholder;
    input.setAttribute("aria-label", column.label(index + 1));
    input.addEventListener("input", () => {
      this.list = setRow(this.list, index, column.key, column.stored ? column.stored(input.value) : input.value);
      this.onInput();
    });
    input.addEventListener("change", () => this.onSettle());
    column.decorate?.(input);
    return input;
  }

  switch(column, row, index) {
    return new Checkbox({
      label: column.head,
      checked: row[column.key] !== false,
      labelHidden: false, // in the one-row layout the column head says it (the stylesheet hides the text there), stacked the text stays
      className: `sf__${column.area}`,
      inputClass: "sf__check",
      size: "md",
      onChange: (on) => {
        this.list = setRow(this.list, index, column.key, on);
        this.onInput();
        this.onSettle();
      },
    }).element;
  }

  addOne() {
    if (this.list.length >= this.max) return;
    this.list = addRow(this.list, blankRow(this.columns));
    this.draw();
    this.live.textContent = t("components.column_rows.added", { n: this.list.length });
    this.onInput();
    this.onSettle();
    const last = this.rows.lastElementChild?.querySelector("input");
    last?.focus();
    last?.select();
  }

  remove(index) {
    this.list = removeRow(this.list, index);
    this.draw();
    this.live.textContent = t("components.column_rows.removed", { n: index + 1 });
    this.onInput();
    this.onSettle();
    (this.rows.children[Math.min(index, this.list.length - 1)]?.querySelector("input") ?? this.add).focus();
  }

  /** A drag has moved the row in the document already, a key or an arrow button asks for the move; all change the list, which is drawn anew. */
  move(from, to, by) {
    this.list = moveRow(this.list, from, to);
    this.draw();
    const moved = this.rows.children[to];
    if (by === "key") moved?.querySelector(".sf__grip")?.focus();
    if (by === "up" || by === "down") {
      // the focus stays with the arrow that was used; where the row cannot go on, with the other one
      const used = moved?.querySelector(by === "up" ? ".fr__up" : ".fr__down");
      (used?.disabled ? moved.querySelector(by === "up" ? ".fr__down" : ".fr__up") : used)?.focus();
    }
    this.live.textContent = t("components.column_rows.moved", { n: to + 1, total: this.list.length });
    this.onInput();
    this.onSettle();
  }
}
