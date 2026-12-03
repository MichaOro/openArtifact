/* The controls of the inspector for the settings of a node, one class per setting type the server
 * describes (GET /api/node-types: integer, number, switch, text, lines, code, select). A control shows the
 * value, saves it through `save(value)` (which resolves to null, or to the message of a refusal) and
 * keeps what the user typed when the save is refused. When a control saves is the policy of persist-policy.js (a text
 * on leaving the field or Enter, a choice when it changes, never on a keystroke). Add a type by subclassing
 * SettingControl and listing it in CONTROLS. */
import { ActionMenu } from "../components/action-menu.js";
import { CardReference } from "../components/card-ref.js";
import { CardFieldChoice } from "../components/card-field-choice.js";
import { Combobox } from "../components/combobox.js";
import { CredentialDialog } from "../components/credential-dialog.js";
import { DurationInput } from "../components/duration-input.js";
import { describeDuration } from "../components/duration-model.js";
import { attachCopy } from "../components/copy-button.js";
import { describeSize } from "../components/size-model.js";
import { SizeInput } from "../components/size-input.js";
import { SchemaFields } from "../components/schema-fields.js";
import { icon } from "../components/icons.js";
import { Modal } from "../components/modal.js";
import { request } from "../http.js";
import { Sortable } from "../components/sortable.js";
import { field } from "./field.js";
import { bindPersist, registerDirty, trackSave } from "./persist-policy.js";
import { addSource, listProblem as sourcesProblem, moveSource, parseNames, removeSource, setOption, specOf, unused } from "./sources-model.js";
import { addChange, available, listProblem, moveChange, removeChange, setPart, specOf as changeSpecOf } from "./changes-model.js";
import { DEFAULT_TREE } from "./conditions-model.js";
import { ConditionsDialog } from "./conditions-dialog.js";
import { summaryOf } from "./conditions-schema.js";
import { displayName } from "./geometry.js";
import { typeOf } from "./node-types.js";
import { listGraphs } from "./api.js";
import { listStages } from "../tasks/api.js";
import { suggestReferences } from "./reference-suggest.js";
import { ReferenceNames } from "./reference-names.js";
import { t, tn } from "../i18n.js";

const INDENT = "  ";
/** What an added size setting starts at: the default output limit of an instance (64 KiB). */
const SIZE_START = 64 * 1024;
const LEAVE_HINT = t("editor.setting_controls.tab_indents_press_escape_then");

/** The one action menu of the "Add …" buttons of this editor (it lives in the page, one instance serves every trigger). */
let sharedAddMenu = null;
const addMenu = () => (sharedAddMenu ??= new ActionMenu());

function element(tag, className, text = null) {
  const el = document.createElement(tag);
  el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

/** Where a setting's value is kept on the node: its own property, or the node's `config` object. */
export function settingValue(node, setting) {
  const stored = setting.stored_in === "config" ? node.config?.[setting.key] : node[setting.key];
  return stored ?? setting.default ?? null;
}

/** What `saved` holds while a control has nothing stored: no value is equal to it. */
const NOT_SAVED = Symbol("not saved");

class SettingControl {
  /**
   * @param {object} setting the server's description of the setting
   * @param {*} value what is stored now
   * @param {(value: *) => Promise<string|null>} save resolves to null, or to why the value was refused
   * @param {{nodes: () => object[], exceptId?: string}|null} suggest the graph's nodes, for the suggestions
   *   of a text that takes references (null: none)
   * @param {{unsaved?: boolean, end?: HTMLElement|null}} [options] `unsaved`: nothing is stored yet (an override being made, an
   *   optional setting just added): `value` is only what the field starts with, and committing it saves it even when it is
   *   the same (Enter on a field is a decision). `end`: what closes the field (the bin of a removable setting): in the label's row,
   *   or after the control of a field whose label is on the control's line, so it never lies over the control
   */
  constructor(setting, value, save, suggest = null, { unsaved = false, end = null } = {}) {
    this.setting = setting;
    this.end = end;
    this.saved = unsaved ? NOT_SAVED : value;
    this.source = suggest; // what the graph offers a control (its nodes, the inputs a placement maps), also for controls that take no suggestions
    this.save = save;
    this.busy = false;
    this.again = false;
    // a text that takes references shows the names of the nodes where the value holds their ids (reference-names.js) and saves the ids
    this.names = suggest && setting.references && this.constructor.suggests ? new ReferenceNames(() => suggest.nodes()) : null;
    this.input = this.createInput(value);
    if (this.names && typeof this.input.value === "string") this.input.value = this.names.display(this.input.value);
    this.input.dataset.focusKey = `setting-${setting.key}`;
    if (this.constructor.kind !== "toggle")
      bindPersist(this.input, this.constructor.kind, (event) => {
        if (event.type === "focusout" && !this.isDirty()) return; // leaving a field nothing was typed in decides nothing
        this.commit();
      });
    this.baseline = this.read();
    this.input.addEventListener("input", () => this.markDirty());
    registerDirty({ isDirty: () => this.isDirty(), commit: () => this.commit(), element: this.input });
    this.suggest = suggest && setting.references && this.constructor.suggests ? suggest : null;
    if (this.suggest) suggestReferences(this.input, this.suggest, { allowSecrets: setting.references === "all", scope: setting.references === "prompt" ? "prompt" : "all" });
    this.element = this.build();
  }

  /** The editable element (an input, a textarea, a select ...). */
  createInput() {
    throw new Error("A control makes its input");
  }

  read() {
    return this.input.value;
  }

  /** The value as the server wants it, or throws a message for the user (not yet worth a request). */
  parse(raw) {
    return raw;
  }

  /** How the control saves (persist-policy.js): "text", "multiline", "choice" or "toggle". */
  static kind = "choice";

  /** Whether the layout puts label and control on one line. */
  static row = false;

  /** Whether the control offers suggestions for ${...} references (text and lines, not code). */
  static suggests = false;

  /** The element inside a composite control the label belongs to (null: the control itself). */
  labelTarget() {
    return null;
  }

  /** Text under the control that is not the setting's own help (null: none). */
  hint() {
    return null;
  }

  build() {
    const box = element("div", "ge-setting");
    // the explanation (the setting's help and the control's own hint) is a tooltip after the label, not text under the field
    const help = [this.setting.help, this.hint()].filter(Boolean).join("\n\n");
    const labelled = field(this.setting.label, this.input, { row: this.constructor.row, help: help || null, end: this.end, labelFor: this.labelTarget(), helpDoc: this.setting.help_doc ?? null });
    const id = (this.labelTarget() ?? this.input).id;
    this.status = element("span", "field__status");
    this.status.id = `${id}-status`;
    this.status.setAttribute("aria-live", "polite");
    this.error = element("p", "field__error");
    this.error.id = `${id}-error`;
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
    this.input.setAttribute("aria-describedby", [this.input.getAttribute("aria-describedby"), this.status.id, this.error.id].filter(Boolean).join(" "));
    box.append(labelled, this.error, this.status);
    return box;
  }

  /** Text typed and not saved yet. */
  isDirty() {
    return (this.constructor.kind === "text" || this.constructor.kind === "multiline") && this.read() !== this.baseline;
  }

  /** The "not saved" marker while text is typed that no request carries yet. */
  markDirty() {
    const dirty = this.isDirty();
    this.element?.classList.toggle("is-dirty", dirty);
    if (this.status) this.status.textContent = dirty ? t("agents.editor_page.not_saved") : "";
  }

  /** The user is done with a value: save it (one request at a time, the latest value wins). */
  commit() {
    return trackSave(this.#drain());
  }

  async #drain() {
    if (this.busy) {
      this.again = true;
      return;
    }
    this.busy = true;
    try {
      do {
        this.again = false;
        await this.#saveCurrent();
      } while (this.again);
    } finally {
      this.busy = false;
    }
  }

  async #saveCurrent() {
    let value;
    try {
      value = this.parse(this.read());
      if (this.names && typeof value === "string") value = this.names.stored(value); // the ids go to the server, what the user reads stays the names
    } catch (error) {
      this.fail(error.message);
      return;
    }
    if (value === this.saved) {
      this.baseline = this.read();
      this.fail(null);
      this.markDirty();
      return;
    }
    this.status.textContent = t("editor.setting_controls.saving");
    const message = await this.save(value);
    if (message) {
      this.fail(message);
      return;
    }
    this.saved = value;
    this.baseline = this.read();
    this.fail(null);
    this.element.classList.remove("is-dirty");
    this.status.textContent = t("agents.editor_page.saved");
  }

  /** Show why a value was not saved (null: clear it). The typed text stays as it is. */
  fail(message) {
    this.error.textContent = message ?? "";
    this.error.hidden = !message;
    if (message) this.input.setAttribute("aria-invalid", "true");
    else this.input.removeAttribute("aria-invalid");
    if (message) this.status.textContent = "";
  }
}

