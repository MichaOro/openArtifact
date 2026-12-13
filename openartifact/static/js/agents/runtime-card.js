/* The runtime card of the agent editor (ADR-116, addendum 2): the select of the runtime first, then, for an external one, its settings
 * as the optional settings of the other cards (components/settings-group.js: a setting that is not added is "not set"). The lists
 * (runtimes, providers, model suggestions) come from the server's one registry; nothing here knows a provider by name but through them. */
import { CardFieldChoice } from "../components/card-field-choice.js";
import { Combobox } from "../components/combobox.js";
import { SettingsGroup, choiceSetting, numberSetting } from "../components/settings-group.js";
import { t } from "../i18n.js";
import { EXTERNAL_KEYS, INTERNAL, installNotice, isExternal, needsGateway, openRouterSecret, providerLabel, providersOf, runtimeChoices, suggestionsOf } from "./runtime-model.js";
import { el } from "./view.js";

const textSetting = (key, label, { hint = "", placeholder = "", fallback = "" } = {}) => ({
  key,
  label,
  hint,
  fallback,
  create() {
    const input = el("input", "field__control");
    Object.assign(input, { type: "text", autocomplete: "off", spellcheck: false, placeholder });
    return input;
  },
  read: (input) => input.value.trim() || null,
  write: (input, value) => (input.value = value ?? ""),
});

/** A text that may point at a card field (repository, base branch, branch): the three-way choice of components/card-field-choice.js above the text. The value stays one
 * string, `${card.NAME}` for a field, so a stored address or a hand-typed reference reads back unchanged. */
const sourceSetting = (key, label, { hint = "", placeholder = "", fallback = "" } = {}) => {
  const plain = textSetting(key, label, { hint, placeholder, fallback });
  return {
    ...plain,
    create() {
      const box = el("div", "");
      const input = plain.create();
      input.setAttribute("aria-label", label); // the label of the row names the box, which is no form control
      box.append(input);
      box.input = input;
      box.source = new CardFieldChoice(input, { label });
      box.source.attach();
      box.focus = () => box.source.mode.focus(); // a div takes no focus of its own: "add setting" lands on the list
      return box;
    },
    read: (box) => plain.read(box.input),
    write: (box, value) => {
      plain.write(box.input, value);
      box.source.sync();
    },
  };
};

const yesNoSetting = (key, label, fallback, hint) => ({
  key,
  label,
  hint,
  fallback,
  create() {
    const select = el("select", "field__control");
    select.append(new Option(t("agents.runtime.yes"), "yes"), new Option(t("agents.runtime.no"), "no"));
    return select;
  },
  read: (select) => select.value === "yes",
  write: (select, value) => (select.value = value === false ? "no" : "yes"),
});

export class RuntimeCard {
  /**
   * @param {HTMLElement} root the card: [data-runtime-select], [data-runtime-notice] and the settings group's markup
   * @param {{onChange: () => void}} hooks called when the user changed something of the card
   */
  constructor(root, { onChange }) {
    this.root = root;
    this.onChange = onChange;
    this.catalog = null;
    this.secrets = [];
    this.gitTokens = []; // the GitHub credentials a run may clone and push with
    this.providers = [];
    this.statuses = [];
    this.select = root.querySelector("[data-runtime-select]");
    this.notice = root.querySelector("[data-runtime-notice]");
    this.group = new SettingsGroup(root, this.#settings(), {
      onChange: () => this.onChange(),
      onAdd: (key, control) => this.#wire(key, control),
    });
    this.select.addEventListener("change", () => this.#runtimeChanged());
    this.#sync();
  }

  get runtime() {
    return this.select.value || INTERNAL;
  }

  /** The catalog (the server's registry), the names of the stored secrets and the OpenArtifact providers: what the choices are made from. */
  setLists({ catalog, secrets, gitTokens, providers }) {
    if (catalog) {
      this.catalog = catalog;
      const keep = this.wanted ?? this.select.value;
      this.select.replaceChildren(...runtimeChoices(catalog).map(([value, text]) => new Option(text, value)));
      this.select.value = keep || INTERNAL;
    }
    if (secrets) this.secrets = secrets;
    if (gitTokens) this.gitTokens = gitTokens;
    if (providers) this.providers = providers;
    this.#refill();
    this.#sync();
  }

  setStatuses(statuses) {
    this.statuses = statuses ?? [];
    this.#sync();
  }

  /** Show the runtime and the external settings of a configuration. */
  load(config) {
    this.wanted = config.runtime ?? INTERNAL; // the catalog may not be here yet: the select takes it when it is
    this.select.value = this.wanted;
    this.group.load(config);
    this.#refill();
    this.#sync();
  }

