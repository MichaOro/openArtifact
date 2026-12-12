/* The types of change of watching a card (ADR-149) as checkboxes: the one piece that the window of the card dialog (watch-dialog.js) and the small
 * popover of the board card's watch icon (watch-popover.js, addendum 1) both show, so the choices are the same in both places. It fills a
 * `<fieldset class="watch-types">` from what the server answered and says what is chosen and whether that may be saved; the buttons and what
 * an answer changes belong to the window around it.
 *
 *   const types = new WatchTypes(fieldset, { onChange: () => ... });   types.fill(watch);   types.chosen   types.valid */
import { t } from "../i18n.js";
import { Checkbox } from "./checkbox.js";
import { canSave, initialTypes, labelKey, orderedTypes } from "./watch-model.js";

export class WatchTypes {
  /**
   * @param {HTMLElement} fieldset the element the checkboxes go into (its legend stays)
   * @param {{onChange?: () => void}} [options] called when a box is ticked or unticked
   */
  constructor(fieldset, { onChange = () => {} } = {}) {
    this.fieldset = fieldset;
    this.onChange = onChange;
    this.available = [];
    /** @type {Map<string, Checkbox>} */
    this.boxes = new Map();
  }

  /** Draw a box per type the server offers, ticked as the watch says (or as preselected when the card is not watched yet).
   * @param {{watching?: boolean, types?: string[], available?: string[], default?: string[]}} watch */
  fill(watch) {
    this.available = watch.available ?? [];
    const chosen = initialTypes(watch);
    this.boxes.clear();
    const legend = this.fieldset.querySelector(":scope > legend");
    this.fieldset.replaceChildren(
      ...(legend ? [legend] : []),
      ...this.available.map((type) => {
        const box = new Checkbox({ label: t(labelKey(type)), checked: chosen.has(type), name: type, onChange: () => this.onChange() });
        box.element.dataset.watchType = type;
        this.boxes.set(type, box);
        return box.element;
      }),
    );
  }

  /** The ticked types in the order the server lists them (what is sent). */
  get chosen() {
    return orderedTypes([...this.boxes].filter(([, box]) => box.input.checked).map(([type]) => type), this.available);
  }

  /** Whether what is ticked may be saved (at least one type; to stop, there is a button of its own). */
  get valid() {
    return canSave(this.chosen);
  }

  /** The first box, for the focus. */
  get first() {
    return this.boxes.values().next().value?.input ?? null;
  }
}