class IntegerControl extends SettingControl {
  static kind = "text";

  createInput(value) {
    const input = element("input", "field__control");
    input.type = "number";
    input.step = "1";
    if (this.setting.minimum != null) input.min = String(this.setting.minimum);
    if (this.setting.maximum != null) input.max = String(this.setting.maximum);
    input.value = String(value ?? "");
    return input;
  }

  parse(raw) {
    const number = Number(raw);
    if (raw.trim() === "" || !Number.isInteger(number)) throw new Error(t("editor.setting_controls.enter_whole_number"));
    return number;
  }
}

/** A whole or decimal number (the bounds are the setting's). */
class NumberControl extends IntegerControl {
  createInput(value) {
    const input = super.createInput(value);
    input.step = "any";
    return input;
  }

  parse(raw) {
    const number = Number(raw);
    if (raw.trim() === "" || Number.isNaN(number)) throw new Error(t("editor.setting_controls.enter_number"));
    return number;
  }
}

class SwitchControl extends SettingControl {
  static kind = "toggle";
  static row = true;

  createInput(value) {
    const toggle = element("button", "ge-switch");
    toggle.type = "button";
    toggle.setAttribute("role", "switch");
    const state = element("span", "ge-switch__state");
    toggle.append(state, element("span", "ge-switch__thumb"));
    this.show = (on) => {
      toggle.setAttribute("aria-checked", String(on));
      state.textContent = on ? "On" : t("components.switch.off");
    };
    this.show(Boolean(value));
    toggle.addEventListener("click", () => this.#flip());
    return toggle;
  }

  read() {
    return this.input.getAttribute("aria-checked") === "true";
  }

  async #flip() {
    if (this.busy) return;
    const before = this.read();
    const wanted = !before;
    this.show(wanted);
    this.busy = true;
    const message = await this.save(wanted);
    this.busy = false;
    if (message) {
      this.show(before);
      this.fail(message);
      return;
    }
    this.saved = wanted;
    this.fail(null);
  }
}

/** *Retry on fail* (ADR-073): the switch on the line of the label, and while it is on the number of tries and the wait between
 * them (a number and a unit, ADR-074). One setting, one value `{enabled, max_tries, wait_ms}` (milliseconds): the switch saves when it
 * flips, the numbers when they are left, a unit when it changes; a value that does not fit says why in plain words and is not sent.
 * Off keeps the numbers; taking the setting away (the bin) is "no retry". An added setting starts on, with the defaults, and is
 * stored at once: a row that shows On and holds nothing would lie. */
class RetryControl extends SettingControl {
  static kind = "toggle";
  static row = true;

  constructor(setting, value, save, suggest = null, options = {}) {
    super(setting, value, save, suggest, options);
    if (options.unsaved) queueMicrotask(() => this.commit());
  }

