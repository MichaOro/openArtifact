/* The "Status" area of the board's settings (ADR-097): the title of the field and its values. Every change is sent at once (like the lanes) and
 * the answer, the whole list, is drawn again; the dialog's Save belongs to the rules and is not needed here.
 *
 * A row: the grip (drag the row, or ArrowUp / ArrowDown on the grip: `sortable.js`), the tone as a dot, the name (click to rename), the tone, "Show on card" (whether the board draws a chip for the value on a card), "Default" (the value a new card gets), and the bin, which is
 * greyed with the reason while a card or a rule uses the value or the value is the default. The last row adds a value. */
import { Checkbox } from "../components/checkbox.js";
import { InlineName } from "../components/inline-name.js";
import { Sortable } from "../components/sortable.js";
import { icon } from "../components/icons.js";
import { applyTone } from "./card-marks.js";
import { toneChoice } from "./tone-choice.js";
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
    states.states.forEach((state) => rows.append(this.#row(state)));
    new Sortable(rows, { handle: ".st-grip", onMove: (from, to) => this.#moved(from, to) });

    this.error.hidden = true;
    this.root.replaceChildren(make("p", "field__help", t("states.intro")), title, hint, rows, this.#adder(), this.error);
  }

  #row(state) {
    const row = make("li", "st-row");
    row.dataset.stateId = state.id;
    const dot = make("span", "st-row__dot");
    applyTone(row, state);
    applyTone(dot, state);
    dot.setAttribute("aria-hidden", "true");
    const name = make("span", "st-row__name", state.name);
    new InlineName(name, { label: t("states.name_label"), maxLength: 40, keepOpenOnError: true, onCommit: (value) => this.#typed(() => updateState(state.id, { name: value })) });

    const { select: tone, colour } = toneChoice({
      tone: state.tone,
      hex: state.hex,
      selectClass: "st-row__tone",
      selectLabel: t("states.tone_label", { name: state.name }),
      colourLabel: t("states.colour_label", { name: state.name }),
      save: (changes) => this.#send(() => updateState(state.id, changes)),
    });

    const show = new Checkbox({
      label: t("states.show_on_card"),
      ariaLabel: t("states.show_on_card_label", { name: state.name }),
      checked: state.show_on_card,
      className: "st-row__show",
      inputClass: "st-row__show-input",
      size: "md",
      onChange: (on) => this.#send(() => updateState(state.id, { show_on_card: on })),
    });

    const radio = make("label", "st-row__default");
    const input = Object.assign(document.createElement("input"), { type: "radio", name: "state-default", checked: state.is_default });
    input.setAttribute("aria-label", t("states.default_label", { name: state.name }));
    input.addEventListener("change", () => this.#send(() => updateState(state.id, { default: true })));
    radio.append(input, make("span", "", t("states.default")));

    const grip = make("button", "icon-button icon-button--sm st-grip");
    grip.type = "button";
    grip.setAttribute("aria-label", t("states.grip_label", { name: state.name }));
    grip.title = t("states.grip_label", { name: state.name });
    grip.append(icon("grip"));

    const why = whyNotDeletable(state, {
      default: t("states.cannot_delete_default"),
      used: (cards, rules) => t("states.cannot_delete_used", { cards: tn("states.cards", cards), rules: tn("states.rules", rules) }),
    });
    const bin = iconButton("trash", why ?? t("states.delete", { name: state.name }), () => this.#send(() => deleteState(state.id)));
    bin.classList.add("is-danger");
    bin.disabled = why !== null;
    bin.dataset.deleteState = "";

    row.append(grip, dot, name, tone, show.element, radio, bin);
    if (colour) {
      colour.classList.add("st-row__colour");
      row.append(colour);
    }
    return row;
  }

  /** A row was dropped (or moved with the keys) from `from` to `to`: save the new order at once, draw the answer, and keep the focus on the grip. */
  async #moved(from, to) {
    const saved = await this.#send(() => orderStates(movedOrder(this.states.states, from, to - from)));
    if (!saved) {
      const message = this.error.textContent;
      this.load(this.states); // the drop moved the row in the document: show the order the server still has
      this.error.textContent = message;
      this.error.hidden = false;
      return;
    }
    this.root.querySelectorAll(".st-grip")[to]?.focus();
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
