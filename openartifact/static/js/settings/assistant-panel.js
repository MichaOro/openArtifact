/* Settings > Personal > Assistant (ADR-125, cards #265 and #266): the definition of the one assistant (provider, model, tools, write
 * permission, the limits of a session) with an explicit Save, like the run limits (one request, so it does not follow the auto-save of
 * the personal form). The form is the manifest `ui/forms/assistant.yaml` drawn by components/form-view.js; what it chooses from comes
 * from GET /api/settings/assistant/options, the model list follows the provider (settings/assistant-model.js). The system prompt is
 * not here: it is fixed in the code. The server checks everything and has the last word: its refusal is shown at the field. */
import { FormView } from "../components/form-view.js";
import "../components/tool-picker.js"; // registers the widget `tool-picker`
import { request } from "../http.js";
import { t } from "../i18n.js";
import { formValues, githubChoices, isDirty, modelAfterProvider, modelChoices, payloadOf, problemLines, providerChoices, refusalFields, toolChoices, withLimits } from "./assistant-model.js";

const URL = "/api/settings/assistant";

export class AssistantPanel {
  /**
   * @param {HTMLElement} root the tab panel with `[data-assistant-form]`
   * @param {{banner: import("../components/alert-bar.js").AlertBar}} options the page's alert bar (a failed load)
   */
  constructor(root, { banner }) {
    this.host = root.querySelector("[data-assistant-form]");
    this.submit = root.querySelector("[data-assistant-save]");
    this.status = root.querySelector("[data-assistant-status]");
    this.error = root.querySelector("[data-assistant-error]");
    this.problems = root.querySelector("[data-assistant-problems]");
    this.banner = banner;
    this.setting = null;
    this.options = null;
    this.form = null;
    this.submit.addEventListener("click", () => this.#save());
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
      const [setting, options, manifest] = await Promise.all([request(URL), request(`${URL}/options`), this.form ? null : request("/api/forms/assistant")]);
      if (manifest) this.manifest = manifest;
      this.status.dataset.done = "";
      this.#show(setting, options);
    } catch {
      this.banner.show(t("settings.assistant.could_not_be_loaded"), { retry: true });
    } finally {
      this.loading = false;
    }
  }

  /** Another tab saved it (`settings.changed`): shown unless this form has changes of its own. */
  show(setting) {
    if (!this.submit.disabled || !this.setting || !isDirty(formValues(setting), this.setting)) return; // not while editing, and not what this tab just saved
    this.status.dataset.done = "";
    this.#show(setting, this.options);
  }

  #overrides(values) {
    const providers = this.options.providers;
    return {
      provider_id: { options: providerChoices(providers, this.setting.provider_id) },
      model: { options: modelChoices(providers, values.provider_id, values.model) },
      enabled_tools: { options: toolChoices(this.options.tools) },
      github_credential: { options: githubChoices(this.options.github_credentials ?? [], this.setting.github_credential) },
    };
  }

  #show(setting, options) {
    this.setting = setting;
    this.options = options;
    const values = formValues(setting);
    const manifest = withLimits(this.manifest, options.limits);
    const config = { manifest, values, overrides: this.#overrides(values), normalize: (now, key) => this.#normalize(now, key), onChange: () => this.#sync() };
    if (this.form) Object.assign(this.form, { manifest, values, overrides: config.overrides, errors: {} });
    else this.form = new FormView(this.host, config);
    this.form.render();
    const lines = problemLines(options.current);
    this.problems.textContent = lines.join(" ");
    this.problems.hidden = !lines.length;
    this.#fail("");
    this.#sync();
  }

  /** A new provider has other models: the model that was chosen stays only when the new provider has it. */
  #normalize(values, key) {
    if (key === "provider_id") values.model = modelAfterProvider(this.options.providers, values.provider_id, values.model);
    this.form.overrides = this.#overrides(values);
  }

  #sync() {
    const dirty = Boolean(this.setting) && isDirty(this.form.values, this.setting);
    this.submit.disabled = !dirty;
    this.status.textContent = dirty ? t("agents.editor_page.not_saved") : this.status.dataset.done ?? "";
    if (dirty) {
      this.status.dataset.done = "";
      this.#fail("");
    }
  }

  #fail(message) {
    this.error.textContent = message;
    this.error.hidden = !message;
  }

  async #save() {
    if (this.submit.disabled) return;
    this.submit.disabled = true;
    this.status.textContent = t("editor.setting_controls.saving");
    try {
      const saved = await request(URL, { method: "PUT", body: JSON.stringify(payloadOf(this.form.values)) });
      const options = await request(`${URL}/options`); // `current` follows what was saved
      this.status.dataset.done = t("settings.assistant.saved");
      this.#show(saved, options);
    } catch (problem) {
      const { fields, general } = refusalFields(problem, this.form.values);
      this.form.setErrors(fields);
      this.#fail(general);
      this.status.textContent = t("agents.editor_page.not_saved");
      this.submit.disabled = false;
    }
  }
}
