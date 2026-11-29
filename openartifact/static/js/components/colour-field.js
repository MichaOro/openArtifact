/* A field for a colour of the owner's own (ADR-071 addendum): the hex text (`#RGB` or `#RRGGBB`) and, beside it, the browser's colour picker, both saying
 * the same colour. Its size and look belong to this component (`.cf`), not to the dialog that uses it.
 *
 *   const field = new ColourField({ value: "#2E7D32", label: "Colour", onChange: (text) => ..., against: () => "#FFFFFF" });
 *   parent.append(field.element);   field.value   field.setValue("#fff")   field.focus()
 *
 * `onChange` gets the text as the user wrote it: the normalised `#RRGGBB` while it is a colour, the raw text while it is not (the field then says how a
 * colour is written, and the server refuses it with the same reason). `against` (optional) names the colour the text will stand on; a text colour
 * that is hard to read there gets a hint with the ratio. */
import { contrast, hexOfCss, normaliseHex, READABLE } from "./colour-model.js";
import { t } from "../i18n.js";

let nextId = 0;

/** The colour an element stands on: the first background of itself or its ancestors that is not transparent (white when there is none). */
export function surfaceColour(element) {
  for (let el = element; el; el = el.parentElement) {
    const hex = hexOfCss(getComputedStyle(el).backgroundColor);
    if (hex) return hex;
  }
  return "#FFFFFF";
}

export class ColourField {
  /**
   * @param {{value?: string, label?: string, onChange?: (text: string) => void, against?: (() => string | null) | null, hint?: string,
   *   labelClass?: string, hideLabel?: boolean}} [options] `labelClass`: the label class of the place the field sits in (the one label look of that
   *   window: `field__label` by default, `rs-rule__label` in the rule editor); `hideLabel`: the text stays for assistive technology only (a row that has
   *   its own caption, like a status value's colour in the settings)
   */
  constructor({ value = "", label = "", onChange = () => {}, against = null, hint = "", labelClass = "field__label", hideLabel = false } = {}) {
    this.onChange = onChange;
    this.against = against;
    const id = `cf-${(nextId += 1)}`;
    this.element = document.createElement("div");
    this.element.className = "cf";
    this.label = Object.assign(document.createElement("label"), {
      className: [labelClass, hideLabel ? "visually-hidden" : ""].filter(Boolean).join(" "),
      htmlFor: `${id}-text`,
      textContent: label,
    });
    this.picker = Object.assign(document.createElement("input"), { type: "color", className: "cf__picker" });
    this.picker.setAttribute("aria-label", t("components.colour_field.picker"));
    this.text = Object.assign(document.createElement("input"), { type: "text", id: `${id}-text`, className: "field__control cf__text", maxLength: 9, autocomplete: "off", spellcheck: false, placeholder: "#2E7D32" });
    this.note = Object.assign(document.createElement("p"), { className: "cf__note", id: `${id}-note` });
    this.note.setAttribute("role", "status");
    this.text.setAttribute("aria-describedby", this.note.id);
    this.hint = hint;
    const row = Object.assign(document.createElement("div"), { className: "cf__row" });
    row.append(this.picker, this.text);
    this.element.append(this.label, row, this.note);
    this.text.addEventListener("input", () => this.#typed());
    this.picker.addEventListener("input", () => {
      this.text.value = this.picker.value.toUpperCase();
      this.#typed();
    });
    this.setValue(value);
  }

  get value() {
    return this.text.value;
  }

  setValue(value) {
    this.text.value = value ?? "";
    this.#show();
  }

  focus() {
    this.text.focus();
  }

  /** Check the contrast again (the colour it stands on may have changed). */
  refresh() {
    this.#show();
  }

  #typed() {
    this.#show();
    const normal = normaliseHex(this.text.value);
    this.onChange(normal ?? this.text.value);
  }

  #show() {
    const normal = normaliseHex(this.text.value);
    const empty = this.text.value.trim() === "";
    this.text.setAttribute("aria-invalid", String(!normal && !empty));
    if (normal) {
      this.picker.value = normal.toLowerCase();
    }
    this.element.classList.toggle("cf--invalid", !normal && !empty);
    if (!normal) {
      this.note.textContent = empty ? this.hint : t("components.colour_field.invalid");
      return;
    }
    const background = this.against?.();
    const ratio = background ? contrast(normal, background) : null;
    this.note.textContent = ratio !== null && ratio < READABLE ? t("components.colour_field.low_contrast", { ratio: ratio.toFixed(1) }) : this.hint;
  }
}