  createInput(value) {
    const [, , defaultTries] = this.setting.limits.max_tries;
    const [, , defaultWait] = this.setting.limits.wait_ms;
    const stored = value && typeof value === "object" ? value : {};
    this.tries = element("input", "field__control");
    this.tries.type = "number";
    this.tries.step = "1";
    this.tries.min = String(this.setting.limits.max_tries[0]);
    this.tries.max = String(this.setting.limits.max_tries[1]);
    this.tries.value = String(stored.max_tries ?? defaultTries);
    this.tries.dataset.focusKey = `setting-${this.setting.key}-tries`;
    this.tries.addEventListener("input", () => this.markDirty());
    bindPersist(this.tries, "text", (event) => {
      if (event.type === "focusout" && !this.isDirty()) return;
      this.commit();
    });
    this.wait = new DurationInput({
      milliseconds: stored.wait_ms ?? defaultWait,
      focusKey: `setting-${this.setting.key}-wait`,
      onInput: () => this.markDirty(),
      onCommit: () => this.commit(),
    });
    for (const el of [this.tries, this.wait.number, this.wait.unit]) registerDirty({ isDirty: () => this.isDirty(), commit: () => this.commit(), element: el });
    const toggle = element("button", "ge-switch");
    toggle.type = "button";
    toggle.setAttribute("role", "switch");
    const state = element("span", "ge-switch__state");
    toggle.append(state, element("span", "ge-switch__thumb"));
    this.show = (on) => {
      toggle.setAttribute("aria-checked", String(on));
      state.textContent = on ? "On" : t("components.switch.off");
      if (this.details) this.details.hidden = !on;
    };
    this.show(stored.enabled ?? true);
    toggle.addEventListener("click", () => this.#flip());
    return toggle;
  }

  build() {
    const box = super.build();
    this.details = element("div", "ge-retry");
    this.details.hidden = !this.enabled;
    const limits = this.setting.limits;
    this.details.append(
      field(t("editor.retry.max_tries"), this.tries, { help: t("editor.retry.max_tries_help", { min: limits.max_tries[0], max: limits.max_tries[1] }) }),
      field(t("editor.retry.wait"), this.wait.element, { labelFor: this.wait.number, help: t("editor.retry.wait_help", { max: describeDuration(limits.wait_ms[1]) }) }),
    );
    box.querySelector(".field").after(this.details);
    return box;
  }

  get enabled() {
    return this.input.getAttribute("aria-checked") === "true";
  }

  /** The numbers as typed, canonical, so that "nothing changed" is a text comparison. */
  read() {
    return JSON.stringify({ enabled: this.enabled, max_tries: this.tries.value.trim(), wait_ms: this.wait.milliseconds });
  }

  parse(raw) {
    const typed = JSON.parse(raw);
    const [minTries, maxTries] = this.setting.limits.max_tries;
    const [minWait, maxWait] = this.setting.limits.wait_ms;
    const tries = Number(typed.max_tries);
    if (typed.max_tries === "" || !Number.isInteger(tries) || tries < minTries || tries > maxTries) {
      throw new Error(t("editor.retry.tries_bounds", { min: minTries, max: maxTries }));
    }
    const wait = typed.wait_ms;
    if (!Number.isFinite(wait) || wait < minWait || wait > maxWait) throw new Error(t("editor.retry.wait_bounds", { max: describeDuration(maxWait) }));
    const total = (tries - 1) * wait;
    if (total > this.setting.limits.total_wait_ms) {
      throw new Error(t("editor.retry.total_bounds", { tries, wait: describeDuration(wait), total: describeDuration(total), max: describeDuration(this.setting.limits.total_wait_ms) }));
    }
    const value = { enabled: typed.enabled, max_tries: tries, wait_ms: wait };
    const saved = this.saved && typeof this.saved === "object" ? this.saved : null;
    return saved && JSON.stringify(saved) === JSON.stringify(value) ? saved : value; // the stored object itself when nothing changed
  }

  isDirty() {
    return this.read() !== this.baseline;
  }

  markDirty() {
    const dirty = this.isDirty();
    this.element?.classList.toggle("is-dirty", dirty);
    if (this.status) this.status.textContent = dirty ? t("agents.editor_page.not_saved") : "";
  }

  async #flip() {
    const before = this.enabled;
    this.show(!before);
    await this.commit();
    if (!this.error.hidden) this.show(before); // refused: the switch goes back
  }
}

/** A size in bytes (the output limit of an Execute Command node): a number and a unit (B, KiB, MiB), the value is bytes (ADR-075).
 * Saves when the number is left or Enter is pressed and when the unit changes; a value that does not fit says why in plain words
 * and is not sent. An added setting starts at the default size and is stored at once, so the row never shows what is not stored. */
class SizeControl extends SettingControl {
  static kind = "toggle"; // the control binds its own number and unit (a composite), not the wrapper

  constructor(setting, value, save, suggest = null, options = {}) {
    super(setting, value, save, suggest, options);
    if (options.unsaved) queueMicrotask(() => this.commit());
  }

  createInput(value) {
    this.size = new SizeInput({
      bytes: Number.isInteger(value) ? value : SIZE_START,
      min: 0,
      focusKey: `setting-${this.setting.key}`,
      onInput: () => this.markDirty(),
      onCommit: () => this.commit(),
    });
    for (const el of [this.size.number, this.size.unit]) registerDirty({ isDirty: () => this.isDirty(), commit: () => this.commit(), element: el });
    return this.size.element;
  }

  labelTarget() {
    return this.size.number;
  }

  read() {
    return String(this.size.bytes);
  }

  parse(raw) {
    const bytes = Number(raw);
    const { minimum, maximum } = this.setting;
    if (!Number.isFinite(bytes) || bytes < minimum || bytes > maximum) {
      throw new Error(t("editor.size.bounds", { min: describeSize(minimum), max: describeSize(maximum) }));
    }
    return bytes;
  }

  isDirty() {
    return this.read() !== this.baseline;
  }
}

class TextControl extends SettingControl {
  static kind = "text";
  static suggests = true;

  createInput(value) {
    const input = element("input", "field__control");
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    if (this.setting.max_length) input.maxLength = this.setting.max_length;
    if (this.setting.placeholder) input.placeholder = this.setting.placeholder;
    input.value = value ?? "";
    return input;
  }
}

/** A text that is the number of a card (`names: card`, ADR-111 add. 1): under the field the title of that card (components/card-ref.js), so the
 * user sees that the number points where it should. Saving is the text's own. */
class CardControl extends TextControl {
  build() {
    const box = super.build();
    this.ref = new CardReference();
    this.ref.show(this.input.value);
    this.input.addEventListener("input", () => this.ref.show(this.input.value));
    box.insertBefore(this.ref.element, this.error);
    return box;
  }
}

/** A text that may point at a field of the run's card (`names: card_field`, ADR-116, addendum 3): above the text a choice between none, a fixed value
 * and a card field (components/card-field-choice.js). The text input stays the one stored value, so its saving and its reference suggestions are the
 * text's own and a reference typed by hand keeps working. */
class CardFieldControl extends TextControl {
  build() {
    const box = super.build();
    this.source = new CardFieldChoice(this.input, { label: this.setting.label });
    this.source.attach();
    return box;
  }
}

/** Several lines: saved when the field is left (and on Ctrl+Enter), never while typing; a counter shows the length. */
class LinesControl extends SettingControl {
  static kind = "multiline";
  static suggests = true;

  createInput(value) {
    const area = element("textarea", `field__control ${this.constructor.inputClass}`.trim());
    area.spellcheck = false;
    area.rows = this.constructor.rows;
    if (this.setting.placeholder) area.placeholder = this.setting.placeholder;
    area.value = value ?? "";
    area.addEventListener("input", () => this.updateCount());
    return area;
  }

  static inputClass = "field__control--lines";
  static rows = 5;

  build() {
    const box = super.build();
    this.count = element("span", "field__meta");
    const head = box.querySelector(".field__head");
    if (this.end && head.contains(this.end)) this.end.before(this.count); // the count sits on the label's line, to the right, before the bin
    else head.append(this.count);
    this.updateCount();
    this.copy = attachCopy(this.input, () => this.input.value, { always: true }); // the whole text in one click: a prompt, a body, code
    return box;
  }

  updateCount() {
    const text = this.input.value;
    const lines = text === "" ? 0 : text.split("\n").length;
    const max = this.setting.max_length;
    const over = max != null && text.length > max;
    this.count.textContent = `${tn("count.line", lines)}${max != null ? ` · ${text.length} / ${max}${over ? t("editor.setting_controls.too_long") : ""}` : ""}`;
    this.count.classList.toggle("is-over", over);
  }
}

