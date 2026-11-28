/* The line under a field that takes the number of a card (ADR-111 add. 1): it shows what the number points at, so the user sees that the
 * mapping worked. "#12 · Title of the card" (the title is cut to one line; an archived card carries the chip "Archived"), "No card with this
 * number" in the error tone, and for a text that is not a plain number (a ${node...} reference) the quiet hint that it is resolved when the
 * pipeline runs: nothing is looked up for it. The words and the rules are card-ref-model.js; this file asks the cards API (one read of a
 * card by its number, archived or not) and draws. It saves nothing: a lookup after a pause in typing (never on every keystroke), the
 * answer of an earlier text is dropped when a later one has been asked.
 *
 *   const ref = new CardReference();  field.append(ref.element);  input.addEventListener("input", () => ref.show(input.value));
 *
 * One component for every place that takes a card number (the card another card is changed, the parent of a change). */
import { ApiError, request } from "../http.js";
import { t } from "../i18n.js";
import { chip } from "./management-page.js";
import { classify, lineOf } from "./card-ref-model.js";

const PAUSE_MS = 300;

/** The card with this number, as the line needs it. 404: no such card; any other failure: unknown. */
async function lookupCard(number) {
  try {
    const card = await request(`/api/tasks/${number}`);
    return { found: true, title: card.title, archived: Boolean(card.archived_at) };
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return { found: false };
    return "failed";
  }
}

export class CardReference {
  /** @param {{lookup?: (number: number) => Promise<object|string>, pause?: number}} [options] the stand-ins of a test */
  constructor({ lookup = lookupCard, pause = PAUSE_MS } = {}) {
    this.lookup = lookup;
    this.pause = pause;
    this.token = 0;
    this.timer = 0;
    this.cache = new Map();
    this.element = document.createElement("p");
    this.element.className = "card-ref";
    this.element.setAttribute("aria-live", "polite");
    this.element.hidden = true;
  }

  /** The text is what the field holds now. */
  show(text) {
    window.clearTimeout(this.timer);
    this.token += 1;
    const token = this.token;
    const what = classify(text);
    if (what.kind !== "number") {
      this.draw(text, null);
      return;
    }
    if (this.cache.has(what.number)) {
      this.draw(text, this.cache.get(what.number));
      return;
    }
    this.draw(text, null);
    this.timer = window.setTimeout(async () => {
      const result = await this.lookup(what.number);
      if (result !== "failed") this.cache.set(what.number, result);
      if (token === this.token) this.draw(text, result);
    }, this.pause);
  }

  /** Forget what was looked up (a card may have been made, renamed or archived since). */
  forget() {
    this.cache.clear();
  }

  draw(text, result) {
    const line = lineOf(text, result);
    this.element.hidden = line.tone === "none";
    this.element.classList.toggle("is-error", line.tone === "error");
    this.element.dataset.state = line.key;
    this.element.replaceChildren();
    if (line.tone === "none") return;
    if (line.key === "found") {
      const title = document.createElement("span");
      title.className = "card-ref__title";
      title.textContent = t("components.card_ref.found", { number: line.number, title: line.title });
      title.title = line.title;
      this.element.append(title);
      if (line.archived) this.element.append(chip(t("components.card_ref.archived")));
      return;
    }
    this.element.textContent = t(`components.card_ref.${line.key}`, { number: line.number ?? "" });
  }
}
