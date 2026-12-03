/* "Where does this text come from?" for a setting that may point at a field of the card a run belongs to (ADR-116, addendum 3): a list with
 * three choices, none / a fixed text / from a card field, and for the last one the list of the artifact's fields. The choice is stored in the
 * text input that is already there, as one string (components/card-field-choice-model.js): `${card.NAME}` for a field, the text itself for a fixed one,
 * empty for none. So the input's own saving, suggestions and validation stay as they are, a reference typed by hand keeps working, and what is
 * stored today reads back as the right choice.
 *
 *   const source = new CardFieldChoice(input, { label: "Repository" });
 *   source.attach();     // puts the lists before the input (call once the input is in the page)
 *   source.sync();       // after the input's value was set from outside (a loaded value, a reset)
 */
import { listFields } from "../artifact-fields/api.js";
import { t } from "../i18n.js";
import { CARD, FIXED, NONE, fieldChoices, readSource, writeSource } from "./card-field-choice-model.js";

function element(tag, className) {
  const el = document.createElement(tag);
  el.className = className;
  return el;
}

export class CardFieldChoice {
  /**
   * @param {HTMLInputElement} input the text the choice is stored in
   * @param {object} [options]
   * @param {string} [options.label] what the lists are for (the setting's name), for assistive technology
   * @param {() => Promise<{fields: {name: string, label?: string}[]}>} [options.load] the artifact's fields (default: the server's)
   */
  constructor(input, { label = "", load = listFields } = {}) {
    this.input = input;
    this.fields = [];
    this.lastFixed = "";
    this.pending = ""; // a choice that has no stored value yet (a card field not picked, a fixed text not typed): it stays while the input is empty
    this.element = element("div", "card-field-choice");
    this.mode = element("select", "field__control card-field-choice__mode");
    this.mode.setAttribute("aria-label", t("components.card_field_choice.source_of", { label }));
    this.mode.append(new Option(t("components.card_field_choice.none"), NONE), new Option(t("components.card_field_choice.fixed"), FIXED), new Option(t("components.card_field_choice.card"), CARD));
    this.field = element("select", "field__control card-field-choice__field");
    this.field.setAttribute("aria-label", t("components.card_field_choice.field_of", { label }));
    this.element.append(this.mode, this.field);
    this.mode.addEventListener("change", () => this.#modeChanged());
    this.field.addEventListener("change", () => this.#store());
    this.input.addEventListener("input", () => {
      if (this.mode.value === FIXED) this.lastFixed = this.input.value;
    });
    load()
      .then((read) => {
        this.fields = read?.fields ?? [];
        this.sync();
      })
      .catch(() => this.sync()); // without the list the stored field is still shown
  }

  /** Put the lists before the input. */
  attach() {
    this.input.before(this.element);
    this.sync();
  }

  /** Show what the input holds as one of the three choices. */
  sync() {
    let { mode, field } = readSource(this.input.value);
    if (mode !== NONE) this.pending = "";
    else if (this.pending) mode = this.pending; // nothing is stored for it yet, but it is what the user chose
    if (mode === FIXED) this.lastFixed = this.input.value;
    this.mode.value = mode;
    this.#fillFields(field);
    this.#show(mode);
  }

  #fillFields(stored) {
    const choices = fieldChoices(this.fields, stored);
    this.field.replaceChildren(new Option(t("components.card_field_choice.choose_field"), ""), ...choices.map((c) => new Option(c.missing ? t("components.card_field_choice.field_missing", { name: c.label }) : c.label, c.value)));
    this.field.value = stored;
  }

  #show(mode) {
    this.field.hidden = mode !== CARD;
    this.input.hidden = mode !== FIXED;
  }

  #modeChanged() {
    const mode = this.mode.value;
    this.pending = mode === NONE ? "" : mode;
    this.#show(mode);
    if (mode === FIXED) {
      this.input.value = this.lastFixed; // what was typed before, else empty: nothing is stored until something is typed
      this.input.focus();
      if (!this.lastFixed) return;
    }
    if (mode === CARD && !this.field.value) return this.field.focus(); // nothing is stored until a field is picked
    this.#store();
  }

  /** Write the choice into the input and let its own saving see it. */
  #store() {
    const text = writeSource({ mode: this.mode.value, field: this.field.value, text: this.input.value });
    this.#announce(text);
  }

  #announce(text) {
    this.input.value = text;
    this.input.dispatchEvent(new Event("input", { bubbles: true }));
    this.input.dispatchEvent(new Event("change", { bubbles: true }));
    // a text field saves when it is left or settled with Enter (editor/persist-policy.js); a choice is settled the moment it is made
    this.input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  }
}
