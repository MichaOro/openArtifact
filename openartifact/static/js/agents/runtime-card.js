/* The runtime card of the agent editor (ADR-116, addendum 2): the select of the runtime first, then, for an external one, its settings
 * as the optional settings of the other cards (components/settings-group.js: a setting that is not added is "not set"). The lists
 * (runtimes, providers, model suggestions) come from the server's one registry; nothing here knows a provider by name but through them.
 *
 * The Model source (ADR-184, 5.2) is the one choice that says which settings of the model apply: a provider that is maintained in the application
 * (`provider_id`, then one of its enabled models), the own connection (provider, secret and address, as before) or, for a runtime that has a keyless
 * provider, its free models. It is not stored: `provider_id` set is the first, the keyless provider the third (runtime-model.js `sourceOf`). The
 * settings of the sources that are not chosen are not offered, and a source change drops them, so the server never gets two ways at once. */
import { CardFieldChoice } from "../components/card-field-choice.js";
import { runInputsOf } from "../components/card-field-choice-model.js";
import { Combobox } from "../components/combobox.js";
import { SettingsGroup, choiceSetting, numberSetting } from "../components/settings-group.js";
import { t } from "../i18n.js";
import { usableModels } from "./model.js";
import {
  EXTERNAL_KEYS,
  INTERNAL,
  CHOICE_FREE,
  CHOICE_OWN,
  SOURCE_FREE,
  SOURCE_MAINTAINED,
  SOURCE_OWN,
  installNotice,
  isExternal,
  hasChoice,
  interfaceLabel,
  keylessProvider,
  needsGateway,
  openRouterSecret,
  providerChoices,
  providerLabel,
  providersOf,
  runtimeChoices,
  sourceOf,
  suggestionsOf,
} from "./runtime-model.js";
import { el } from "./view.js";

/** What each model source starts with (added when it is chosen) and the settings of the other sources it drops. */
const STARTS = { [SOURCE_MAINTAINED]: ["model"], [SOURCE_OWN]: ["ext_provider", "model", "ext_secret"], [SOURCE_FREE]: ["model"] };
const OWN_CONNECTION = ["ext_provider", "ext_secret", "ext_gateway"];
const DROPS = { [SOURCE_MAINTAINED]: OWN_CONNECTION, [SOURCE_OWN]: [], [SOURCE_FREE]: OWN_CONNECTION };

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
 * string, `${card.NAME}` for a field (and, where `inputs` is given, `${input.NAME}` for a value of the run), so a stored address or a hand-typed reference reads back unchanged. */
