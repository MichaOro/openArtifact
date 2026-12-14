/* "Where does this text come from?" for a setting that may point at a field of the card a run belongs to (ADR-116, addendum 3): a list with
 * choices, none / a fixed text / from a card field, and for the last one the list of the artifact's fields. Where the setting may also take a value of the run
 * (`options.inputs`), a fourth, "From the run": the list of the inputs the agent declares; the pipeline maps a step's output to such an input (the mapping of
 * the pipeline node), so the value is what an earlier step computed. Stored as `${input.NAME}`, the reference the engine already resolves. The choice is stored in the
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
import { CARD, FIXED, NONE, RUN, fieldChoices, inputChoices, readSource, writeSource } from "./card-field-choice-model.js";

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
   * @param {(() => {name: string}[])|null} [options.inputs] the inputs of the run the setting may read; given, "From the run" is offered (read again when its list opens)
   */
  constructor(input, { label = "", load = listFields, inputs = null } = {}) {
    this.input = input;
    this.fields = [];
    this.inputs = inputs;
    this.lastFixed = "";
    this.pending = ""; // a choice that has no stored value yet (a card field not picked, a fixed text not typed): it stays while the input is empty
    this.element = element("div", "card-field-choice");
    this.mode = element("select", "field__control card-field-choice__mode");
    this.mode.setAttribute("aria-label", t("components.card_field_choice.source_of", { label }));
    this.mode.append(new Option(t("components.card_field_choice.none"), NONE), new Option(t("components.card_field_choice.fixed"), FIXED), new Option(t("components.card_field_choice.card"), CARD));
    if (inputs) this.mode.append(new Option(t("components.card_field_choice.run"), RUN));
    this.field = element("select", "field__control card-field-choice__field");
    this.label = label;
    this.field.setAttribute("aria-label", t("components.card_field_choice.field_of", { label }));
    this.element.append(this.mode, this.field);
    this.mode.addEventListener("change", () => this.#modeChanged());
    this.field.addEventListener("change", () => this.#store());
    // the inputs are declared elsewhere on the page and may change while the list is closed: it is read again when it is opened
    this.field.addEventListener("focus", () => this.mode.value === RUN && this.#fillFields(this.field.value));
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
    this.#fillFields(field, mode);
    this.#show(mode);
  }

  #fillFields(stored, mode = this.mode.value) {
    const run = mode === RUN;
    const choices = run ? inputChoices(this.inputs?.() ?? [], stored) : fieldChoices(this.fields, stored);
    const none = run ? t("components.card_field_choice.choose_input") : t("components.card_field_choice.choose_field");
    const gone = (name) => (run ? t("components.card_field_choice.input_missing", { name }) : t("components.card_field_choice.field_missing", { name }));
    this.field.replaceChildren(new Option(none, ""), ...choices.map((c) => new Option(c.missing ? gone(c.label) : c.label, c.value)));
    this.field.value = stored;
  }

  #show(mode) {
    this.field.hidden = mode !== CARD && mode !== RUN;
    this.field.setAttribute("aria-label", (mode === RUN ? t("components.card_field_choice.input_of", { label: this.label }) : t("components.card_field_choice.field_of", { label: this.label })));
    this.input.hidden = mode !== FIXED;
  }

  #modeChanged() {
    const mode = this.mode.value;
    this.pending = mode === NONE ? "" : mode;
    if (mode === CARD || mode === RUN) this.#fillFields("", mode); // the list of the other kind of value is no list for this one
    this.#show(mode);
    if (mode === FIXED) {
      this.input.value = this.lastFixed; // what was typed before, else empty: nothing is stored until something is typed
      this.input.focus();
      if (!this.lastFixed) return;
    }
    if ((mode === CARD || mode === RUN) && !this.field.value) return this.field.focus(); // nothing is stored until a field is picked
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
