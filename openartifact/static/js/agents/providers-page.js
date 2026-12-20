/* The LLM providers page: the providers with their models, the dialog that tests and saves one, and
 * the switches of the models. A provider is only ever saved after its connection test passed (the
 * server refuses it otherwise); "Test connection" shows the steps of that test without saving. */
import { ActionDialog } from "../components/action-dialog.js";
import { AlertBar } from "../components/alert-bar.js";
import { ConfirmDialog } from "../components/confirm-dialog.js";
import { icon } from "../components/icons.js";
import { Modal } from "../components/modal.js";
import { connectEvents } from "../tasks/events.js";
import { formatTime } from "../tasks/history-format.js";
import { isPlainHttp } from "./model.js";
import { OPENAI_CHAT, fieldsOf, interfaceNames, interfacesFrom, needsHttpConfirmation, offeredAddress } from "./provider-interfaces.js";
import { FIXED_KINDS, firstKind, isFixed, isOffered, isOpenCodeOnly, nameAfterKindChange, shownAddress } from "./provider-kinds.js";
import { addModel, checkProvider, createProvider, deleteModel, deleteProvider, getProvider, listProviderSummary, listSecrets, putSecret, refreshModels, testProvider, updateModel, updateProvider } from "./api.js";
import { chip, el } from "./view.js";
import { t } from "../i18n.js";
import { request } from "../http.js";
import { runSlot } from "../registry.js";
import { BUILTIN_ROW_ACTIONS, BUILTIN_SECTIONS, ROW_ACTIONS_SLOT, SECTIONS_SLOT } from "./providers-slots.js";

const listEl = document.querySelector("[data-provider-list]");
const emptyEl = document.querySelector("[data-provider-empty]");
const banner = new AlertBar();
const confirm = new ConfirmDialog(new Modal(document.getElementById("confirm-modal")));
const KINDS = { openrouter: t("agents.providers_page.openrouter"), openai_compatible: t("agents.providers_page.openai_compatible"), opencode_zen: t("agents.providers_page.opencode_zen") };
/** The names of the interfaces a provider offers (ADR-184). */
const INTERFACES = { [OPENAI_CHAT]: t("providers.interface_openai_chat"), anthropic_messages: t("providers.interface_messages") };

let providers = [];
/** The model tables read so far, by provider id: only a row that is open has one (the list brings the rows without them). */
let modelTables = new Map();
/** Which providers have their model list open, and what is typed into its filter. */
const openModels = new Set();
const filters = new Map();

// ── the dialog ─────────────────────────────────────────────────────────

