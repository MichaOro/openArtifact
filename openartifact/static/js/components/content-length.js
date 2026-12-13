/* The length of a content text under its field (ADR-178 addendum 4): a card's text, a comment, an agent's prompt. The field has no `maxlength`, which
 * would cut a paste without a word; from nine tenths of the length on this line says how long the text is against the content length in effect
 * (`140,000 / 150,000 characters`) and, when it is longer, the sentence that names the setting. The form asks `problem()` before it sends: the
 * line then becomes an alert (said again to a screen reader) and the form does not send; the server checks the same length and has the last word. Rules in content-length-model.js, the length from limits.js.
 *
 *   const length = new ContentLength(textarea, { after: bar.element });   // the line after the textarea (or after what follows it)
 *   length.refresh();                                                      // after the value was set by code (no input event)
 *   const sentence = length.problem();                                     // null when the text fits */
import { isShown, lengthLine, measure, tooLongSentence } from "./content-length-model.js";

export class ContentLength {
  /**
   * @param {HTMLTextAreaElement|HTMLInputElement} control the field of the text
   * @param {{after?: Element}} [options] `after`: the element the line follows (default: the field)
   */
  constructor(control, { after = control } = {}) {
    this.control = control;
    this.element = document.createElement("p");
    this.element.className = "field__meta content-length";
    this.element.dataset.contentLength = "";
    if (control.id) {
      this.element.id = `${control.id}-length`;
      const described = (control.getAttribute("aria-describedby") ?? "").split(/\s+/).filter(Boolean);
      control.setAttribute("aria-describedby", [...described, this.element.id].join(" "));
    }
    after.after(this.element);
    control.addEventListener("input", () => this.refresh());
    this.refresh();
  }

  /** Count again and show it from nine tenths of the length on (a short text has no line). */
  refresh() {
    const state = measure(this.control.value);
    this.element.textContent = lengthLine(state);
    this.element.hidden = !isShown(state);
    this.element.classList.toggle("is-over", state.over);
    if (!state.over) this.element.removeAttribute("role");
    return state;
  }

  /** The sentence that refuses the text when it is longer than the content length (the line says it as an alert), else null. */
  problem() {
    const state = this.refresh();
    if (!state.over) return null;
    const sentence = tooLongSentence(state.length, state.most);
    this.element.setAttribute("role", "alert");
    this.element.textContent = "";
    this.element.textContent = sentence; // set again: an alert is announced when its text changes
    return sentence;
  }
}