/** Source code: monospace, Tab indents; Escape then Tab leaves the field (so the keyboard is never trapped). */
class CodeControl extends LinesControl {
  static suggests = false; // the code text is never interpolated, so a reference in it means nothing
  static inputClass = "field__control--code";
  static rows = 10;

  createInput(value) {
    const area = super.createInput(value);
    area.wrap = "off";
    let leaving = false;
    area.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        // the first Escape only lets the next Tab leave the field; the settings dialog around it stays open.
        // A second one (nothing typed in between) closes the dialog as everywhere else.
        if (!leaving) {
          event.preventDefault();
          event.stopPropagation();
        }
        leaving = true;
      } else if (event.key === "Tab" && !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey) {
        if (!leaving) {
          event.preventDefault();
          area.setRangeText(INDENT, area.selectionStart, area.selectionEnd, "end");
          area.dispatchEvent(new Event("input", { bubbles: true }));
        }
        leaving = false;
      } else if (event.key !== "Shift") {
        leaving = false;
      }
    });
    area.addEventListener("blur", () => {
      leaving = false;
    });
    return area;
  }

  hint() {
    return LEAVE_HINT;
  }
}

class SelectControl extends SettingControl {
  /** The choices as `[value, text]`: the setting's `options`, or `choices` a page adds to it (a provider is stored by
   * id and shown by name); `emptyLabel` adds a first entry that stands for no choice. */
  createInput(value) {
    const select = element("select", "field__control");
    const choices = this.setting.choices ?? (this.setting.options ?? []).map((o) => [o, this.setting.option_labels?.[o] ?? o]);
    if (this.setting.emptyLabel) select.append(new Option(this.setting.emptyLabel, ""));
    const off = this.setting.disabled_options ?? [];
    for (const [id, text] of choices) {
      const unbuilt = off.includes(id);
      const option = new Option(unbuilt ? t("editor.setting_controls.wip", { name: text }) : text, id); // "<name> | WIP": work in progress
      option.disabled = unbuilt; // a reminder of what is not built yet: shown, not selectable
      select.append(option);
    }
    if (value && !choices.some(([id]) => id === value)) select.append(new Option(t("editor.setting_controls.value_not_available", { value }), value));
    select.value = value ?? this.setting.default ?? ""; // an added setting nobody chose yet shows what applies: its default
    return select;
  }

  parse(raw) {
    if (raw === "" && this.setting.emptyLabel) throw new Error(t("editor.setting_controls.choose_one"));
    return raw;
  }
}

/** The one window that edits credentials, made when first needed (its markup is on the editor page). */
let credentialWindow = null;
let credentialTypes = [];
function credentialDialog() {
  credentialWindow ??= new CredentialDialog(new Modal(document.getElementById("credential-modal")), { types: () => credentialTypes });
  return credentialWindow;
}

const CREATE = "\u0000create"; // the entry that makes a new credential (no credential can have this name)

/** A credential of the credential store: a list of the ones the node accepts, a pencil to change the chosen one and an entry
 * that makes a new one. The window is the one of the Credentials page: both work on the same data. */
class CredentialControl extends SelectControl {
  createInput(value) {
    const select = element("select", "field__control");
    select.append(new Option(t("editor.setting_controls.no_credential"), ""));
    this.last = value ?? ""; // the choice before "create new" was picked
    this.fill(select, value ?? "");
    return select;
  }

  /** The credentials that fit (enabled, of an accepted type), and the stored one even when it is not among them. */
  async fill(select, value) {
    let found = [];
    try {
      [credentialTypes, found] = await Promise.all([credentialTypes.length ? credentialTypes : request("/api/credentials/types"), request("/api/credentials?category=external")]);
    } catch {
      /* the list stays empty: the stored name is still shown */
    }
    const accepted = this.setting.credential_types ?? [];
    const names = found.filter((c) => c.status === "active" && (!accepted.length || accepted.includes(c.type))).map((c) => c.name);
    select.replaceChildren(new Option(t("editor.setting_controls.no_credential"), ""));
    for (const name of names) select.append(new Option(name, name));
    if (value && !names.includes(value)) select.append(new Option(t("editor.setting_controls.value_not_available", { value }), value));
    select.append(new Option(`+ ${t("editor.setting_controls.create_credential")}`, CREATE));
    select.value = value;
    if (this.edit) this.edit.hidden = !value;
  }

  build() {
    const box = super.build();
    this.edit = element("button", "icon-button icon-button--sm ge-credential__edit");
    this.edit.type = "button";
    this.edit.title = t("editor.setting_controls.edit_credential");
    this.edit.setAttribute("aria-label", this.edit.title);
    this.edit.append(icon("pencil"));
    this.edit.hidden = !this.input.value;
    this.edit.addEventListener("click", () => this.change());
    this.input.addEventListener("change", () => {
      if (this.input.value === CREATE) this.make();
      else {
        this.last = this.input.value;
        this.edit.hidden = !this.input.value;
      }
    });
    const wrap = element("div", "ge-credential");
    this.input.replaceWith(wrap);
    wrap.append(this.input, this.edit);
    return box;
  }

  /** Choosing "create new" saves nothing: the window opens and the new credential is chosen once it is stored. */
  commit() {
    return this.input.value === CREATE ? Promise.resolve() : super.commit();
  }

  /** A new credential of an accepted type; it is chosen once it is saved. */
  make() {
    const back = this.last;
    const dialog = credentialDialog();
    dialog.modal.dialog.addEventListener("close", () => { if (this.input.value === CREATE) this.input.value = back; }, { once: true });
    dialog.open("external", null, {
      only: this.setting.credential_types ?? null,
      onSaved: async (name) => {
        await this.fill(this.input, name);
        this.last = name;
        this.commit();
      },
    });
  }

  async change() {
    const found = await request(`/api/credentials/${encodeURIComponent(this.input.value)}`).catch(() => null);
    if (found) credentialDialog().open("external", found, { onSaved: () => this.fill(this.input, this.input.value) });
  }
}

/** The words for what is wrong with a source (sources-model.js `entryProblem`). */
function problemText({ code, params }) {
  if (code === "count_bounds") return t("editor.sources.count_bounds", params);
  if (code === "names_many") return t("editor.sources.names_many", params);
  if (code === "names_long") return t("editor.sources.names_long", params);
  return t("editor.sources.names_twice", params);
}

/** The sources of a Build Context node (ADR-078): an ordered list, the order being the priority when the size limit runs out. Each row has
 * a handle to reorder it (components/sortable.js: drag, or ArrowUp / ArrowDown on the handle), the source's name, the options that source takes
 * (a number of items, title or text of related cards, the names of nodes) and a bin; the list ends with a select that adds a source not used
 * yet. One setting, one value (the list): a choice (add, remove, move, a select) saves at once, a typed number or name list when it is
 * left; a value that does not fit says why in plain words and is not sent (the rules are sources-model.js, the server's the same). */