const sourceSetting = (key, label, { hint = "", placeholder = "", fallback = "", inputs = null } = {}) => {
  const plain = textSetting(key, label, { hint, placeholder, fallback });
  return {
    ...plain,
    create() {
      const box = el("div", "source-row"); // the source list and its value control side by side in one row (css/components.css)
      const input = plain.create();
      input.setAttribute("aria-label", label); // the label of the row names the box, which is no form control
      box.append(input);
      box.input = input;
      box.source = new CardFieldChoice(input, { label, inputs });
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
   * @param {{onChange: () => void, inputs?: () => {name: string, source?: string}[]}} hooks called when the user changed something of the card; `inputs`: the inputs the agent
   *   declares (the repository may take its value from one: "From the run"); `loadModels(id)`: reads the models of a provider of the application (the list holds
   *   its rows without them) and resolves when they are on the row
   */
  constructor(root, { onChange, inputs = () => [], loadModels = async () => {} }) {
    this.root = root;
    this.loadModels = loadModels;
    this.onChange = onChange;
    this.declaredInputs = inputs;
    this.catalog = null;
    this.secrets = [];
    this.gitTokens = []; // the GitHub credentials a run may clone and push with
    this.providers = [];
    this.statuses = [];
    this.source = SOURCE_MAINTAINED; // the model source in effect (not stored: see the header)
    this.providerId = ""; // the maintained provider chosen in the Provider select (not a setting of the group: the select is the card's own)
    this.config = null; // what load() was given, to settle again when the catalog comes later
    this.select = root.querySelector("[data-runtime-select]");
    this.sourceField = root.querySelector("[data-model-source-field]");
    this.sourceSelect = root.querySelector("[data-model-source-select]");
    this.notice = root.querySelector("[data-runtime-notice]");
    this.group = new SettingsGroup(root, this.#settings(), {
      onChange: () => this.onChange(),
      onAdd: (key, control) => this.#wire(key, control),
    });
    this.select.addEventListener("change", () => this.#runtimeChanged());
    this.sourceSelect.addEventListener("change", () => this.#sourceChanged(this.sourceSelect.value));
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
    if (catalog && this.config && this.settleOnCatalog) {
      this.settleOnCatalog = false;
      this.load(this.config); // the configuration came first: the model source needs the catalog to be told (a runtime's keyless provider)
      return;
    }
    this.#refill();
    this.#sync();
  }

  setStatuses(statuses) {
    this.statuses = statuses ?? [];
    this.#sync();
  }

  /** Show the runtime and the external settings of a configuration. */
  load(config) {
    this.config = config;
    this.settleOnCatalog = !this.catalog;
    this.wanted = config.runtime ?? INTERNAL; // the catalog may not be here yet: the select takes it when it is
    this.select.value = this.wanted;
    this.source = sourceOf(this.catalog, config);
    this.providerId = config.provider_id ?? "";
    this.group.load(this.#shown(config));
    this.#refill();
    this.#sync();
  }

  /** The values the card shows of a configuration: the settings of the model source that applies, and for an internal agent none of the provider (that one is not this card's). */
  #shown(config) {
    if (!isExternal(config.runtime)) return { ...config, provider_id: null };
    const none = Object.fromEntries(DROPS[this.source].map((key) => [key, null]));
    return { ...config, ...none, provider_id: null };
  }

  /** The runtime and every external setting (not added: null), and `provider_id`, the maintained provider, which only that model source sets. With the internal runtime the
   * settings are all null; the free models of a runtime are its keyless provider, which is no field of the card. */
  read() {
    const values = this.group.read();
    const external = isExternal(this.runtime);
    const mine = (key) => (external && !DROPS[this.source].includes(key) ? values[key] : null);
    const providerId = external && this.source === SOURCE_MAINTAINED ? this.providerId || null : null;
    const settings = Object.fromEntries(EXTERNAL_KEYS.map((key) => [key, mine(key)]));
    if (external && this.source === SOURCE_FREE) settings.ext_provider = keylessProvider(this.catalog, this.runtime);
    return { runtime: this.runtime, ...settings, provider_id: providerId, model: external ? values.model : null };
  }

  #settings() {
    const own = () => this.source === SOURCE_OWN;
    const runInputs = () => runInputsOf(this.declaredInputs()); // "From the run": the inputs the pipeline maps (not those of the artifact)
    return [
      {
        key: "ext_provider",
        label: t("common.provider"),
        hint: t("agents.runtime.provider_hint"),
        fallback: "",
        when: own,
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
      { key: "ext_secret", label: t("agents.runtime.model_secret"), hint: t("agents.runtime.model_secret_hint"), fallback: t("agents.runtime.model_secret_default"), when: own, create: () => el("select", "field__control"), read: (select) => select.value || null, write: (select, value) => this.#chooseSecret(select, value) },
      { ...textSetting("ext_gateway", t("agents.runtime.gateway"), { hint: t("agents.runtime.gateway_hint"), placeholder: "https://models.example.org", fallback: t("agents.runtime.gateway_default") }), when: own },
      sourceSetting("repo", t("agents.runtime.repo"), { hint: t("agents.runtime.repo_hint"), placeholder: "owner/repository", fallback: t("agents.runtime.repo_default"), inputs: runInputs }),
      sourceSetting("base", t("agents.runtime.base"), { hint: t("agents.runtime.base_hint"), placeholder: "main", fallback: "main", inputs: runInputs }),
      sourceSetting("branch", t("agents.runtime.branch"), { hint: t("agents.runtime.branch_hint"), placeholder: "export-csv", fallback: t("agents.runtime.branch_default"), inputs: runInputs }),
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
      sourceSetting("target", t("agents.runtime.target"), { hint: t("agents.runtime.target_hint"), placeholder: "integration/export", fallback: t("agents.runtime.target_default"), inputs: runInputs }),
      { key: "git_secret", label: t("agents.runtime.git_secret"), hint: t("agents.runtime.git_secret_hint"), fallback: t("agents.runtime.git_secret_default"), create: () => el("select", "field__control"), read: (select) => select.value || null, write: (select, value) => this.#chooseSecret(select, value) },
      { ...yesNoSetting("bring_in", t("agents.runtime.bring_in"), t("agents.runtime.no"), t("agents.runtime.bring_in_hint")), needs: "target" }, // offered once a Target is added
      yesNoSetting("push", t("agents.runtime.push"), t("agents.runtime.yes"), t("agents.runtime.push_hint")),
      numberSetting("max_turns", t("agents.runtime.max_turns"), { min: 1, max: 200, hint: t("agents.runtime.max_turns_hint"), fallback: t("agents.runtime.max_turns_default") }),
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

  /** The Provider select: the providers of the application (one without the interface of the runtime disabled, with the reason), OpenCode's free models, and an own connection only while the agent has one. A chosen provider that is gone stays, with a note. */
  #fillChoices() {
    const choices = providerChoices(this.catalog, this.runtime, this.providers, this.source);
    const select = this.sourceSelect;
    const selectable = choices.some((c) => !c.disabled);
    select.replaceChildren(new Option(selectable ? t("agents.runtime.choose_provider") : t("agents.runtime.maintained_none", { interface: interfaceLabel(this.catalog, this.runtime) }), ""));
    for (const choice of choices) {
      const option = new Option(choice.text, choice.value);
      option.disabled = choice.disabled;
      select.append(option);
    }
    const current = this.#choiceValue();
    if (current && !choices.some((c) => c.value === current)) select.append(new Option(`${this.providerId} ${t("agents.runtime.provider_unknown")}`, current));
    select.value = current;
    this.sourceField.hidden = !hasChoice(this.catalog, this.runtime, this.source);
  }

  /** The value of the Provider select for the source in effect. */
  #choiceValue() {
    if (this.source === SOURCE_FREE) return CHOICE_FREE;
    if (this.source === SOURCE_OWN) return CHOICE_OWN;
    return this.providerId;
  }

  /** The model suggestions of the source: the enabled models of the maintained provider, the models of the own provider (all of the runtime's while none is chosen) or the free ones. */
  #fillSuggestions(host) {
    let names;
    if (this.source === SOURCE_MAINTAINED) names = usableModels(this.providers.find((p) => p.id === this.providerId));
    else {
      const provider = this.source === SOURCE_FREE ? keylessProvider(this.catalog, this.runtime) : this.group.control("ext_provider")?.value;
      names = provider ? suggestionsOf(this.catalog, this.runtime, provider) : providersOf(this.catalog, this.runtime).flatMap((p) => p.models);
    }
    host.box.setOptions(names.map((value) => ({ value, label: value })));
  }

  #refill() {
    this.#fillChoices();
    for (const key of ["ext_provider", "model", "ext_secret", "git_secret"]) {
      const control = this.group.control(key);
      if (!control) continue;
      if (key === "ext_provider") this.#fillProviders(control);
      else if (key === "model") this.#fillSuggestions(control);
      else this.#chooseSecret(control, control.value);
    }
  }

  /** A maintained provider was chosen: its enabled models are the suggestions, and its default model fills an empty model. */
  #providerPicked() {
    const model = this.group.control("model");
    if (model) {
      this.#fillSuggestions(model);
      const provider = this.providers.find((p) => p.id === this.providerId);
      if (!model.box.value && provider?.default_model && usableModels(provider).includes(provider.default_model)) model.box.setText(provider.default_model);
    }
    this.onChange();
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

  /** The runtime was chosen: an external one starts with the settings every run needs of the own connection, so nobody has to add them first; the model source starts as the own connection. */
  #runtimeChanged() {
    this.wanted = this.runtime;
    this.providerId = "";
    this.source = sourceOf(this.catalog, { runtime: this.runtime }); // the provider is the first choice; only a runtime that cannot use the providers of the application starts with its own connection
    this.#drop();
    this.#sync();
    if (isExternal(this.runtime)) this.#start();
    this.onChange();
  }

  /** The model source was chosen: the settings of the others go, those of this one are added. The model is another one with another source, so it starts again. */
  async #sourceChanged(value) {
    const source = value === CHOICE_FREE ? SOURCE_FREE : value === CHOICE_OWN ? SOURCE_OWN : SOURCE_MAINTAINED;
    if (source === SOURCE_MAINTAINED && value) {
      await this.loadModels(value); // the suggestions are its models
      if (this.sourceSelect.value !== value) return; // another choice came while they were read
    }
    if (source === this.source && source === SOURCE_MAINTAINED) {
      this.providerId = value; // another provider of the application: the models follow, the model stays unless it is empty
      this.#providerPicked();
      this.#sync();
      return;
    }
    this.source = source;
    this.providerId = source === SOURCE_MAINTAINED ? value : "";
    this.#drop();
    this.group.control("model")?.box.setText("");
    this.#start();
    this.group.refresh(); // what the menu offers follows the source
    this.#sync();
    this.sourceSelect.focus();
    this.onChange();
  }

  /** The settings of the sources that are not in effect go. */
  #drop() {
    for (const key of DROPS[this.source]) if (this.group.has(key)) this.group.remove(key);
  }

  /** The settings the source in effect starts with, with what is known of them: the first provider of the runtime, the first model. */
  #start() {
    for (const key of STARTS[this.source]) if (!this.group.has(key)) this.group.add(key);
    const provider = this.group.control("ext_provider");
    if (provider) {
      const known = providersOf(this.catalog, this.runtime).map((p) => p.key);
      if (!known.includes(provider.value)) provider.value = known[0] ?? "";
    }
    this.#refill();
    const model = this.group.control("model");
    if (model && !model.box.value && this.source !== SOURCE_MAINTAINED) {
      const first = this.#suggestions()[0];
      if (first) model.box.setText(first);
    }
  }

  #suggestions() {
    const provider = this.source === SOURCE_FREE ? keylessProvider(this.catalog, this.runtime) : this.group.control("ext_provider")?.value;
    return provider ? suggestionsOf(this.catalog, this.runtime, provider) : [];
  }

  /** The settings show while an external runtime applies; the notice while its CLI is not installed. */
  #sync() {
    const external = isExternal(this.runtime);
    this.group.fields.hidden = !external;
    this.group.addButton.hidden = !external;
    this.#fillChoices();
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
