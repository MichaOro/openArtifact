/* Settings > Personal > Execution: the run limits (steps, time, items of a list, rounds of a Repeat, the files of the Workbench) and, in a second
 * column, the sizes (the content length, the size of a value kept whole, the default of a Build Context package, ADR-178) with the operator's facts
 * and the notes of the server. The content length says, while it is typed, how many saved texts a lower value leaves longer (they stay whole). Saved together with an explicit Save (the numbers are one request, so they do not follow the auto-save of the form view). The server checks
 * the bounds and the rules between the sizes and has the last word: its sentence is shown at the size it is about (run-limits-model.js). */
import { describeSize } from "../components/size-model.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { FIELDS, SIZE_FIELDS, editedSince, longerWarning, placeOfError, saveBody } from "./run-limits-model.js";

const URL = "/api/settings/run-limits";

export class RunLimitsPanel {
  /**
   * @param {HTMLElement} root the tab panel with the `[data-run-limits]` form
   * @param {{banner: import("../components/alert-bar.js").AlertBar}} options the page's alert bar (a failed load)
   */
  constructor(root, { banner }) {
    this.form = root.querySelector("[data-run-limits]");
    this.submit = this.form.querySelector("[data-submit]");
    this.status = this.form.querySelector("[data-limits-status]");
    this.error = this.form.querySelector("[data-limits-error]");
    this.banner = banner;
    this.saved = null;
    this.saving = false;
    this.form.addEventListener("input", () => {
      this.status.textContent = "";
      this.#fail(null);
      this.#bound();
      this.#warn();
      this.#sync();
    });
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.#save();
    });
  }

  #field(name) {
    return this.form.elements.namedItem(name);
  }

  /** `kept`: the fields the person went on typing in while a save was on its way: they keep what is typed (the answer is not newer than that). */
  #show(limits, kept = []) {
    this.saved = limits;
    for (const name of FIELDS) if (!kept.includes(name)) this.#field(name).value = String(limits[name]);
    this.form.querySelector("[data-concurrent]").textContent = String(limits.max_concurrent_runs);
    this.form.querySelector("[data-request-bytes]").textContent = describeSize(limits.max_request_bytes);
    this.form.querySelector("[data-inputs-bytes]").textContent = describeSize(limits.run_inputs_max_bytes);
    const notes = limits.notes ?? [];
    const list = this.form.querySelector("[data-size-notes]");
    list.replaceChildren(
      ...notes.map((note) => {
        const item = document.createElement("li");
        item.textContent = note;
        return item;
      }),
    );
    this.form.querySelector("[data-size-notes-block]").hidden = notes.length === 0;
    this.#bound();
    this.#warn();
    this.#sync();
  }

  /** The default of a package is at most the size of a value: the field offers no more than the value size the form holds now. */
  #bound() {
    const most = Number(this.#field("value_max_kib").value);
    if (Number.isInteger(most) && most > 0) this.#field("context_default_kib").max = String(most);
  }

  /** The saved texts the content length in the field leaves longer: said before it is saved, and while they exist after it. */
  #warn() {
    const at = this.form.querySelector('[data-field-warning="content_max_chars"]');
    const warning = longerWarning(this.saved?.long_texts, Number(this.#field("content_max_chars").value));
    at.textContent = warning ?? "";
    at.hidden = !warning;
  }

  #values() {
    return Object.fromEntries(FIELDS.map((name) => [name, Number(this.#field(name).value)]));
  }

  /** Save is possible when something changed. */
  #sync() {
    const now = this.#values();
    this.submit.disabled = !this.saved || FIELDS.every((name) => now[name] === this.saved[name]);
  }

  /** Say what went wrong: at a size field (`field`), or in the form's own line; `null` clears both. */
  #fail(message, field = null) {
    for (const name of SIZE_FIELDS) {
      const at = this.form.querySelector(`[data-field-error="${name}"]`);
      const here = message && field === name;
      at.textContent = here ? message : "";
      at.hidden = !here;
      if (here) this.#field(name).setAttribute("aria-invalid", "true");
      else this.#field(name).removeAttribute("aria-invalid");
    }
    const general = message && !field;
    this.error.textContent = general ? message : "";
    this.error.hidden = !general;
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

  /** The person has typed something that is not saved, or a save is on its way: what arrives unasked does not draw over it. */
  #editing() {
    return Boolean(this.saved) && (this.saving || !this.submit.disabled);
  }

  /** Read from the server. A reconnect or the retry of the banner asks it unasked: not drawn under a person who has typed (it is not saved yet). */
  async load() {
    this.loading = true;
    try {
      const limits = await request(URL);
      if (!this.#editing()) this.#show(limits);
      this.banner.hideIfShowing(t("settings.run_limits_page.run_limits_could_not_be"));
    } catch {
      this.banner.show(t("settings.run_limits_page.run_limits_could_not_be"), { retry: true });
    } finally {
      this.loading = false;
    }
  }

  /** Another tab changed them (`settings.changed`): shown unless this form has changes of its own. */
  show(limits) {
    if (!this.#editing()) this.#show(limits);
  }

  async #save() {
    if (this.submit.disabled) return;
    const values = this.#values();
    if (FIELDS.some((name) => !Number.isInteger(values[name]))) {
      this.#fail(t("settings.run_limits_page.enter_whole_numbers"));
      return;
    }
    const body = saveBody(values, this.saved);
    this.submit.disabled = true;
    this.saving = true;
    this.status.textContent = t("editor.setting_controls.saving");
    try {
      const answer = await request(URL, { method: "PUT", body: JSON.stringify(body) });
      this.#show(answer, editedSince(values, this.#values())); // what was typed on meanwhile stays: it is not saved yet
      this.status.textContent = t("settings.run_limits_page.saved_executions_start_from_now");
    } catch (problem) {
      this.status.textContent = "";
      const { field, message } = placeOfError(problem, Object.keys(body));
      this.#fail(message, field);
      this.#sync();
    } finally {
      this.saving = false;
    }
  }
}