class SourcesControl extends SettingControl {
  static kind = "toggle"; // the rows bind their own events (a composite), not the wrapper
  static row = false;

  createInput(value) {
    this.specs = this.setting.sources ?? [];
    this.max = this.setting.max_sources ?? 8;
    this.list = Array.isArray(value) ? value.map((entry) => ({ ...entry })) : [];
    const box = element("div", "ge-sources");
    box.dataset.focusKey = `setting-${this.setting.key}`;
    this.rows = element("ul", "ge-sources__list");
    this.rows.setAttribute("aria-label", this.setting.label);
    this.add = element("select", "field__control ge-sources__add");
    this.add.dataset.focusKey = `setting-${this.setting.key}-add`;
    this.add.addEventListener("change", () => this.addChosen());
    this.live = element("p", "visually-hidden");
    this.live.setAttribute("aria-live", "polite");
    box.append(this.rows, this.add, this.live);
    new Sortable(this.rows, { handle: ".ge-source__grip", onMove: (from, to, by) => this.moveRow(from, to, by) });
    this.draw();
    return box;
  }

  labelTarget() {
    return this.add;
  }

  read() {
    return JSON.stringify(this.list);
  }

  parse(raw) {
    const list = JSON.parse(raw);
    const problem = sourcesProblem(list, this.specs);
    if (problem) throw new Error(problemText(problem));
    const saved = Array.isArray(this.saved) ? this.saved : null;
    return saved && JSON.stringify(saved) === raw ? saved : list; // the stored list itself when nothing changed
  }

  isDirty() {
    return this.read() !== this.baseline;
  }

  sourceLabel(key) {
    return t(`editor.sources.source.${key}.label`);
  }

  draw() {
    this.rows.replaceChildren(...this.list.map((entry, index) => this.row(entry, index)));
    const free = unused(this.list, this.specs);
    this.add.replaceChildren(new Option(t("editor.sources.add"), ""), ...free.map((spec) => new Option(this.sourceLabel(spec.key), spec.key)));
    this.add.disabled = !free.length || this.list.length >= this.max;
  }

  row(entry, index) {
    const spec = specOf(this.specs, entry.source) ?? { key: entry.source };
    const item = element("li", "ge-source");
    const grip = element("button", "icon-button icon-button--sm ge-source__grip");
    grip.type = "button";
    grip.setAttribute("aria-label", t("editor.sources.drag", { label: this.sourceLabel(spec.key) }));
    grip.title = t("editor.sources.drag_help");
    grip.append(icon("grip"));
    const name = element("span", "ge-source__name", this.sourceLabel(spec.key));
    name.title = t(`editor.sources.source.${spec.key}.help`);
    const options = element("span", "ge-source__options");
    if (spec.count) options.append(this.countInput(entry, index, spec));
    if (spec.detail) options.append(this.detailSelect(entry, index, spec));
    if (spec.names) options.append(this.namesInput(entry, index, spec));
    const bin = element("button", "icon-button icon-button--sm ge-source__bin");
    bin.type = "button";
    bin.title = t("editor.sources.remove", { label: this.sourceLabel(spec.key) });
    bin.setAttribute("aria-label", bin.title);
    bin.append(icon("trash"));
    bin.addEventListener("click", () => this.removeRow(index));
    item.append(grip, name, options, bin);
    return item;
  }

  /** A typed value is kept in the list as it is typed; it is saved when the field is left (the policy of persist-policy.js). */
  typed(input, kind) {
    const element = input;
    element.addEventListener("input", () => this.markDirty());
    bindPersist(element, kind, (event) => {
      if (event.type === "focusout" && !this.isDirty()) return;
      this.commit();
    });
    registerDirty({ isDirty: () => this.isDirty(), commit: () => this.commit(), element });
  }

  countInput(entry, index, spec) {
    const input = element("input", "field__control ge-source__count");
    input.type = "number";
    input.step = "1";
    input.min = String(spec.count[0]);
    input.max = String(spec.count[1]);
    input.value = String(entry.count ?? spec.count[2]);
    input.setAttribute("aria-label", t("editor.sources.count_label", { label: this.sourceLabel(spec.key) }));
    input.title = t("editor.sources.count_help");
    input.addEventListener("input", () => {
      this.list = setOption(this.list, index, "count", input.value.trim() === "" ? null : Number(input.value));
    });
    this.typed(input, "text");
    return input;
  }

  detailSelect(entry, index, spec) {
    const select = element("select", "field__control ge-source__detail");
    for (const value of spec.detail) select.append(new Option(t(`editor.sources.detail.${value}`), value));
    select.value = entry.detail ?? spec.detail[0];
    select.setAttribute("aria-label", t("editor.sources.detail_label", { label: this.sourceLabel(spec.key) }));
    select.addEventListener("change", () => {
      this.list = setOption(this.list, index, "detail", select.value);
      this.commit();
    });
    return select;
  }

  namesInput(entry, index, spec) {
    const area = element("textarea", "field__control ge-source__names");
    area.rows = 2;
    area.spellcheck = false;
    area.value = (entry.names ?? []).join("\n");
    area.placeholder = t("editor.sources.names_placeholder");
    area.setAttribute("aria-label", t("editor.sources.names_label", { label: this.sourceLabel(spec.key) }));
    area.title = t("editor.sources.names_help", { max: spec.names.max });
    area.addEventListener("input", () => {
      this.list = setOption(this.list, index, "names", parseNames(area.value));
    });
    this.typed(area, "multiline");
    return area;
  }

  addChosen() {
    const spec = specOf(this.specs, this.add.value);
    if (!spec || this.list.length >= this.max) return;
    this.list = addSource(this.list, spec);
    this.draw();
    this.live.textContent = t("editor.sources.added", { label: this.sourceLabel(spec.key), n: this.list.length });
    this.commit();
    this.rows.lastElementChild?.querySelector(".ge-source__grip")?.focus();
  }

  removeRow(index) {
    const label = this.sourceLabel(this.list[index].source);
    this.list = removeSource(this.list, index);
    this.draw();
    this.live.textContent = t("editor.sources.removed", { label });
    this.commit();
    this.add.focus();
  }

  /** A drag has moved the row in the document already, a key asks for the move; both change the list, which is drawn anew. */
  moveRow(from, to, by) {
    this.list = moveSource(this.list, from, to);
    this.draw();
    const grip = this.rows.children[to]?.querySelector(".ge-source__grip");
    if (by === "key") grip?.focus();
    this.live.textContent = t("editor.sources.moved", { label: this.sourceLabel(this.list[to].source), n: to + 1, total: this.list.length });
    this.commit();
  }
}

/** The words for what is wrong with a list of changes (changes-model.js `listProblem`). */
function changeProblemText({ code, params }) {
  return t(`editor.changes.problem.${code}`, params);
}