class ProviderDialog extends ActionDialog {
  constructor(modal) {
    super(modal, t("agents.providers_page.could_not_save_please_try"));
    this.form = this.root.querySelector("form");
    this.result = this.root.querySelector("[data-check-result]");
    this.provider = null;
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.run(() => this.#save());
    });
    this.cancelButton.addEventListener("click", () => this.modal.close());
    this.root.querySelector("[data-test]").addEventListener("click", () => this.run(() => this.#test(), { close: false }));
    this.field("kind").addEventListener("change", () => this.#layout());
    this.field("base_url").addEventListener("input", () => this.#layout());
    this.field("messages_url").addEventListener("input", () => this.#layout());
    this.offer = this.root.querySelector("[data-offer]");
    this.offer.addEventListener("click", () => {
      // the suggestion is only put into the field; it is the user's address once the provider is saved (the test proves it first)
      this.field("messages_url").value = this.offer.dataset.address;
      this.#layout();
      this.field("messages_url").focus();
    });
  }

  field(name) {
    return this.form.elements.namedItem(name);
  }

  /** @param {object|null} provider null: a new one */
  async open(provider = null) {
    this.provider = provider;
    this.form.reset();
    this.setError("");
    this.result.hidden = true;
    this.titleEl.textContent = provider ? t("agents.providers_page.provider_name", { name: provider.name }) : t("providers.new_provider");
    this.field("kind").value = provider?.kind ?? firstKind(providers);
    for (const kind of FIXED_KINDS) this.field("kind").querySelector(`[value="${kind}"]`).disabled = !provider && !isOffered(kind, providers); // there is one of each
    this.field("name").value = provider?.name ?? "";
    this.field("base_url").value = provider && !isFixed(provider.kind) ? provider.base_url : "";
    this.field("secret_name").value = provider?.secret_name ?? "";
    const stated = fieldsOf(provider);
    this.field("messages_url").value = stated.address;
    this.field("messages_key_header").value = stated.keyHeader;
    this.field("allow_http").checked = provider?.allow_http ?? false;
    this.field("is_default").checked = provider?.is_default ?? providers.length === 0;
    this.#layout();
    this.modal.open();
    this.field("name").focus();
    try {
      const names = await listSecrets();
      this.root.querySelector("#pv-secrets").replaceChildren(...names.map((s) => new Option(s.name, s.name)));
    } catch {
      /* without the list the name is typed by hand */
    }
  }

  #layout() {
    const kind = this.field("kind").value;
    const custom = !isFixed(kind);
    const forOpenCode = isOpenCodeOnly(kind);
    for (const part of this.root.querySelectorAll("[data-custom]")) part.hidden = !custom;
    // OpenCode's own service: its fixed address is shown and cannot be typed into, and it is never the default provider (OpenCode uses it, an internal agent does not)
    for (const part of this.root.querySelectorAll("[data-for-opencode]")) part.hidden = !forOpenCode;
    this.root.querySelector("[data-fixed-address]").value = shownAddress(kind);
    this.root.querySelector("[data-default-choice]").hidden = forOpenCode;
    if (forOpenCode) this.field("is_default").checked = false;
    for (const part of this.root.querySelectorAll("[data-only-new]")) part.hidden = Boolean(this.provider) || (part.hasAttribute("data-custom") && !custom);
    const plain = custom && needsHttpConfirmation(this.field("base_url").value, this.field("messages_url").value);
    this.root.querySelector("[data-http-warning]").hidden = !(custom && isPlainHttp(this.field("base_url").value));
    this.root.querySelector("[data-http-confirm]").hidden = !plain; // https needs no confirmation, one tick covers every address
    // the interface the address implies is shown as it is, the second one gets the address without /v1 offered to confirm
    this.root.querySelector("[data-openai-address]").value = this.field("base_url").value.trim();
    const offered = offeredAddress(this.field("base_url").value, this.field("messages_url").value);
    this.offer.hidden = !offered;
    this.offer.dataset.address = offered;
    this.offer.textContent = offered ? t("agents.providers_page.use_address", { address: offered }) : "";
    // a new provider of a fixed kind is named for the user; the suggestion goes when the kind changes, a name the user typed stays
    if (!this.provider) this.field("name").value = nameAfterKindChange(kind, this.field("name").value);
  }

  /** What the form describes, as the API takes it for a new provider. */
  #values() {
    const custom = !isFixed(this.field("kind").value);
    const models = this.field("models")
      .value.split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
    return {
      kind: this.field("kind").value,
      name: this.field("name").value.trim(),
      base_url: custom ? this.field("base_url").value.trim() : null,
      secret_name: this.field("secret_name").value.trim() || null,
      allow_http: custom && needsHttpConfirmation(this.field("base_url").value, this.field("messages_url").value) && this.field("allow_http").checked,
      interfaces: custom ? interfacesFrom({ address: this.field("messages_url").value, keyHeader: this.field("messages_key_header").value }) : {},
      is_default: this.field("is_default").checked && !isOpenCodeOnly(this.field("kind").value),
      models: custom && !this.provider ? models.map((model_id) => ({ model_id })) : [],
      default_model: custom && !this.provider && models.length ? models[0] : null,
    };
  }

  /** A key typed into the dialog goes to the secret store first; the provider only gets the name. */
  async #storeKey(values) {
    const key = this.field("api_key").value;
    if (!key) return;
    if (!values.secret_name) throw new Error(t("agents.providers_page.name_secret_api_key_stored"));
    await putSecret(values.secret_name, key);
    this.field("api_key").value = "";
  }

  #show(result) {
    const lines = result.steps.map((step) => {
      const line = el("p", "ag-check-step", `${step.ok ? "✓" : "✗"} ${step.message}`);
      line.dataset.ok = String(step.ok);
      return line;
    });
    for (const warning of result.warnings) lines.push(el("p", "ag-warning", warning));
    this.result.replaceChildren(...lines);
    this.result.hidden = false;
  }

