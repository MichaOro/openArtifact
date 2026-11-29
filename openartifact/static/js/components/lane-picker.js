/* Lane picker (also used for the parent and the pipeline fields). Generic: it only gets a list of {status, title, hue} and a callback, so
 * user-defined lanes later need no change here. Two presentations:
 *
 *  - "list":  a small listbox popover (positioned next to a trigger);
 *  - "chips": the other lanes as coloured chips in an inline row that unrolls inside the dialog
 *             (the lane-chip easter egg); the content below slides down to make room.
 *
 * Both live inside the open <dialog>: only elements inside it are above it (top layer). */

import { placePopover } from "./popover.js";
import { t } from "../i18n.js";

export class LanePicker {
  /**
   * @param {object} options
   * @param {HTMLElement} options.container the dialog that hosts the popover
   * @param {HTMLElement} [options.inline] the `.lane-chips` row for the "chips" variant
   */
  constructor({ container, inline = null }) {
    this.container = container;
    this.inline = inline;
    this.inner = inline?.querySelector(".lane-chips__inner") ?? null;
    this.trigger = null;
    this.onSelect = null;
    this.mode = null; // "list" | "chips" while open
    this.searchInput = null; // the search row of the list variant, when the open list has one

    this.el = document.createElement("div");
    this.el.className = "popover";
    this.el.setAttribute("role", "listbox");
    this.el.hidden = true;
    container.append(this.el);

    for (const host of [this.el, this.inner].filter(Boolean)) {
      host.addEventListener("click", (event) => {
        const option = event.target.closest("[data-value]");
        if (!option) return;
        const select = this.onSelect;
        this.close();
        select?.(option.dataset.value);
      });
      host.addEventListener("keydown", (event) => this.#onKeydown(event, host));
    }
    // Pointer down anywhere else closes it (the trigger toggles it itself).
    document.addEventListener(
      "pointerdown",
      (event) => {
        if (!this.isOpen) return;
        const host = this.mode === "chips" ? this.inline : this.el;
        if (!host.contains(event.target) && !this.trigger?.contains(event.target)) {
          this.close({ restoreFocus: false });
        }
      },
      true,
    );
    container.addEventListener("close", () => this.close({ restoreFocus: false }));
  }

  get isOpen() {
    return this.mode !== null;
  }

  /**
   * Open (or close, if already open for the same trigger).
   * @param {object} options
   * @param {HTMLElement} options.trigger
   * @param {{status: string, title: string, hue?: number|string}[]} [options.lanes] lanes in board order
   * @param {string} [options.current] with `lanes`: status of the current lane (not offered)
   * @param {{value: string, label: string, hue?: number|string, selected?: boolean, sticky?: boolean}[]} [options.items]
   *   generic choices (instead of `lanes`), e.g. the possible parents; a `sticky` one stays when a search filters the list ("No parent")
   * @param {{placeholder: string, emptyText: string, parse: (query: string) => any, matches: (item: object, plan: any) => boolean}} [options.search]
   *   a search row at the top of the list variant: the list keeps the items for which `matches(item, parse(query))` is true (the board search
   *   model, ADR-091, for a list of cards); Escape clears the text first, ArrowDown moves into the list, Enter takes the only match
   * @param {string} [options.caption] heading of the list variant
   * @param {string} [options.label] what assistive technology announces for the list (default: the caption)
   * @param {(value: string) => void} options.onSelect
   * @param {"below"|"left"} [options.placement] for the "list" variant
   * @param {"list"|"chips"} [options.variant]
   */
  toggle({ trigger, lanes = [], current, items = null, caption = t("components.lane_picker.move"), label = caption, onSelect, placement = "below", variant = "list", search = null }) {
    if (this.isOpen && this.trigger === trigger) {
      this.close();
      return;
    }
    const choices =
      items ??
      lanes
        .filter((lane) => lane.status !== current)
        .map((lane) => ({ value: lane.status, label: lane.title, hue: lane.hue, lane: true }));
    if (choices.length === 0) return;

    this.close({ restoreFocus: false });
    this.trigger = trigger;
    this.onSelect = onSelect;
    const chips = variant === "chips" && this.inline !== null;
    this.mode = chips ? "chips" : "list";

    const options = choices.map((item, i) => {
      const option = document.createElement("button");
      option.type = "button";
      option.setAttribute("role", "option");
      option.dataset.value = item.value;
      if (item.lane) option.dataset.status = item.value; // lane options keep the status hook
      option.textContent = item.label;
      option.title = item.label;
      option.setAttribute("aria-selected", String(Boolean(item.selected)));
      if (item.hue) option.dataset.laneHue = String(item.hue);
      option.style.setProperty("--i", String(i));
      option.className = chips ? "lane-chip" : "popover__option";
      return option;
    });

    if (chips) {
      this.inner.replaceChildren(...options);
      this.inline.removeAttribute("inert");
      this.inline.removeAttribute("aria-hidden");
      this.inline.setAttribute("data-open", "");
    } else {
      const caption_el = document.createElement("p");
      caption_el.className = "popover__caption";
      caption_el.textContent = caption;
      caption_el.setAttribute("aria-hidden", "true");
      this.searchInput = null;
      this.el.classList.toggle("popover--search", search !== null);
      if (search) this.#buildSearch(search, choices, options, caption_el);
      else this.el.replaceChildren(caption_el, ...options);
      this.el.setAttribute("aria-label", label);
      this.el.hidden = false;
      this.#position(trigger, placement);
    }
    trigger.setAttribute("aria-expanded", "true");
    if (this.searchInput) this.searchInput.focus({ preventScroll: true });
    else options[0].focus({ preventScroll: true });
  }

  /** The list variant with a search row: caption and field stay at the top, the rows scroll under them. */
  #buildSearch(search, choices, options, caption) {
    const input = Object.assign(document.createElement("input"), {
      type: "search",
      className: "field__control popover__search",
      placeholder: search.placeholder,
      autocomplete: "off",
      spellcheck: false,
    });
    input.setAttribute("aria-label", search.placeholder);
    const list = document.createElement("div");
    list.className = "popover__list";
    list.append(...options);
    const empty = document.createElement("p");
    empty.className = "popover__empty";
    empty.textContent = search.emptyText;
    empty.hidden = true;
    list.append(empty);
    this.el.replaceChildren(caption, input, list);
    this.searchInput = input;
    input.addEventListener("input", () => {
      const plan = search.parse(input.value);
      let kept = 0;
      options.forEach((option, i) => {
        const item = choices[i];
        const keep = item.sticky || search.matches(item, plan);
        option.hidden = !keep;
        if (keep && !item.sticky) kept += 1;
      });
      empty.hidden = kept > 0 || !input.value.trim();
      list.scrollTop = 0;
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        this.el.querySelector("[data-value]:not([hidden])")?.focus();
      } else if (event.key === "Enter") {
        event.preventDefault();
        const found = options.filter((option, i) => !option.hidden && !choices[i].sticky);
        if (input.value.trim() && found.length === 1) found[0].click();
      } else if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        if (input.value) {
          input.value = "";
          input.dispatchEvent(new Event("input"));
        } else {
          this.close();
        }
      } else if (event.key === "Tab") {
        this.close({ restoreFocus: false });
      }
      event.stopPropagation(); // the keys of the field are its own: the handler of the rows is not for it
    });
  }

  close({ restoreFocus = true } = {}) {
    if (!this.isOpen) return;
    if (this.mode === "chips") {
      this.inline.removeAttribute("data-open");
      this.inline.setAttribute("inert", "");
      this.inline.setAttribute("aria-hidden", "true");
    } else {
      this.el.hidden = true;
    }
    this.mode = null;
    this.trigger?.setAttribute("aria-expanded", "false");
    if (restoreFocus) this.trigger?.focus();
    this.onSelect = null;
  }

  #position(trigger, placement) {
    const t = trigger.getBoundingClientRect();
    placePopover(this.el, (size) => ({
      left: placement === "left" ? t.left - size.width - 8 : t.left,
      top: placement === "left" ? t.top : t.bottom + 6,
      flipTop: t.top - size.height - 6,
    }));
  }

  #onKeydown(event, host) {
    const options = [...host.querySelectorAll("[data-value]:not([hidden])")];
    const index = options.indexOf(document.activeElement);
    const step = (delta) => options[(index + delta + options.length) % options.length]?.focus();
    switch (event.key) {
      case "ArrowDown":
      case "ArrowRight":
        event.preventDefault();
        step(1);
        break;
      case "ArrowUp":
      case "ArrowLeft":
        event.preventDefault();
        if (index === 0 && this.searchInput) this.searchInput.focus();
        else step(-1);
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
        // Handled here (native activation suppressed) so a selection fires exactly once.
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
