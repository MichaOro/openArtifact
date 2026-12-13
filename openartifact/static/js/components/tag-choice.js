/* The choice of an element's tags in the window that makes or changes it (ADR-176 addendum 1, card #572 decision 2): the chosen tags as chips
 * (each with a cross that takes it off), and a button that opens a list to tick with a search over the tags of the page (`checklist.js`),
 * whose last entry "Manage tags…" opens the management of the page's tags (`tag-manager.js`). A tag is chosen, not typed: a tag the page has
 * not got is made in the management, and the list shows it at once (the pool is shared, `page-tags.js`).
 *
 *   const choice = new TagChoice(host, {page: "pipelines", value: ["GitHub"], label: "Tags", onChange: (names) => ...});
 *   choice.value   // the chosen names, in the order given (the first is the one a row shows)
 *
 * The choice follows the pool while the window is open: a tag renamed in the management takes its new name, a deleted one leaves the
 * choice (and `onChange` hears it). An element carries at most 20 tags; the other rows are greyed while 20 are chosen.
 * The form widget `tags` (form-widgets.js) is this component when its manifest names the page (`config: {page: pipelines}`). */
import { Checklist } from "./checklist.js";
import { icon } from "./icons.js";
import { placePopover } from "./popover.js";
import { canAddMore, chosenEntries, choiceItems, followPool, MAX_TAGS, sameTag } from "./page-tags-model.js";
import { tagPool } from "./page-tags.js";
import { canManageTags, openTagManager } from "./tag-manager.js";
import { t } from "../i18n.js";

let count = 0;

const make = (tag, className = "", text = null) => {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
};

export class TagChoice {
  /**
   * @param {HTMLElement} host where the choice goes
   * @param {{page: string, value?: string[], label?: string, onChange?: (names: string[]) => void}} options `page`: agents, guards,
   *   pipelines or actions; `label`: what the list is called for assistive technology
   */
  constructor(host, { page, value = [], label = t("components.tag_choice.label"), onChange = () => {} }) {
    count += 1;
    this.id = `tag-choice-${count}`;
    this.page = page;
    this.label = label;
    this.onChange = onChange;
    this.pool = tagPool(page);
    this.entries = chosenEntries(value, this.pool.current);
    this.el = make("div", "tag-choice");
    this.el.dataset.tagChoice = page;
    this.chips = make("ul", "tag-choice__chips");
    this.chips.setAttribute("aria-label", t("components.tag_choice.chosen", { label }));
    this.button = make("button", "button button--ghost button--sm tag-choice__open");
    this.button.type = "button";
    this.button.setAttribute("aria-haspopup", "dialog");
    this.button.setAttribute("aria-expanded", "false");
    this.button.setAttribute("aria-controls", `${this.id}-popover`);
    this.button.append(icon("tag"), make("span", "", t("components.tag_choice.choose")));
    this.button.addEventListener("click", () => (this.isOpen ? this.close() : this.open()));
    this.el.append(this.chips, this.button);
    this.popover = make("div", "popover popover--search tag-choice__popover");
    this.popover.id = `${this.id}-popover`;
    this.popover.setAttribute("role", "dialog");
    this.popover.setAttribute("aria-label", label);
    this.popover.hidden = true;
    this.popover.addEventListener("keydown", (event) => this.#key(event));
    this.list = new Checklist(this.popover, {
      label,
      placeholder: t("components.tag_choice.search"),
      emptyText: t("components.tag_choice.no_match"),
      noneText: t("components.tag_choice.none"),
      onToggle: (name) => this.#toggle(name),
    });
    if (canManageTags()) {
      this.manage = make("button", "popover__option tag-choice__manage");
      this.manage.type = "button";
      this.manage.dataset.manageTags = "";
      this.manage.append(icon("settings"), make("span", "", t("components.tag_choice.manage")));
      this.manage.addEventListener("click", () => {
        this.close();
        openTagManager(this.page);
      });
      this.popover.append(this.manage);
    }
    this.outside = (event) => {
      if (!this.popover.contains(event.target) && !this.button.contains(event.target)) this.close({ restoreFocus: false });
    };
    host.append(this.el);
    this.off = this.pool.subscribe((answer) => this.#poolChanged(answer));
    this.#draw();
    this.pool.load().catch(() => this.#drawList()); // a failure: the rows stay as they were (none); the window's save still says the truth
  }

  /** The chosen names, in the order given. */
  get value() {
    return this.entries.map((entry) => entry.name);
  }

  get isOpen() {
    return !this.popover.hidden;
  }

  open() {
    const host = this.el.closest("dialog[open]") ?? document.body; // a dialog is in the top layer: the list goes in it
    if (this.popover.parentElement !== host) host.append(this.popover);
    this.#drawList();
    this.popover.hidden = false;
    const rect = this.button.getBoundingClientRect();
    placePopover(this.popover, (size) => ({ left: rect.left, top: rect.bottom + 6, flipTop: rect.top - size.height - 6 }));
    this.button.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", this.outside, true);
    this.list.focus();
  }

  close({ restoreFocus = true } = {}) {
    if (!this.isOpen) return;
    this.popover.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", this.outside, true);
    if (restoreFocus && this.button.isConnected) this.button.focus({ preventScroll: true });
  }

  #poolChanged(answer) {
    if (!this.el.isConnected && this.drawn) {
      // the window was closed or drawn anew: this choice is gone
      this.off();
      this.popover.remove();
      return;
    }
    const before = this.value;
    this.entries = followPool(this.entries, answer);
    this.#draw();
    if (before.length !== this.value.length || before.some((name, i) => name !== this.value[i])) this.onChange(this.value);
  }

  #toggle(name) {
    if (this.entries.some((entry) => sameTag(entry.name, name))) this.entries = this.entries.filter((entry) => !sameTag(entry.name, name));
    else if (canAddMore(this.value)) this.entries = [...this.entries, ...chosenEntries([name], this.pool.current)];
    this.#draw();
    this.onChange(this.value);
  }

  #draw() {
    this.drawn = true;
    const chips = this.entries.map((entry) => {
      const chip = make("li", "ge-chip mg-chip tag-choice__chip");
      chip.dataset.tag = entry.name;
      const remove = make("button", "icon-button icon-button--sm tag-choice__remove");
      remove.type = "button";
      remove.title = t("components.tag_choice.remove", { name: entry.name });
      remove.setAttribute("aria-label", remove.title);
      remove.append(icon("x"));
      remove.addEventListener("click", () => {
        this.#toggle(entry.name);
        (this.chips.querySelector(".tag-choice__remove") ?? this.button).focus({ preventScroll: true });
      });
      chip.append(make("span", "tag-choice__name", entry.name), remove);
      return chip;
    });
    this.chips.replaceChildren(...chips);
    this.chips.hidden = !chips.length;
    if (this.isOpen) this.#drawList();
  }

  #drawList() {
    const full = !canAddMore(this.value);
    const items = choiceItems(this.pool.current, this.value, "").map((item) => ({ ...item, disabledReason: full ? t("components.tag_choice.full", { max: MAX_TAGS }) : null }));
    this.list.setItems(items);
  }

  #key(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation(); // only the list closes, not the window it is in
      this.close();
    } else if (event.key === "Tab") {
      const focusable = [...this.popover.querySelectorAll("input:not([disabled]), button:not([disabled])")].filter((el) => !el.closest("[hidden]"));
      const last = focusable.at(-1);
      if (!event.shiftKey && document.activeElement === last) this.close({ restoreFocus: false });
    }
  }
}