  async #test() {
    const values = this.#values();
    if (!values.name) values.name = "test";
    await this.#storeKey(values);
    this.#show(await testProvider(values));
  }

  async #save() {
    const values = this.#values();
    if (!values.name) throw new Error(t("agents.providers_page.please_enter_name"));
    await this.#storeKey(values);
    if (this.provider) {
      const { kind, models, default_model, ...changes } = values; // the kind, the models and the default model are not changed here
      if (isFixed(kind)) {
        delete changes.base_url;
        delete changes.allow_http;
        delete changes.interfaces;
      }
      await updateProvider(this.provider.id, changes);
    } else {
      await createProvider(values);
    }
    await load();
  }
}

const dialog = new ProviderDialog(new Modal(document.getElementById("provider-modal")));

// ── the list ───────────────────────────────────────────────────────────

function tool(text, glyph, onClick, label = text, danger = false) {
  const button = el("button", `button button--ghost button--sm${danger ? " is-danger" : ""}`);
  button.type = "button";
  if (glyph) button.append(icon(glyph));
  button.append(document.createTextNode(text));
  button.setAttribute("aria-label", label);
  button.addEventListener("click", onClick);
  return button;
}

/** Run a request of the page; a refusal is shown in the alert bar, then the list is read again. */
async function act(request, message = "") {
  try {
    await request();
    banner.hide();
    if (message) banner.show(message, { autoHide: 4000 });
  } catch (error) {
    banner.show(error.detail ?? error.message, { autoHide: 12000 });
  }
  await load();
}

function modelRow(provider, model) {
  const row = el("li", "ag-model");
  row.dataset.available = String(model.available);
  row.dataset.modelId = model.model_id;
  const label = el("label");
  const box = Object.assign(el("input", "check"), { type: "checkbox", checked: model.enabled });
  box.setAttribute("aria-label", t("agents.providers_page.use_model_model_id", { model_id: model.model_id }));
  box.addEventListener("change", () => act(() => updateModel(provider.id, model.id, { enabled: box.checked })));
  label.append(box, el("span", "ag-model__id", model.model_id));
  if (model.label && model.label !== model.model_id) label.append(el("span", "ag-model__label", model.label));
  row.append(label);
  if (provider.default_model === model.model_id) row.append(chip(t("common.default"), "accent"));
  else if (model.enabled && model.available) row.append(tool(t("agents.providers_page.make_default"), null, () => act(() => updateProvider(provider.id, { default_model: model.model_id })), t("agents.providers_page.make_model_id_default_model", { model_id: model.model_id })));
  if (!model.available) row.append(chip(t("agents.providers_page.no_longer_listed"), "warn"));
  if (model.source === "manual") {
    row.append(chip(t("agents.providers_page.by_hand")));
    const remove = el("button", "icon-button icon-button--sm is-danger");
    remove.type = "button";
    remove.title = t("agents.providers_page.delete_model");
    remove.setAttribute("aria-label", t("agents.providers_page.delete_model_model_id", { model_id: model.model_id }));
    remove.append(icon("trash"));
    remove.addEventListener("click", () => act(() => deleteModel(provider.id, model.id)));
    row.append(remove);
  }
  return row;
}

/** The model table of a provider: the one read with the list (an open row) or one read now. A row that was closed is read when it is opened. */
async function modelsOf(id) {
  if (!modelTables.has(id)) modelTables.set(id, (await getProvider(id)).models);
  return modelTables.get(id);
}