/** Where the value of a change is suggested from: the names on the board (fetched once per page, ADR-111). */
const SUGGESTIONS = {
  lanes: async () => (await request("/api/lanes")).map((lane) => lane.title),
  states: async () => (await request("/api/board/states")).states.map((state) => state.name),
  labels: async () => (await request("/api/board/labels")).labels.map((label) => label.name),
  pipelines: async () => (await listGraphs("pipeline")).map((graph) => graph.name),
  fields: async () => (await request("/api/artifact-fields")).fields.map((item) => item.name),
};
const suggestionCache = new Map();
function suggestionsOf(kind) {
  if (!SUGGESTIONS[kind]) return Promise.resolve([]);
  if (!suggestionCache.has(kind)) suggestionCache.set(kind, SUGGESTIONS[kind]().catch(() => []));
  return suggestionCache.get(kind);
}

/** The changes of the Artifact node's Update and Create (ADR-111): an ordered list ("Changes"), each row a change ("Set state", "Add
 * label", ...) and its value, with the add menu "Add change…" under it. A value may hold ${...} references and is suggested from the names
 * on the board; Set field has the name of the field before its value. The rows look and behave like the sources of the Build Context node:
 * a handle to reorder (drag or arrow keys), a bin, a choice saves at once and a typed value when its field is left. What the server would
 * refuse says why before a request (changes-model.js); a row without its value yet is saved, and the run says what is missing. */
class ChangesControl extends SettingControl {
  static kind = "toggle"; // the rows bind their own events (a composite), not the wrapper
  static row = false;

  createInput(value) {
    this.specs = this.setting.changes ?? [];
    this.max = this.setting.max_changes ?? 40;
    this.list = Array.isArray(value) ? value.map((row) => ({ ...row })) : [];
    const box = element("div", "ge-sources ge-changes");
    box.dataset.focusKey = `setting-${this.setting.key}`;
    this.rows = element("ul", "ge-sources__list");
    this.rows.setAttribute("aria-label", this.setting.label);
    // "Add change…" is the add button of the sorting editor ("Add criterion"): a ghost button with the plus, its menu the shared action menu
    this.menu = addMenu();
    this.add = element("button", "button button--ghost button--sm ge-changes__add");
    this.add.type = "button";
    this.add.dataset.focusKey = `setting-${this.setting.key}-add`;
    this.add.setAttribute("aria-haspopup", "menu");
    this.add.setAttribute("aria-label", t("editor.changes.add")); // the field's label points at this button: its own name stays what it does
    this.add.append(icon("plus"), element("span", "", t("editor.changes.add")));
    this.add.addEventListener("click", () => this.menu.toggle(this.add, this.menuItems(), t("editor.changes.add")));
    this.live = element("p", "visually-hidden");
    this.live.setAttribute("aria-live", "polite");
    box.append(this.rows, this.add, this.live);
    new Sortable(this.rows, { handle: ".ge-source__grip", onMove: (from, to, by) => this.moveRow(from, to, by) });
    this.draw();
    return box;
  }

  /** Create artifact offers only what a new card can take. */
  get creating() {
    return this.source?.node?.config?.operation === "Create artifact";
  }

  labelTarget() {
    return this.add;
  }

  read() {
    return JSON.stringify(this.list);
  }

  parse(raw) {
    const list = JSON.parse(raw);
    const problem = listProblem(list, this.specs, this.max);
    if (problem) throw new Error(changeProblemText(problem));
    const saved = Array.isArray(this.saved) ? this.saved : null;
    return saved && JSON.stringify(saved) === raw ? saved : list; // the stored list itself when nothing changed
  }

  isDirty() {
    return this.read() !== this.baseline;
  }

  changeLabel(key) {
    return t(`editor.changes.change.${key}`);
  }

  draw() {
    this.rows.replaceChildren(...this.list.map((row, index) => this.row(row, index)));
    this.add.disabled = !this.free().length || this.list.length >= this.max;
  }

  /** The changes the menu can still add (changes-model.js `available`). */
  free() {
    return available(this.list, this.specs, this.creating);
  }

  menuItems() {
    return this.free().map((spec) => ({ label: this.changeLabel(spec.key), onSelect: () => this.addChosen(spec) }));
  }

  row(entry, index) {
    const spec = changeSpecOf(this.specs, entry.change) ?? { key: entry.change };
    const item = element("li", "ge-source ge-change");
    const grip = element("button", "icon-button icon-button--sm ge-source__grip");
    grip.type = "button";
    grip.setAttribute("aria-label", t("editor.changes.drag", { label: this.changeLabel(spec.key) }));
    grip.title = t("editor.changes.drag_help");
    grip.append(icon("grip"));
    const name = element("span", "ge-source__name", this.changeLabel(spec.key));
    name.title = spec.help ?? "";
    const options = element("span", "ge-source__options ge-change__value");
    if (spec.field) options.append(this.picked(entry, index, "field", spec, "fields"));
    let note = null;
    if (spec.value) {
      if (spec.key === "body") options.append(this.bodyInput(entry, index, spec));
      else if (spec.suggest) options.append(this.picked(entry, index, "value", spec, spec.suggest));
      else {
        const input = this.textInput(entry, index, "value", spec);
        options.append(input);
        if (spec.key === "parent") note = this.cardReference(entry, input);
      }
    }
    const bin = element("button", "icon-button icon-button--sm ge-source__bin");
    bin.type = "button";
    bin.title = t("editor.changes.remove", { label: this.changeLabel(spec.key) });
    bin.setAttribute("aria-label", bin.title);
    bin.append(icon("trash"));
    bin.addEventListener("click", () => this.removeRow(index));
    item.append(grip, name, options, bin);
    if (note) item.append(note);
    return item;
  }

  /** The number of the parent shows the title of that card under the row, like the card number of the node (components/card-ref.js). */
  cardReference(entry, input) {
    const ref = new CardReference();
    ref.element.classList.add("ge-source__note");
    ref.show(entry.value ?? "");
    input.addEventListener("input", () => ref.show(input.value));
    return ref.element;
  }

  /** A typed value is kept in the list as it is typed; it is saved when the field is left (the policy of persist-policy.js). */
  typed(input, kind) {
    input.addEventListener("input", () => this.markDirty());
    bindPersist(input, kind, (event) => {
      if (event.type === "focusout" && !this.isDirty()) return;
      this.commit();
    });
    registerDirty({ isDirty: () => this.isDirty(), commit: () => this.commit(), element: input });
  }

