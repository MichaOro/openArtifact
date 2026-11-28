/* The picker of the card's labels (ADR-098): a small listbox popover next to the rail's field, one checkable option per label. Unlike the lane
 * picker it stays open while the user switches labels on and off (a card carries any number); it closes on Escape, on a click elsewhere and with the
 * dialog. The caller says what a click does (`onToggle(id)`) and draws the new state with `update(items)`.
 *
 * Both live inside the open <dialog>: only elements inside it are above it (top layer). */
import { placePopover } from "../components/popover.js";
import { applyTone } from "./card-marks.js";
import { t } from "../i18n.js";

export class LabelPicker {
  /** @param {HTMLElement} container the dialog that hosts the popover */
  constructor(container) {
    this.container = container;
    this.trigger = null;
    this.onToggle = null;
    this.el = document.createElement("div");
    this.el.className = "popover label-picker";
    this.el.setAttribute("role", "listbox");
    this.el.setAttribute("aria-multiselectable", "true");
    this.el.hidden = true;
    container.append(this.el);
    this.el.addEventListener("click", (event) => {
      const option = event.target.closest("[data-value]");
      if (option) this.onToggle?.(option.dataset.value);
    });
    this.el.addEventListener("keydown", (event) => this.#onKeydown(event));
    document.addEventListener(
      "pointerdown",
      (event) => {
        if (this.isOpen && !this.el.contains(event.target) && !this.trigger?.contains(event.target)) this.close({ restoreFocus: false });
      },
      true,
    );
    container.addEventListener("close", () => this.close({ restoreFocus: false }));
  }

  get isOpen() {
    return !this.el.hidden;
  }

  /**
   * Open (or close, if already open for the same trigger).
   * @param {object} options
   * @param {HTMLElement} options.trigger
   * @param {{value: string, label: string, tone: string, checked: boolean}[]} options.items the labels, each with whether the card carries it
   * @param {string} options.caption heading of the list
   * @param {(id: string) => void} options.onToggle
   */
  toggle({ trigger, items, caption, onToggle }) {
    if (this.isOpen && this.trigger === trigger) return this.close();
    this.trigger = trigger;
    this.onToggle = onToggle;
    this.caption = caption;
    this.el.setAttribute("aria-label", caption);
    this.#draw(items);
    this.el.hidden = false;
    const t0 = trigger.getBoundingClientRect();
    placePopover(this.el, (size) => ({ left: t0.left - size.width - 8, top: t0.top, flipTop: t0.top - size.height - 6 }));
    trigger.setAttribute("aria-expanded", "true");
    this.el.querySelector("[data-value]")?.focus({ preventScroll: true });
  }

  /** Draw the options again (a label was switched, or the list of labels changed) and keep the focus where it was. */
  update(items) {
    if (!this.isOpen) return;
    const at = this.el.contains(document.activeElement) ? document.activeElement.dataset.value : null;
    this.#draw(items);
    if (at) this.el.querySelector(`[data-value="${CSS.escape(at)}"]`)?.focus({ preventScroll: true });
  }

  close({ restoreFocus = true } = {}) {
    if (!this.isOpen) return;
    this.el.hidden = true;
    this.trigger?.setAttribute("aria-expanded", "false");
    if (restoreFocus) this.trigger?.focus();
    this.onToggle = null;
  }

  #draw(items) {
    const caption = document.createElement("p");
    caption.className = "popover__caption";
    caption.textContent = this.caption;
    caption.setAttribute("aria-hidden", "true");
    if (!items.length) {
      const none = document.createElement("p");
      none.className = "popover__caption label-picker__none";
      none.textContent = t("labels.picker_none");
      this.el.replaceChildren(caption, none);
      return;
    }
    const options = items.map((item) => {
      const option = document.createElement("button");
      option.type = "button";
      option.className = "popover__option label-picker__option";
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", String(item.checked));
      option.dataset.value = item.value;
      option.dataset.checked = String(item.checked);
      const dot = document.createElement("span");
      dot.className = "label-picker__dot";
      applyTone(dot, item);
      dot.setAttribute("aria-hidden", "true");
      const name = document.createElement("span");
      name.className = "label-picker__name";
      name.textContent = item.label;
      const mark = document.createElement("span");
      mark.className = "label-picker__check";
      mark.textContent = item.checked ? "✓" : "";
      mark.setAttribute("aria-hidden", "true");
      option.title = item.label;
      option.append(dot, name, mark);
      return option;
    });
    this.el.replaceChildren(caption, ...options);
  }

  #onKeydown(event) {
    const options = [...this.el.querySelectorAll("[data-value]")];
    const index = options.indexOf(document.activeElement);
    const step = (delta) => options[(index + delta + options.length) % options.length]?.focus();
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        step(1);
        break;
      case "ArrowUp":
        event.preventDefault();
        step(-1);
        break;
      case "Home":
        event.preventDefault();
        options[0]?.focus();
        break;
      case "End":
        event.preventDefault();
        options[options.length - 1]?.focus();
        break;
      case "Enter":
      case " ":
        if (index >= 0) {
          event.preventDefault();
          options[index].click();
        }
        break;
      case "Escape":
        // Close only the menu, not the dialog around it.
        event.preventDefault();
        event.stopPropagation();
        this.close();
        break;
      case "Tab":
        this.close({ restoreFocus: false });
        break;
      default:
    }
  }
}