function modelsBlock(provider) {
  const block = el("details", "ag-models");
  block.open = openModels.has(provider.id);
  const summary = el("summary", "");
  const count = (models) => {
    const enabled = models ? models.filter((m) => m.enabled).length : provider.enabled_model_count;
    summary.textContent = t("agents.providers_page.models_enabled_length_switched", { enabled, length: models ? models.length : provider.model_count });
  };
  count(modelTables.get(provider.id));
  block.append(summary);
  const show = async () => {
    try {
      const models = await modelsOf(provider.id);
      list.replaceChildren(...models.map((model) => modelRow(provider, model)));
      count(models);
      apply();
    } catch {
      modelTables.delete(provider.id); // the next opening asks again
    }
  };
  block.addEventListener("toggle", () => {
    if (!block.open) return openModels.delete(provider.id);
    openModels.add(provider.id);
    if (!modelTables.has(provider.id)) show();
  });
  const tools = el("div", "ag-models__tools");
  const list = el("ul", "ag-model-list");
  list.setAttribute("aria-label", t("agents.providers_page.models_name", { name: provider.name }));
  const filter = Object.assign(el("input", "field__control"), { type: "search", placeholder: t("agents.providers_page.filter_models"), value: filters.get(provider.id) ?? "" });
  filter.setAttribute("aria-label", t("agents.providers_page.filter_models_name", { name: provider.name }));
  const apply = () => {
    const wanted = filter.value.trim().toLowerCase();
    filters.set(provider.id, filter.value);
    for (const row of list.children) row.hidden = wanted !== "" && !row.textContent.toLowerCase().includes(wanted);
  };
  filter.addEventListener("input", apply);
  const filterField = el("div", "field");
  filterField.append(filter);
  tools.append(filterField);
  if (!isFixed(provider.kind)) {
    const name = Object.assign(el("input", "field__control"), { type: "text", placeholder: "model-id", maxLength: 200, autocomplete: "off", spellcheck: false });
    name.setAttribute("aria-label", t("agents.providers_page.model_name_define_by_hand", { name: provider.name }));
    const add = () => name.value.trim() && act(() => addModel(provider.id, { model_id: name.value.trim() }));
    name.addEventListener("keydown", (event) => event.key === "Enter" && add());
    const nameField = el("div", "field");
    nameField.append(name);
    tools.append(nameField, tool(t("agents.providers_page.add_model"), "plus", add, t("agents.providers_page.add_model_name_by_hand", { name: provider.name })));
  }
  block.append(tools, list);
  if (modelTables.has(provider.id)) list.replaceChildren(...modelTables.get(provider.id).map((model) => modelRow(provider, model)));
  apply();
  return block;
}

/** The actions of a provider's row, as the factories of the client slot `openartifact.providers.row-actions` (ADR-131, addendum 23):
 * each returns a function `provider => button`. The keys are those of the server's region (providers-slots.js). */
const rowActionFactories = {
  test: () => (provider) =>
    tool(t("agents.providers_page.test"), "play", () => act(async () => {
      const result = await checkProvider(provider.id);
      if (!result.ok) throw new Error(t("agents.providers_page.test_failed", { message: result.steps.find((s) => !s.ok)?.message ?? "" }));
    }, t("agents.providers_page.connection_name_works", { name: provider.name })), t("agents.providers_page.test_connection_name", { name: provider.name })),
  "refresh-models": () => (provider) =>
    tool(t("agents.providers_page.refresh_models"), "refresh", () => act(() => refreshModels(provider.id), t("agents.providers_page.model_list_up_date")), t("agents.providers_page.fetch_model_list_name_again", { name: provider.name })),
  edit: () => (provider) => tool(t("common.edit"), "pencil", () => dialog.open(provider), t("agents.providers_page.edit_provider_name", { name: provider.name })),
  delete: () => (provider) =>
    tool(t("common.delete"), "trash", () =>
      confirm.open({
        message: t("agents.providers_page.delete_provider_subject_with_its"),
        subject: provider.name,
        onConfirm: async () => {
          await deleteProvider(provider.id);
          await load();
        },
      }), t("agents.providers_page.delete_provider_name", { name: provider.name }), true),
};
if (Object.keys(rowActionFactories).join() !== BUILTIN_ROW_ACTIONS.join()) throw new Error("providers-page.js: the row actions are not the built-in ones of providers-slots.js");
/** What each action of the row is, in the order of the slot (filled before the first list is drawn, below). */
let rowActions = [];

