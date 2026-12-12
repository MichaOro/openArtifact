/* The rows of an Edit Fields node in the Mapping mode (ADR-140): one row per field with its name, its type and its value, reordered by a handle,
 * removed by a bin, with an "Add field" under them. It looks like the list of fields of an Output (schema-fields.js: the same row styles `sf__*`,
 * the same column plan) and works on the pure rows of `editor/edit-fields-model.js`; it knows nothing of the node: it takes the text of the
 * setting and hands the text back, so the stored form stays the lines `name = value` or `name: type = value`.
 *
 *   const rows = new FieldRows({ text, label, decorate, names, onInput });
 *   parent.append(rows.element);   rows.text()   rows.fail(message)   rows.focus()
 *
 * `onInput()` is called at every change (a key, a choice, an add, a bin, a move); nothing is saved here, the window saves with *Done*. The type of a
 * row is String, Number, Boolean or JSON; a row stored without one keeps none until the user chooses one (the node's *Value types* decide, as before), and
 * the select shows what they make of its value.
 */
import { FIELD_TYPES, addRow, formatRows, moveRow, parseRows, removeRow, rowsProblem, setRow, shownType } from "../editor/edit-fields-model.js";
import { rowPlan } from "./schema-fields-model.js";
import { icon } from "./icons.js";
import { moveButtons } from "./move-buttons.js";
import { Sortable } from "./sortable.js";
import { t } from "../i18n.js";

/** The most rows (the server's `MAX_FIELDS`). */
const MAX_ROWS = 100;
const NAME_CHARS = 64;
/** The most characters of a value: a content text, as long as every content text of the application (ADR-142, `field_schema.MAX_EXTRA_CHARS`). */
const VALUE_CHARS = 100_000;