  /** The runtime and every external setting (not added: null). With the internal runtime the settings are all null. */
  read() {
    const values = this.group.read();
    const external = isExternal(this.runtime);
    return { runtime: this.runtime, ...Object.fromEntries(EXTERNAL_KEYS.map((key) => [key, external ? values[key] : null])), model: external ? values.model : null };
  }

  #settings() {
    return [
      {
        key: "ext_provider",
        label: t("common.provider"),
        hint: t("agents.runtime.provider_hint"),
        fallback: "",
        create: () => el("select", "field__control"),
        read: (select) => select.value || null,
        // the lists may not be here yet when a configuration is loaded: the value waits in the control until they are
        write: (select, value) => {
          select.dataset.wanted = value ?? "";
          select.value = value ?? "";
          if (value && select.value !== value) select.append(new Option(value, value));
          select.value = value ?? "";
        },
      },
      {
        key: "model",
        label: t("agents.editor_page.model"),
        hint: t("agents.runtime.model_hint"),
        fallback: t("agents.runtime.model_default"),
        create: () => {
          const host = el("span", "ag-model-box");
          host.box = new Combobox(host, { label: t("agents.editor_page.model"), options: [], freeText: true, placeholder: t("agents.runtime.model_placeholder"), onChange: () => this.onChange() });
          host.box.input.addEventListener("input", () => this.onChange());
          return host;
        },
        read: (host) => host.box.value.trim() || null,
        write: (host, value) => host.box.setText(value ?? ""),
      },
      { key: "ext_secret", label: t("agents.runtime.model_secret"), hint: t("agents.runtime.model_secret_hint"), fallback: t("agents.runtime.model_secret_default"), create: () => el("select", "field__control"), read: (select) => select.value || null, write: (select, value) => this.#chooseSecret(select, value) },
      textSetting("ext_gateway", t("agents.runtime.gateway"), { hint: t("agents.runtime.gateway_hint"), placeholder: "https://models.example.org", fallback: t("agents.runtime.gateway_default") }),
      sourceSetting("repo", t("agents.runtime.repo"), { hint: t("agents.runtime.repo_hint"), placeholder: "https://github.com/owner/name", fallback: t("agents.runtime.repo_default") }),
      sourceSetting("base", t("agents.runtime.base"), { hint: t("agents.runtime.base_hint"), placeholder: "main", fallback: "main" }),
      sourceSetting("branch", t("agents.runtime.branch"), { hint: t("agents.runtime.branch_hint"), placeholder: "export-csv", fallback: t("agents.runtime.branch_default") }),
      {
        ...choiceSetting(
          "branch_missing",
          t("agents.runtime.branch_missing"),
          [
            ["create", t("agents.runtime.branch_missing_create")],
            ["fail", t("agents.runtime.branch_missing_fail")],
          ],
          { hint: t("agents.runtime.branch_missing_hint"), fallback: t("agents.runtime.branch_missing_default"), unset: t("agents.runtime.branch_missing_use_default") },
        ),
        needs: "branch", // offered once a Branch is added (components/settings-group.js)
      },
      sourceSetting("target", t("agents.runtime.target"), { hint: t("agents.runtime.target_hint"), placeholder: "integration/export", fallback: t("agents.runtime.target_default") }),
      { key: "git_secret", label: t("agents.runtime.git_secret"), hint: t("agents.runtime.git_secret_hint"), fallback: t("agents.runtime.git_secret_default"), create: () => el("select", "field__control"), read: (select) => select.value || null, write: (select, value) => this.#chooseSecret(select, value) },
      { ...yesNoSetting("bring_in", t("agents.runtime.bring_in"), t("agents.runtime.no"), t("agents.runtime.bring_in_hint")), needs: "target" }, // offered once a Target is added
      yesNoSetting("push", t("agents.runtime.push"), t("agents.runtime.yes"), t("agents.runtime.push_hint")),
      numberSetting("max_turns", t("agents.runtime.max_turns"), { min: 1, max: 200, hint: t("agents.runtime.max_turns_hint"), fallback: 20 }),
      numberSetting("timeout_seconds", t("agents.runtime.timeout_seconds"), { min: 1, max: 3600, hint: t("agents.runtime.timeout_hint"), fallback: 900, unit: " s" }),
      yesNoSetting("bare", t("agents.runtime.bare"), t("agents.runtime.yes"), t("agents.runtime.bare_hint")),
    ];
  }

  #chooseSecret(select, value) {
    this.#fillSecrets(select);
    if (value && ![...select.options].some((o) => o.value === value)) select.append(new Option(`${value} ${t("agents.runtime.secret_missing")}`, value));
    select.value = value ?? "";
  }

