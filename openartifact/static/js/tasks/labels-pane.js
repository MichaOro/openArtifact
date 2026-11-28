/* The "Labels" area of the board's settings (ADR-098): the labels a card can carry. Every change is sent at once (like the lanes and the status) and
 * the answer, the whole list, is drawn again; the dialog's Save belongs to the rules and is not needed here.
 *
 * A row: the tone as a dot, the name (click to rename), the tone, up and down, and the bin. The bin is greyed with the reason while a rule asks for
 * the label; while cards carry it, a click asks first in the pane itself, naming the number of cards ("Take it off 3 cards and delete it?"). The
 * last row adds a label. */
import { InlineName } from "../components/inline-name.js";
import { icon } from "../components/icons.js";
import { TONES } from "./card-marks.js";
import { deleteKind, movedOrder, whyNotDeletable } from "./label-model.js";
import { addLabel, deleteLabel, orderLabels, updateLabel } from "./label-api.js";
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

export class LabelsPane {
  /**
   * @param {HTMLElement} root the element the pane draws into
   * @param {{onChanged?: (labels: object) => void}} [hooks] called with the whole list after every change that was saved
   */
  constructor(root, { onChanged = () => {} } = {}) {
    this.root = root;
    this.onChanged = onChanged;
    this.labels = null;
    this.asking = null; // the id of the label whose deletion waits for the user's answer
    this.error = make("p", "form-error");
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
    root.replaceChildren();
  }

  /** Draw the list the server answered with. */
  load(labels) {
    this.labels = labels;
    if (this.asking && !labels.labels.some((l) => l.id === this.asking)) this.asking = null;
    const rows = make("ul", "lb-rows");
    const last = labels.labels.length - 1;
    labels.labels.forEach((label, index) => rows.append(this.#row(label, index, last)));
    if (!labels.labels.length) rows.append(make("li", "field__help lb-empty", t("labels.none")));
    this.error.hidden = true;
    this.root.replaceChildren(make("p", "field__help", t("labels.intro")), rows, this.#adder(), this.error);
  }

  #row(label, index, last) {
    const row = make("li", "lb-row");
    row.dataset.labelId = label.id;
    row.dataset.tone = label.tone;
    const dot = make("span", "lb-row__dot");
    dot.setAttribute("aria-hidden", "true");
    const name = make("span", "lb-row__name", label.name);
    new InlineName(name, { label: t("labels.name_label"), maxLength: 24, keepOpenOnError: true, onCommit: (value) => this.#typed(() => updateLabel(label.id, { name: value })) });

    const tone = make("select", "field__control lb-row__tone");
    tone.setAttribute("aria-label", t("labels.tone_label", { name: label.name }));
    for (const value of TONES) tone.append(Object.assign(make("option", "", t(`cards_rules.tone.${value}`)), { value, selected: value === label.tone }));
    tone.addEventListener("change", () => this.#send(() => updateLabel(label.id, { tone: tone.value })));

    const count = make("span", "lb-row__count", tn("states.cards", label.artifact_count));
    const up = iconButton("arrow-up", t("labels.move_up", { name: label.name }), () => this.#send(() => orderLabels(movedOrder(this.labels.labels, index, -1))));
    const down = iconButton("arrow-down", t("labels.move_down", { name: label.name }), () => this.#send(() => orderLabels(movedOrder(this.labels.labels, index, 1))));
    up.disabled = index === 0;
    down.disabled = index === last;

    const why = whyNotDeletable(label, { used: (rules) => t("labels.cannot_delete_used", { rules: tn("states.rules", rules) }) });
    const bin = iconButton("trash", why ?? t("labels.delete", { name: label.name }), () => this.#delete(label));
    bin.classList.add("is-danger");
    bin.disabled = why !== null;
    bin.dataset.deleteLabel = "";

    row.append(dot, name, tone, count, up, down, bin);
    if (this.asking === label.id) {
      const wrap = make("div", "lb-confirm");
      wrap.dataset.labelConfirm = label.id;
      const text = make("p", "ag-warning", t("labels.confirm_delete", { name: label.name, cards: tn("states.cards", label.artifact_count) }));
      text.setAttribute("role", "alert");
      const yes = make("button", "button button--danger button--sm", t("labels.confirm_yes"));
      yes.type = "button";
      yes.dataset.labelConfirmYes = "";
      yes.addEventListener("click", () => this.#send(() => deleteLabel(label.id, true)));
      const no = make("button", "button button--ghost button--sm", t("common.cancel"));
      no.type = "button";
      no.addEventListener("click", () => {
        this.asking = null;
        this.load(this.labels);
      });
      wrap.append(text, yes, no);
      row.append(wrap); // under the row's controls: the row wraps (CSS `.lb-row`)
    }
    return row;
  }

  #delete(label) {
    if (deleteKind(label) === "confirm") {
      this.asking = label.id;
      this.load(this.labels);
      return;
    }
    this.#send(() => deleteLabel(label.id));
  }

  #adder() {
    const form = make("form", "lb-add");
    form.noValidate = true;
    const input = Object.assign(make("input", "field__control lb-add__name"), { type: "text", maxLength: 24, placeholder: t("labels.add_placeholder") });
    input.setAttribute("aria-label", t("labels.add_label"));
    input.dataset.labelAdd = "";
    const button = Object.assign(make("button", "button button--ghost button--sm"), { type: "submit" });
    button.append(icon("plus"), make("span", "", t("labels.add")));
    form.append(input, button);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = input.value.trim();
      if (!name) return;
      if (await this.#send(() => addLabel(name))) this.root.querySelector("[data-label-add]")?.focus();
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
      const labels = await call();
      this.asking = null;
      this.load(labels);
      this.onChanged(labels);
      return true;
    } catch (error) {
      this.error.textContent = error.detail ?? error.message ?? t("labels.could_not_save");
      this.error.hidden = false;
      return false;
    }
  }
}
