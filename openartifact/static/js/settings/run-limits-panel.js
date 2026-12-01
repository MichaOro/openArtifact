/* Settings > Personal > Execution: the run limits (steps, time, items of a list, rounds of a Repeat, the files of the Workbench), saved together with an explicit Save (the numbers are one request, so
 * they do not follow the auto-save of the form view). The server checks the bounds and has the last word. */
import { request } from "../http.js";
import { t } from "../i18n.js";

const FIELDS = ["max_steps", "time_limit_minutes", "list_max_items", "loop_max_rounds", "workbench_max_files", "workbench_max_file_kib", "workbench_max_total_kib"];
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
    this.form.addEventListener("input", () => {
      this.status.textContent = "";
      this.#fail(null);
      this.#sync();
    });
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.#save();
    });
  }

  #show(limits) {
    this.saved = limits;
    for (const name of FIELDS) this.form.elements.namedItem(name).value = String(limits[name]);
    this.form.querySelector("[data-concurrent]").textContent = String(limits.max_concurrent_runs);
    this.#sync();
  }

  #values() {
    return Object.fromEntries(FIELDS.map((name) => [name, Number(this.form.elements.namedItem(name).value)]));
  }

  /** Save is possible when something changed. */
  #sync() {
    const now = this.#values();
    this.submit.disabled = !this.saved || FIELDS.every((name) => now[name] === this.saved[name]);
  }

  #fail(message) {
    this.error.textContent = message ?? "";
    this.error.hidden = !message;
  }

  async load() {
    try {
      this.#show(await request(URL));
    } catch {
      this.banner.show(t("settings.run_limits_page.run_limits_could_not_be"), { retry: true });
    }
  }

  /** Another tab changed them (`settings.changed`): shown unless this form has changes of its own. */
  show(limits) {
    if (this.submit.disabled) this.#show(limits);
  }

  async #save() {
    if (this.submit.disabled) return;
    const body = this.#values();
    if (FIELDS.some((name) => !Number.isInteger(body[name]))) {
      this.#fail(t("settings.run_limits_page.enter_whole_numbers"));
      return;
    }
    this.submit.disabled = true;
    this.status.textContent = t("editor.setting_controls.saving");
    try {
      this.#show(await request(URL, { method: "PUT", body: JSON.stringify(body) }));
      this.status.textContent = t("settings.run_limits_page.saved_executions_start_from_now");
    } catch (problem) {
      this.status.textContent = "";
      this.#fail(Object.values(problem.fieldErrors ?? {})[0] ?? problem.detail ?? problem.message);
      this.#sync();
    }
  }
}