  #fillSecrets(select) {
    const git = select.dataset.field === "git_secret"; // the git token is a credential of the GitHub type, the model key any stored secret
    const names = git ? this.gitTokens : this.secrets;
    select.replaceChildren(new Option(git ? t("agents.runtime.git_secret_none") : t("agents.runtime.model_secret_none"), ""), ...names.map((name) => new Option(name, name)));
  }

  /** A control was just made: fill it from the lists and hear its changes. */
  #wire(key, control) {
    if (key === "ext_secret" || key === "git_secret") this.#fillSecrets(control);
    if (key === "ext_provider") {
      this.#fillProviders(control);
      control.addEventListener("change", () => this.#providerChanged(control.value));
    }
    if (key === "model") this.#fillSuggestions(control);
    if (key !== "model") control.addEventListener("input", () => this.onChange());
    control.addEventListener("change", () => this.onChange());
  }

  #fillProviders(select) {
    const keep = select.value || select.dataset.wanted || "";
    const known = providersOf(this.catalog, this.runtime).map((p) => p.key);
    select.replaceChildren(new Option(t("agents.runtime.choose_provider"), ""), ...known.map((key) => new Option(providerLabel(key), key)));
    if (keep && !known.includes(keep)) select.append(new Option(`${keep} ${t("agents.runtime.provider_unknown")}`, keep));
    select.value = keep;
  }

  #fillSuggestions(host) {
    const provider = this.group.control("ext_provider")?.value;
    const names = provider ? suggestionsOf(this.catalog, this.runtime, provider) : providersOf(this.catalog, this.runtime).flatMap((p) => p.models);
    host.box.setOptions(names.map((value) => ({ value, label: value })));
  }

  #refill() {
    for (const key of ["ext_provider", "model", "ext_secret", "git_secret"]) {
      const control = this.group.control(key);
      if (!control) continue;
      if (key === "ext_provider") this.#fillProviders(control);
      else if (key === "model") this.#fillSuggestions(control);
      else this.#chooseSecret(control, control.value);
    }
  }

  /** The provider changed: the suggestions follow; a provider of a gateway brings the setting for its address; OpenCode with OpenRouter may take the secret of OpenArtifact's own OpenRouter entry. */
  #providerChanged(provider) {
    const model = this.group.control("model");
    if (model) this.#fillSuggestions(model);
    if (needsGateway(this.catalog, this.runtime, provider) && !this.group.has("ext_gateway")) this.group.add("ext_gateway");
    const secret = this.group.control("ext_secret");
    const offered = this.runtime === "opencode" && provider === "openrouter" ? openRouterSecret(this.providers) : null;
    if (offered && secret && !secret.value && this.secrets.includes(offered)) secret.value = offered;
    this.onChange();
  }

  /** The runtime was chosen: an external one starts with the three settings every run needs, so nobody has to add them first. */
  #runtimeChanged() {
    this.wanted = this.runtime;
    this.#sync();
    if (isExternal(this.runtime)) {
      for (const key of ["ext_provider", "model", "ext_secret"]) if (!this.group.has(key)) this.group.add(key);
      const provider = this.group.control("ext_provider");
      const known = providersOf(this.catalog, this.runtime).map((p) => p.key);
      if (provider && !known.includes(provider.value)) provider.value = known[0] ?? "";
      this.#refill();
      const model = this.group.control("model");
      if (model && !model.box.value && provider?.value) {
        const first = suggestionsOf(this.catalog, this.runtime, provider.value)[0];
        if (first) model.box.setText(first);
      }
    }
    this.onChange();
  }

  /** The settings show while an external runtime applies; the notice while its CLI is not installed. */
  #sync() {
    const external = isExternal(this.runtime);
    this.group.fields.hidden = !external;
    this.group.addButton.hidden = !external;
    const text = installNotice(this.catalog, this.runtime, this.statuses);
    this.notice.hidden = !text;
    this.notice.replaceChildren();
    if (text) {
      const item = el("li", "");
      const link = el("a", "", t("agents.runtime.settings_link"));
      link.href = "/settings/personal#runtimes";
      item.append(document.createTextNode(`${text} `), link);
      this.notice.append(item);
    }
    this.root.dispatchEvent(new CustomEvent("runtime-changed", { bubbles: true, detail: { runtime: this.runtime } }));
  }
}