  textInput(entry, index, part, spec) {
    const input = element("input", "field__control ge-change__input");
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.maxLength = 2000;
    input.value = entry[part] ?? "";
    const label = this.changeLabel(spec.key);
    if (part === "field") {
      input.placeholder = t("editor.changes.field_placeholder");
      input.setAttribute("aria-label", t("editor.changes.field_label", { label }));
    } else {
      input.placeholder = t("editor.changes.value_placeholder");
      input.setAttribute("aria-label", t("editor.changes.value_label", { label }));
    }
    if (this.source && part === "value") suggestReferences(input, this.source, { allowSecrets: false });
    input.addEventListener("input", () => {
      this.list = setPart(this.list, index, part, input.value);
    });
    this.typed(input, "text");
    return input;
  }

  /** A part that is a name on the board (a field, a lane, a state, a label, a pipeline, a stage, an action): the shared combobox, which also
   * takes a text that is no choice (a ${...} reference, a name that is not there yet). A choice from the list saves at once, typed text when
   * the field is left or confirmed. */
  picked(entry, index, part, spec, kind) {
    const label = this.changeLabel(spec.key);
    const host = element("span", "ge-change__pick");
    const box = new Combobox(host, {
      label: part === "field" ? t("editor.changes.field_label", { label }) : t("editor.changes.value_label", { label }),
      options: [],
      placeholder: part === "field" ? t("editor.changes.field_placeholder") : t("editor.changes.value_placeholder"),
      freeText: true,
      emptyText: t("editor.changes.no_name"),
      onChange: (option) => {
        if (!option) return;
        this.list = setPart(this.list, index, part, option.value);
        this.markDirty();
        this.commit();
      },
    });
    box.input.classList.add("ge-change__input");
    box.input.maxLength = 2000;
    box.setText(entry[part] ?? "");
    if (this.source && part === "value") suggestReferences(box.input, this.source, { allowSecrets: false });
    box.input.addEventListener("input", () => {
      this.list = setPart(this.list, index, part, box.value);
    });
    this.typed(box.input, "text");
    const refresh = () => this.namesOf(kind).then((found) => box.setOptions(found.map((name) => ({ value: name, label: name }))));
    refresh();
    box.input.addEventListener("focus", refresh); // the stages and actions follow the pipeline that is set now
    return host;
  }

  /** The names a kind of value is chosen from. */
  namesOf(kind) {
    return kind === "stages" || kind === "actions" ? this.chainNames(kind) : suggestionsOf(kind);
  }

  bodyInput(entry, index, spec) {
    const area = element("textarea", "field__control ge-change__body");
    area.rows = 3;
    area.value = entry.value ?? "";
    area.setAttribute("aria-label", t("editor.changes.value_label", { label: this.changeLabel(spec.key) }));
    if (this.source) suggestReferences(area, this.source, { allowSecrets: false });
    area.addEventListener("input", () => {
      this.list = setPart(this.list, index, "value", area.value);
    });
    this.typed(area, "multiline");
    return area;
  }

  /** The stages and actions to choose from are those of the pipeline the list sets. */
  async chainNames(kind) {
    const pipeline = this.list.find((row) => row.change === "pipeline")?.value?.trim();
    if (!pipeline) return [];
    try {
      const graph = (await listGraphs("pipeline")).find((item) => item.name.toLowerCase() === pipeline.toLowerCase());
      if (!graph) return [];
      const chain = (await listStages(graph.id)).filter((entry) => entry.kind === "stage");
      if (kind === "stages") return chain.map((entry) => entry.name);
      const stage = this.list.find((row) => row.change === "stage")?.value?.trim().toLowerCase();
      return chain.filter((entry) => !stage || entry.name.toLowerCase() === stage).flatMap((entry) => entry.actions.map((action) => action.name));
    } catch {
      return [];
    }
  }

  addChosen(spec) {
    if (!spec || this.list.length >= this.max) return;
    this.list = addChange(this.list, spec);
    this.draw();
    this.live.textContent = t("editor.changes.added", { label: this.changeLabel(spec.key), n: this.list.length });
    this.commit();
    const last = this.rows.lastElementChild;
    (last?.querySelector(".ge-change__input, .ge-change__body") ?? last?.querySelector(".ge-source__grip"))?.focus();
  }

  removeRow(index) {
    const label = this.changeLabel(this.list[index].change);
    this.list = removeChange(this.list, index);
    this.draw();
    this.live.textContent = t("editor.changes.removed", { label });
    this.commit();
    this.add.focus();
  }

  moveRow(from, to, by) {
    this.list = moveChange(this.list, from, to);
    this.draw();
    const grip = this.rows.children[to]?.querySelector(".ge-source__grip");
    if (by === "key") grip?.focus();
    this.live.textContent = t("editor.changes.moved", { label: this.changeLabel(this.list[to].change), n: to + 1, total: this.list.length });
    this.commit();
  }
}

/** The fields of a Hand Over Tool (ADR-080): the shared list editor (components/schema-fields.js) as one setting with one value, the list.
 * A choice (add, remove, move, a type, "required") saves at once, a typed text when its field is left or confirmed; a list that does not
 * fit says why in plain words and is not sent (the rules are components/schema-fields-model.js, the server's the same). */
class FieldsControl extends SettingControl {
  static kind = "toggle"; // the rows bind their own events (a composite), not the wrapper
  static row = false;

  createInput(value) {
    const box = element("div", "ge-fields");
    box.dataset.focusKey = `setting-${this.setting.key}`;
    this.editor = new SchemaFields({
      fields: Array.isArray(value) ? value : [],
      types: this.setting.field_types ?? undefined,
      limits: this.setting.field_limits ?? undefined,
      max: this.setting.max_fields ?? undefined,
      label: this.setting.label,
      extra: this.setting.field_extra ?? null,
      showRequired: this.setting.field_required !== false,
      wide: this.setting.field_extra != null, // the Trigger, Output and Complete windows: one row per field (the Hand Over Tool has no extra and stays compact)
      // the value of an output may name nodes and inputs: the reference list helps there too
      decorate: (input, kind) => {
        if (kind === "value" && this.source) suggestReferences(input, this.source, { allowSecrets: false });
      },
      // the value of an output is shown with the names of the nodes it refers to, never their ids (ADR-082 add. 1)
      names: this.setting.field_extra === "value" && this.source ? new ReferenceNames(() => this.source.nodes()) : null,
      onInput: () => this.markDirty(),
      onSettle: () => this.commit(),
    });
    box.append(this.editor.element);
    return box;
  }

  labelTarget() {
    return this.editor.element.querySelector(".sf__add");
  }

  read() {
    return JSON.stringify(this.editor.value());
  }

  parse(raw) {
    const problem = this.editor.problem();
    if (problem) throw new Error(problem);
    const saved = Array.isArray(this.saved) ? this.saved : null;
    return saved && JSON.stringify(saved) === raw ? saved : JSON.parse(raw); // the stored list itself when nothing changed
  }

  isDirty() {
    return this.read() !== this.baseline;
  }
}