function card(provider) {
  const item = el("li", "ag-provider glass");
  item.dataset.providerId = provider.id;
  const head = el("div", "ag-provider__head");
  const chips = el("span", "ag-chips");
  chips.append(chip(KINDS[provider.kind] ?? provider.kind));
  if (provider.is_default) chips.append(chip(t("agents.providers_page.default_provider"), "accent"));
  if (provider.check_ok === true) chips.append(chip(t("agents.providers_page.connection_tested"), "ok"));
  if (provider.check_ok === false) chips.append(chip(t("agents.providers_page.last_test_failed"), "bad"));
  const tools = el("div", "ag-provider__tools");
  for (const action of rowActions) {
    try {
      const button = action(provider);
      if (button) tools.append(button);
    } catch (problem) {
      console.error("page-modules: an action of a provider's row failed and is skipped", problem); // a module of another distribution never breaks the list
    }
  }
  head.append(el("h3", "ag-provider__name", provider.name), chips, tools);
  const facts = el("dl", "ag-provider__facts");
  const fact = (term, value) => facts.append(el("dt", "", term), el("dd", "", value));
  fact(t("agents.providers_page.address"), provider.base_url);
  fact(t("providers.interfaces"), interfaceNames(provider).map((name) => INTERFACES[name]).join(", "));
  fact("API key", provider.secret_name ? `secret ${provider.secret_name}${provider.secret_exists ? "" : t("agents.providers_page.does_not_exist_requests_will")}` : "none");
  fact(t("agents.providers_page.default_model"), provider.default_model ?? "none");
  if (!isFixed(provider.kind) && needsHttpConfirmation(provider.base_url, provider.interfaces?.anthropic_messages?.base_url)) fact("Unencrypted connection", provider.allow_http ? "confirmed (HTTP)" : "not confirmed"); // https shows nothing
  if (provider.checked_at) fact(t("credentials.last_test"), `${formatTime(provider.checked_at)}: ${provider.check_message ?? ""}`);
  item.append(head, facts, ...provider.warnings.map((warning) => el("p", "ag-warning", warning)), modelsBlock(provider));
  return item;
}

function render() {
  listEl.replaceChildren(...providers.map(card));
  emptyEl.hidden = providers.length > 0;
}

async function load() {
  try {
    const open = [...openModels]; // the rows that are open are read with the list, so they do not jump
    const [rows, ...tables] = await Promise.all([listProviderSummary(), ...open.map((id) => getProvider(id).then((one) => one.models, () => null))]);
    modelTables = new Map(open.flatMap((id, i) => (tables[i] && rows.some((row) => row.id === id) ? [[id, tables[i]]] : [])));
    providers = rows;
    render();
  } catch {
    banner.show(t("agents.providers_page.providers_could_not_be_loaded"), { retry: true });
  }
}

const facade = { t, request, banner, reload: () => load() };
const parts = await runSlot(ROW_ACTIONS_SLOT, { builtins: rowActionFactories, ctx: { ...facade, icon, tool, act } });
rowActions = parts.filter((part) => typeof part.value === "function").map((part) => part.value);
await runSlot(SECTIONS_SLOT, { builtins: Object.fromEntries(BUILTIN_SECTIONS.map((key) => [key, () => undefined])), ctx: facade });

document.querySelector("[data-new-provider]").addEventListener("click", () => dialog.open());
banner.onRetry(load);

let refresh = 0;
connectEvents({
  onClosed: () => {},
  onOpen: () => load(),
  onEvent: (type) => {
    if (type !== "providers.changed" || dialog.modal.isOpen) return;
    clearTimeout(refresh);
    refresh = setTimeout(load, 200);
  },
});
