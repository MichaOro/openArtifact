/* The "Status" area of the board's settings (ADR-097): the title of the field and its values. Every change is sent at once (like the lanes) and
 * the answer, the whole list, is drawn again; the dialog's Save belongs to the rules and is not needed here.
 *
 * A row: the tone as a dot, the name (click to rename), the tone, "Default" (the value a new card gets), up and down, and the bin, which is
 * greyed with the reason while a card or a rule uses the value or the value is the default. The last row adds a value. */
import { InlineName } from "../components/inline-name.js";
import { icon } from "../components/icons.js";
import { TONES } from "./card-marks.js";
import { movedOrder, whyNotDeletable } from "./state-model.js";
import { addState, deleteState, orderStates, renameStateField, updateState } from "./state-api.js";
import { t, tn } from "../i18n.js";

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

export class StatesPane {
  /**
   * @param {HTMLElement} root the element the pane draws into
   * @param {{onChanged?: (states: object) => void}} [hooks] called with the whole list after every change that was saved
   */
  constructor(root, { onChanged = () => {} } = {}) {
    this.root = root;
    this.onChanged = onChanged;
    this.states = null;
    this.error = make("p", "form-error");
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
    root.replaceChildren();
  }

  /** Draw the list the server answered with. */
  load(states) {
    this.states = states;
    const title = make("div", "st-title");
    title.append(make("span", "field__label", t("states.title_label")));
    const name = make("span", "st-title__name", states.title);
    new InlineName(name, { label: t("states.title_label"), maxLength: 24, keepOpenOnError: true, onCommit: (value) => this.#typed(() => renameStateField(value)) });
    title.append(name);
    const hint = make("p", "field__help", t("states.title_hint"));

    const rows = make("ul", "st-rows");
    const last = states.states.length - 1;
    states.states.forEach((state, index) => rows.append(this.#row(state, index, last)));

    this.error.hidden = true;
    this.root.replaceChildren(make("p", "field__help", t("states.intro")), title, hint, rows, this.#adder(), this.error);
  }

  #row(state, index, last) {
    const row = make("li", "st-row");
    row.dataset.stateId = state.id;
    row.dataset.tone = state.tone;
    const dot = make("span", "st-row__dot");
    dot.setAttribute("aria-hidden", "true");
    const name = make("span", "st-row__name", state.name);
    new InlineName(name, { label: t("states.name_label"), maxLength: 40, keepOpenOnError: true, onCommit: (value) => this.#typed(() => updateState(state.id, { name: value })) });

    const tone = make("select", "field__control st-row__tone");
    tone.setAttribute("aria-label", t("states.tone_label", { name: state.name }));
    for (const value of TONES) tone.append(Object.assign(make("option", "", t(`cards_rules.tone.${value}`)), { value, selected: value === state.tone }));
    tone.addEventListener("change", () => this.#send(() => updateState(state.id, { tone: tone.value })));

    const radio = make("label", "st-row__default");
    const input = Object.assign(document.createElement("input"), { type: "radio", name: "state-default", checked: state.is_default });
    input.setAttribute("aria-label", t("states.default_label", { name: state.name }));
    input.addEventListener("change", () => this.#send(() => updateState(state.id, { default: true })));
    radio.append(input, make("span", "", t("states.default")));

    const up = iconButton("arrow-up", t("states.move_up", { name: state.name }), () => this.#send(() => orderStates(movedOrder(this.states.states, index, -1))));
    const down = iconButton("arrow-down", t("states.move_down", { name: state.name }), () => this.#send(() => orderStates(movedOrder(this.states.states, index, 1))));
    up.disabled = index === 0;
    down.disabled = index === last;

    const why = whyNotDeletable(state, {
      default: t("states.cannot_delete_default"),
      used: (cards, rules) => t("states.cannot_delete_used", { cards: tn("states.cards", cards), rules: tn("states.rules", rules) }),
    });
    const bin = iconButton("trash", why ?? t("states.delete", { name: state.name }), () => this.#send(() => deleteState(state.id)));
    bin.classList.add("is-danger");
    bin.disabled = why !== null;
    bin.dataset.deleteState = "";

    row.append(dot, name, tone, radio, up, down, bin);
    return row;
  }

  #adder() {
    const form = make("form", "st-add");
    form.noValidate = true;
    const input = Object.assign(make("input", "field__control st-add__name"), { type: "text", maxLength: 40, placeholder: t("states.add_placeholder") });
    input.setAttribute("aria-label", t("states.add_label"));
    input.dataset.stateAdd = "";
    const button = Object.assign(make("button", "button button--ghost button--sm"), { type: "submit" });
    button.append(icon("plus"), make("span", "", t("states.add")));
    form.append(input, button);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = input.value.trim();
      if (!name) return;
      if (await this.#send(() => addState(name))) this.root.querySelector("[data-state-add]")?.focus();
    });
    return form;
  }

  /** A change that was typed in place: a refusal rejects, so the editor stays open with the server's words under the field. */
  async #typed(call) {
    if (!(await this.#send(call))) throw new Error(this.error.textContent);
    this.error.hidden = true;
  }

  /** Run one change; draw the answer. A refusal is shown under the list (the server's words) and the list stays as it was. */
  async #send(call) {
    try {
      const states = await call();
      this.load(states);
      this.onChanged(states);
      return true;
    } catch (error) {
      this.error.textContent = error.detail ?? error.message ?? t("states.could_not_save");
      this.error.hidden = false;
      return false;
    }
  }
}