/** What an action or pipeline node gives to the inputs of what it runs (ADR-083): one row per declared input of its definition, each a text
 * (or a reference to a card field or to the outputs of an earlier node) with the reference list. A row left empty uses the default of the
 * input; a required one without a value fails the run, and the publish check says so. The rows come from the definition (`source.inputsOf`),
 * the stored value is `{name: text}` with only the filled rows. */
class MappingControl extends SettingControl {
  static kind = "toggle"; // the rows bind their own events (a composite), not the wrapper
  static row = false;

  createInput(value) {
    const box = element("div", "ge-mapping");
    box.dataset.focusKey = `setting-${this.setting.key}`;
    const given = value && typeof value === "object" ? value : {};
    this.names = this.source?.nodes ? new ReferenceNames(() => this.source.nodes()) : null; // a row shows the names of the nodes it refers to, never ids
    this.rows = new Map();
    const inputs = this.source?.inputsOf?.(this.source.node) ?? [];
    for (const spec of inputs) {
      const row = element("div", "ge-mapping__row");
      const label = element("label", "ge-mapping__label");
      label.textContent = spec.name;
      if (spec.required) label.append(element("span", "ge-mapping__required", ` ${t("editor.setting_controls.mapping_required")}`));
      const input = element("input", "field__control ge-mapping__input");
      input.type = "text";
      input.autocomplete = "off";
      input.spellcheck = false;
      input.maxLength = 2000;
      input.value = this.names ? this.names.display(given[spec.name] ?? "") : (given[spec.name] ?? "");
      // the name of the input sits in the value field faintly (a placeholder) until the user types a value or a reference, which overrides it;
      // the default and the description are said next to the label
      input.placeholder = spec.name;
      if (spec.default) label.append(element("span", "ge-mapping__default", ` · ${t("editor.setting_controls.mapping_default")}: ${spec.default}`));
      label.title = [spec.description, spec.default ? `${t("editor.setting_controls.mapping_default")}: ${spec.default}` : ""].filter(Boolean).join("\n");
      input.id = `mapping-${this.setting.key}-${spec.name}`;
      label.htmlFor = input.id;
      input.addEventListener("input", () => this.markDirty());
      input.addEventListener("change", () => this.commit());
      if (this.source) suggestReferences(input, this.source, { allowSecrets: false });
      row.append(label, input);
      box.append(row);
      this.rows.set(spec.name, input);
    }
    return box;
  }

  labelTarget() {
    return this.rows.values().next().value ?? null;
  }

  read() {
    return JSON.stringify(this.value());
  }

  /** The filled rows as the server stores them. */
  value() {
    const out = {};
    for (const [name, input] of this.rows) if (input.value.trim() !== "") out[name] = this.names ? this.names.stored(input.value) : input.value;
    return out;
  }

  parse() {
    return this.value();
  }

  isDirty() {
    return this.read() !== this.baseline;
  }
}

/** The one window that edits the conditions of an If node, made when first needed (its markup is on the editor page) and asking its questions through the page's one confirm dialog. */
let conditionsWindow = null;
let conditionsConfirm = null;
export function setConditionsConfirm(fn) {
  conditionsConfirm = fn;
}

/**
 * The conditions of an If node (card #451): what the setting holds in a line (the first condition and how many there are, the words of the node's card) and a
 * button that opens the Conditions dialog (editor/conditions-dialog.js), where the tree is edited as groups of rows. Nothing is typed here, so there is nothing
 * to save from this control itself: the dialog saves with *Done* and tells the control, which shows the new line. The node's case switch is part of that dialog
 * (settings-layout.js leaves it out of the inspector and hands it over as `companions`), so no setting is made in two places.
 */
class ConditionsControl extends SettingControl {
  static kind = "toggle"; // the control is a button: nothing is typed, nothing is saved from it

  constructor(setting, value, save, suggest = null, options = {}) {
    super(setting, value, save, suggest, options);
    this.options = options;
  }

  createInput(value) {
    this.tree = value && typeof value === "object" ? value : DEFAULT_TREE;
    const button = element("button", "button button--ghost button--sm cd-open");
    button.type = "button";
    button.textContent = t("editor.conditions.edit");
    button.setAttribute("aria-label", t("editor.conditions.edit")); // the field's label ("Conditions") would name the button otherwise
    button.addEventListener("click", () => this.open());
    return button;
  }

  read() {
    return this.tree;
  }

  isDirty() {
    return false;
  }

  build() {
    const box = super.build();
    this.summary = element("div", "cd-summary");
    this.summary.setAttribute("aria-live", "polite");
    this.text = element("p", "cd-summary__text");
    this.detail = element("p", "cd-summary__detail");
    this.summary.append(this.text, this.detail);
    this.summary.id = `${this.input.id || "ge-conditions"}-summary`;
    this.input.before(this.summary);
    this.input.setAttribute("aria-describedby", [this.input.getAttribute("aria-describedby"), this.summary.id].filter(Boolean).join(" "));
    this.show();
    return box;
  }

  /** The line of the setting: the first condition with a count, and the number of conditions with what the top group asks. */
  show() {
    const { text, detail } = summaryOf(this.tree);
    this.text.textContent = text;
    this.detail.textContent = detail;
  }

  open() {
    const node = this.options.node;
    const sw = this.options.companions?.case_sensitive ?? null;
    conditionsWindow ??= new ConditionsDialog(new Modal(document.getElementById("conditions-modal")), { confirm: (options) => conditionsConfirm?.(options) });
    conditionsWindow.open({
      name: node ? displayName(node) : this.setting.label,
      kind: node ? typeOf(node).label : "",
      setting: this.setting,
      tree: this.tree,
      caseSwitch: sw && { label: sw.setting.label, value: Boolean(sw.value()), save: sw.save },
      source: this.source,
      save: (tree) => this.save(tree),
      onSaved: (tree) => {
        this.tree = tree;
        this.saved = tree;
        this.show();
      },
      onClosed: () => document.querySelector(`[data-focus-key="${this.input.dataset.focusKey}"]`)?.focus(), // the setting may have been drawn again meanwhile: the new button gets the focus
    });
  }
}

const CONTROLS = {
  conditions: ConditionsControl,
  mapping: MappingControl,
  credential: CredentialControl,
  integer: IntegerControl,
  number: NumberControl,
  switch: SwitchControl,
  text: TextControl,
  lines: LinesControl,
  code: CodeControl,
  select: SelectControl,
  retry: RetryControl,
  size: SizeControl,
  sources: SourcesControl,
  changes: ChangesControl,
  fields: FieldsControl,
};

/** The control for a setting; a type this editor does not know is shown as plain text. */
export function createControl(setting, value, save, suggest = null, options = {}) {
  const named = setting.type === "text" ? { card: CardControl, card_field: CardFieldControl }[setting.names] : undefined;
  const kind = named ?? CONTROLS[setting.type] ?? TextControl;
  return new kind(setting, value, save, suggest, options);
}
