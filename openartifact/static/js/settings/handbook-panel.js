/* Settings > Personal > Assistant > Handbook (card #283, ADR-124 addendum): the state of the handbook the assistant reads, the button
 * *Update handbook* (the only thing that ever fetches it: nothing runs by itself), the result of the last update and the two settings,
 * repository and branch, with their own Save. The routes are browser-only (`/api/settings/handbook`); the server checks the repository and
 * branch and has the last word: its refusal is shown under the fields. */
import { request } from "../http.js";
import { t } from "../i18n.js";
import { factRows, isDirty, resultLine } from "./handbook-model.js";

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
    this.repository = part("repository");
    this.ref = part("ref");
    this.save = part("save");
    this.saved = part("saved");
    this.error = part("error");
    this.banner = banner;
    this.state = null;
    this.update.addEventListener("click", () => this.#update());
    this.save.addEventListener("click", () => this.#save());
    for (const field of [this.repository, this.ref]) field.addEventListener("input", () => this.#sync());
  }

  async load() {
    try {
      this.#show(await request(URL));
    } catch {
      this.banner.show(t("settings.handbook.could_not_be_loaded"), { retry: true });
    }
  }

  #show(state) {
    this.state = state;
    this.facts.replaceChildren(...factRows(state).flatMap(([label, value]) => [element("dt", "", label), element("dd", "", value)]));
    const line = resultLine(state.last_result);
    this.result.hidden = !line;
    this.result.textContent = line?.text ?? "";
    this.result.className = line?.kind === "error" ? "st-warning" : "st-fact";
    this.result.dataset.result = state.last_result?.status ?? "";
    this.repository.value = state.repository;
    this.ref.value = state.ref;
    this.#sync();
  }

  #sync() {
    this.save.disabled = !this.state || !isDirty({ repository: this.repository.value, ref: this.ref.value }, this.state);
    if (!this.save.disabled) this.saved.textContent = "";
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

  async #save() {
    if (this.save.disabled) return;
    this.save.disabled = true;
    this.#fail("");
    try {
      const body = JSON.stringify({ repository: this.repository.value.trim(), ref: this.ref.value.trim() });
      this.#show(await request(URL, { method: "PUT", body }));
      this.saved.textContent = t("settings.handbook.saved");
    } catch (problem) {
      this.#fail(problem.message);
      this.#sync();
    }
  }
}
