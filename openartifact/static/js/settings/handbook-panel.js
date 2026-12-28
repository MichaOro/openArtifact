/* Settings > Personal > Assistant > Handbook (card #283, ADR-124 addendum): the state of the handbook the assistant reads, the button
 * *Update handbook* (the only thing that ever fetches it: nothing runs by itself), the result of the last update and the fixed source as
 * plain text. There is nothing to set: the source is in the code. The routes are browser-only (`/api/settings/handbook`). */
import { request } from "../http.js";
import { t } from "../i18n.js";
import { factRows, resultLine, sourceLine } from "./handbook-model.js";

const URL = "/api/settings/handbook";

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

export class HandbookPanel {
  /**
   * @param {HTMLElement} root the section with `[data-handbook-panel]`
   * @param {{banner: import("../components/alert-bar.js").AlertBar}} options the page's alert bar (a failed load)
   */
  constructor(root, { banner }) {
    const part = (name) => root.querySelector(`[data-handbook-${name}]`);
    this.facts = part("facts");
    this.result = part("result");
    this.update = part("update");
    this.status = part("status");
    this.source = part("source");
    this.error = part("error");
    this.banner = banner;
    this.update.addEventListener("click", () => this.#update());
  }

  /** Reads the data the first time its tab is shown (not when the page opens); later calls do nothing. */
  ensure() {
    if (this.asked) return;
    this.asked = true;
    return this.load();
  }

  /** A retry or a reconnect: reads again what a person has opened already, and asks for nothing of a tab never shown. */
  reloadIfAsked() {
    if (this.asked && !this.loading) return this.load();
  }

  async load() {
    this.loading = true;
    try {
      this.#show(await request(URL));
      this.banner.hideIfShowing(t("settings.handbook.could_not_be_loaded"));
    } catch {
      this.banner.show(t("settings.handbook.could_not_be_loaded"), { retry: true });
    } finally {
      this.loading = false;
    }
  }

  #show(state) {
    this.facts.replaceChildren(...factRows(state).flatMap(([label, value]) => [element("dt", "", label), element("dd", "", value)]));
    const line = resultLine(state.last_result);
    this.result.hidden = !line;
    this.result.textContent = line?.text ?? "";
    this.result.className = line?.kind === "error" ? "st-warning" : "st-fact";
    this.result.dataset.result = state.last_result?.status ?? "";
    this.source.textContent = sourceLine(state);
  }

  #fail(message) {
    this.error.textContent = message;
    this.error.hidden = !message;
  }

  async #update() {
    this.update.disabled = true;
    this.#fail("");
    this.status.textContent = t("settings.handbook.updating");
    try {
      await request(`${URL}/sync`, { method: "POST" });
      this.#show(await request(URL)); // the state and the result as the server keeps them
    } catch (problem) {
      this.#fail(problem.message);
    } finally {
      this.status.textContent = "";
      this.update.disabled = false;
    }
  }
}