function element(tag, className, text = null) {
  const el = document.createElement(tag);
  el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

export class FieldRows {
  /**
   * @param {{text?: string, label?: string, decorate?: (input: HTMLInputElement) => void, valueTypes?: string, names?: {display: (text: string) => string, stored: (text: string) => string}|null, onInput?: () => void}} options
   *   `label`: the accessible name of the list; `decorate`: called with each value field (the editor adds the `${...}` suggestions);
   *   `valueTypes`: the node's *Value types* ("text" or "detect"), for the type shown by a row that has none;
   *   `names`: the field shows `display(value)` and the text keeps `stored(typed)` (the editor shows the name of a node where the value holds its id)
   */
  constructor({ text = "", label = "", decorate = null, valueTypes = "text", names = null, onInput = () => {} } = {}) {
    this.decorate = decorate;
    this.names = names;
    this.valueTypes = valueTypes;
    this.onInput = onInput;
    const found = parseRows(text);
    this.list = found.length ? found : [{ name: "", type: "", value: "" }]; // a node without fields starts with one row to type in
    this.element = element("div", "sf sf--wide fr");
    this.head = element("div", "sf__head");
    this.head.setAttribute("aria-hidden", "true"); // the inputs name themselves; the heads only tell a seeing user what each column is
    const plan = rowPlan({ showRequired: false, extra: "value" });
    const style = this.element.style;
    style.setProperty("--sf-cols", plan.template.replace(/\S+$/, "var(--fr-end, 2rem)")); // the last column holds the bin and, on a small screen, the arrows too

    style.setProperty("--sf-row", plan.row);
    style.setProperty("--sf-row-d", plan.description);
    style.setProperty("--sf-row-e", plan.extra);
    style.setProperty("--sf-row-c", plan.choices);
    this.head.replaceChildren(
      ...plan.columns
        .filter((column) => column !== "grip" && column !== "more")
        .map((column) => {
          const head = element("span", `sf__h sf__h--${column}`, t(`components.schema_fields.head.${column === "extra" ? "value" : column}`));
          head.style.gridArea = column;
          return head;
        }),
    );
    this.rows = element("ul", "sf__list");
    if (label) this.rows.setAttribute("aria-label", label);
    this.add = element("button", "button button--ghost button--sm sf__add");
    this.add.type = "button";
    this.add.append(icon("plus"), element("span", "", t("components.field_rows.add")));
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

  /** The `fields` text of the rows, as it is stored (the names of nodes in a value go back to their ids). */
  text() {
    const stored = this.names ? this.list.map((row) => ({ ...row, value: this.names.stored(row.value) })) : this.list;
    return formatRows(stored);
  }

  /** Show why the server refused the text (null: clear it). The rows stay as they are. */
  fail(message) {
    this.error.textContent = message ?? "";
    this.error.hidden = !message;
  }

  focus() {
    (this.rows.querySelector(".sf__name") ?? this.add).focus();
  }

  /** What the user hears of the rows while they are typed, before the server is asked. */
  check() {
    const found = rowsProblem(this.list);
    this.fail(found ? t(`components.field_rows.problem.${found.code}`, found.params) : null);
  }

  changed() {
    this.check();
    this.onInput();
  }

  draw() {
    this.rows.replaceChildren(...this.list.map((row, index) => this.row(row, index)));
    this.add.disabled = this.list.length >= MAX_ROWS;
  }

  row(row, index) {
    const item = element("li", "sf__row");
    const grip = element("button", "icon-button icon-button--sm sf__grip");
    grip.type = "button";
    grip.title = t("components.field_rows.drag_help");
    grip.append(icon("grip"));
    const nameInput = this.typed("sf__name", row.name, (value) => {
      this.list = setRow(this.list, index, "name", value);
      label(value);
    });
    nameInput.maxLength = NAME_CHARS;
    nameInput.spellcheck = false;
    nameInput.placeholder = t("components.field_rows.name_placeholder");
    nameInput.setAttribute("aria-label", t("components.field_rows.name", { n: index + 1 }));
    const type = element("select", "field__control sf__type");
    for (const value of FIELD_TYPES) type.append(new Option(t(`components.field_rows.type.${value}`), value));
    if (row.type && !FIELD_TYPES.includes(row.type)) type.append(new Option(row.type, row.type)); // a type the server will refuse stays as it was written
    type.value = shownType(row, this.valueTypes);
    type.title = t("components.field_rows.type_help");
    type.addEventListener("change", () => {
      this.list = setRow(this.list, index, "type", type.value);
      this.changed();
    });
    const value = this.typed("sf__extra", this.names ? this.names.display(row.value) : row.value, (typed) => {
      this.list = setRow(this.list, index, "value", typed);
      type.value = shownType(this.list[index], this.valueTypes); // a row without a type follows its value; one with a type keeps it
    });
    value.maxLength = VALUE_CHARS;
    value.spellcheck = false;
    value.placeholder = t("components.field_rows.value_placeholder");
    this.decorate?.(value);
    const bin = element("button", "icon-button icon-button--sm sf__more");
    bin.type = "button";
    bin.append(icon("trash"));
    bin.addEventListener("click", () => this.remove(index));
    // the arrows are for a small or touch screen (the stylesheet shows them there); they do what a drag or the arrow keys on the handle do
    const arrows = moveButtons({ name: "", index, last: this.list.length - 1, onMove: (step) => this.move(index, index + step, step < 0 ? "up" : "down") });
    arrows.up.classList.add("fr__move", "fr__up");
    arrows.down.classList.add("fr__move", "fr__down");
    const tools = element("span", "fr__tools");
    tools.append(arrows.up, arrows.down, bin);
    // the controls of a row are named after the field they are about: the name as it is typed, the place of the row while it has none
    const label = (typed) => {
      const name = typed || String(index + 1);
      grip.setAttribute("aria-label", t("components.field_rows.drag", { name }));
      type.setAttribute("aria-label", t("components.field_rows.type_label", { name }));
      value.setAttribute("aria-label", t("components.field_rows.value_label", { name }));
      bin.title = t("components.field_rows.remove", { name });
      bin.setAttribute("aria-label", bin.title);
      for (const [button, key] of [[arrows.up, "common.move_up"], [arrows.down, "common.move_down"]]) {
        button.title = t(key, { name });
        button.setAttribute("aria-label", button.title);
      }
    };
    label(row.name);
    item.append(grip, nameInput, type, value, tools);
    return item;
  }

  /** A text field: the list follows every keystroke. */
  typed(className, value, apply) {
    const input = element("input", `field__control ${className}`);
    input.type = "text";
    input.autocomplete = "off";
    input.value = value;
    input.addEventListener("input", () => {
      apply(input.value);
      this.changed();
    });
    return input;
  }

  addOne() {
    if (this.list.length >= MAX_ROWS) return;
    this.list = addRow(this.list);
    this.draw();
    this.live.textContent = t("components.field_rows.added", { n: this.list.length });
    this.changed();
    const last = this.rows.lastElementChild?.querySelector(".sf__name");
    last?.focus();
    last?.select();
  }

  remove(index) {
    const name = this.list[index].name;
    this.list = removeRow(this.list, index);
    this.draw();
    this.live.textContent = t("components.field_rows.removed", { name });
    this.changed();
    (this.rows.children[Math.min(index, this.list.length - 1)]?.querySelector(".sf__name") ?? this.add).focus();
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
    this.live.textContent = t("components.field_rows.moved", { name: this.list[to].name, n: to + 1, total: this.list.length });
    this.changed();
  }
}
