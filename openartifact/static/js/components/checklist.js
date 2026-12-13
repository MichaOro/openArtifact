/* A list to tick, with a search above it (ADR-176 addendum 1): the rows are catalog checkboxes (`checkbox.js`), the search hides the rows
 * whose name does not hold the text (ignoring case). ONE component for every "tick several of many": the tag choice of a window
 * (`tag-choice.js`) and a multi filter of the list bar (`list-filter-bar.js`).
 *
 *   const list = new Checklist(host, {label: "Tags", placeholder: "Search tags", emptyText: "No tag holds this text",
 *                                     noneText: "No tags yet", onToggle: (value, checked) => ...});
 *   list.setItems([{value, label, checked, count?, disabledReason?}]);   list.focus();
 *
 * The keys: ArrowDown from the search goes to the first row, ArrowUp and ArrowDown move between the rows (ArrowUp on the first goes back to
 * the search), Space ticks, Escape in the search clears a text first. What a tick means is the caller's: it draws the new state with
 * `setItems` (the focus and the search stay). */
import { Checkbox } from "./checkbox.js";
import { t } from "../i18n.js";

const make = (tag, className = "", text = null) => {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
};
const fold = (text) => String(text ?? "").trim().toUpperCase().toLowerCase();

export class Checklist {
  /**
   * @param {HTMLElement} host where the list goes
   * @param {{label: string, search?: boolean, placeholder?: string, emptyText?: string, noneText?: string,
   *   onToggle: (value: string, checked: boolean) => void}} options `search: false`: no search field (a short list)
   */
  constructor(host, { label, search = true, placeholder = "", emptyText = "", noneText = "", onToggle }) {
    this.onToggle = onToggle;
    this.items = [];
    this.noneText = noneText;
    this.el = make("div", "checklist");
    this.el.setAttribute("role", "group");
    this.el.setAttribute("aria-label", label);
    this.search = null;
    if (search) {
      this.search = Object.assign(make("input", "field__control checklist__search"), { type: "search", placeholder: placeholder || t("components.checklist.search"), autocomplete: "off", spellcheck: false });
      this.search.setAttribute("aria-label", placeholder || t("components.checklist.search"));
      this.search.dataset.checklistSearch = "";
      this.search.addEventListener("input", () => this.#filter());
      this.search.addEventListener("keydown", (event) => this.#searchKey(event));
      this.el.append(this.search);
    }
    this.list = make("ul", "checklist__list");
    this.list.addEventListener("keydown", (event) => this.#rowKey(event));
    this.empty = make("p", "checklist__empty", emptyText || t("components.checklist.no_match"));
    this.empty.hidden = true;
    this.el.append(this.list, this.empty);
    host.append(this.el);
  }

  /** The search text. */
  get query() {
    return this.search?.value ?? "";
  }

  focus() {
    (this.search ?? this.list.querySelector("input"))?.focus({ preventScroll: true });
  }

  /** Draw the rows (the search text and the focused row stay). */
  setItems(items) {
    const at = this.list.contains(document.activeElement) ? document.activeElement.closest("[data-value]")?.dataset.value : null;
    this.items = items;
    this.list.replaceChildren(...items.map((item) => this.#row(item)));
    if (!items.length) this.list.append(make("li", "checklist__none", this.noneText || t("components.checklist.none")));
    this.#filter();
    if (at !== null && at !== undefined) [...this.list.querySelectorAll("[data-value]")].find((row) => row.dataset.value === at)?.querySelector("input")?.focus({ preventScroll: true });
  }

  #row(item) {
    const row = make("li", "checklist__row");
    row.dataset.value = item.value;
    const box = new Checkbox({ label: item.label, checked: item.checked, className: "checklist__box", onChange: (on) => this.onToggle(item.value, on) });
    box.input.dataset.checklistBox = "";
    if (item.disabledReason && !item.checked) {
      box.disabled = true;
      row.title = item.disabledReason;
    }
    row.append(box.element);
    if (item.count !== null && item.count !== undefined) {
      const count = make("span", "checklist__count", String(item.count));
      count.title = t("components.checklist.count", { count: item.count });
      count.setAttribute("aria-label", t("components.checklist.count", { count: item.count }));
      row.append(count);
    }
    return row;
  }

  #filter() {
    const needle = fold(this.query);
    let shown = 0;
    for (const row of this.list.querySelectorAll("[data-value]")) {
      const item = this.items.find((i) => i.value === row.dataset.value);
      const keep = !needle || fold(item?.label).includes(needle);
      row.hidden = !keep;
      if (keep) shown += 1;
    }
    this.empty.hidden = !needle || shown > 0 || !this.items.length;
  }

  #boxes() {
    return [...this.list.querySelectorAll("[data-value]:not([hidden]) input")];
  }

  #searchKey(event) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      this.#boxes()[0]?.focus();
    } else if (event.key === "Escape" && this.search.value) {
      event.preventDefault();
      event.stopPropagation(); // the text goes first; a second Escape closes what the list is in
      this.search.value = "";
      this.#filter();
    } else if (event.key === "Enter") {
      event.preventDefault(); // not the submit of the window's form
      const boxes = this.#boxes();
      if (this.search.value.trim() && boxes.length === 1) boxes[0].click();
    }
  }

  #rowKey(event) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const boxes = this.#boxes();
    const at = boxes.indexOf(document.activeElement);
    if (at < 0) return;
    event.preventDefault();
    if (event.key === "ArrowUp" && at === 0) (this.search ?? boxes.at(-1)).focus();
    else boxes[(at + (event.key === "ArrowDown" ? 1 : -1) + boxes.length) % boxes.length].focus();
  }
}
