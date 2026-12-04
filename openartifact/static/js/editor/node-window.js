/* The node window with two registers (card #456): one window for the kinds that fill it, in place of the inspector. A double click, Enter or the menu's Edit
 * opens it directly (editor.js); a single click only selects. What it is, for every kind:
 *
 *   - the title "KIND – NAME" (the name is the node's, renamed from the menu), a bar of two registers (components/tabs.js: tablist / tab / tabpanel, the arrows
 *     move between them), the footer with *Add guard* and *Delete* on the left and *Cancel* and *Done* on the right;
 *   - the first register is the kind's: its name and its content come from the kind (node-window-model.js `registerNodeWindow`, what the kind's `build`
 *     returns: element, focus(), dirty(), save()); the window opens on it, so what the node is made of is in view at once;
 *   - the second register is *Settings*: the kind's other settings drawn by settings-layout.js (all of them when there are few, else "Add setting"), the line
 *     that says what the kind does, and the guards that watch the node.
 *
 * Nothing is saved while the window is used: the controls of the second register write into a copy of the node (a *draft*), the first register holds its own
 * state. *Done* stores both in one go (the first register, then each changed setting), shows a refusal of the server in the window and stays; *Cancel* drops
 * everything. Escape, the close button and a click beside the window ask "Discard changes?" first, but only when something was changed.
 */
import { ActionDialog } from "../components/action-dialog.js";
import { Tabs } from "../components/tabs.js";
import { displayName } from "./geometry.js";
import { buildSettings, forgetOpened } from "./settings-layout.js";
import { flushDirty } from "./persist-policy.js";
import { SETTINGS_KEY, allShown, changesOf, draftOf, registersOf, settingsOf, showsAll, windowTitle, writeDraft } from "./node-window-model.js";
import { t } from "../i18n.js";

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

export class NodeWindow extends ActionDialog {
  /**
   * @param {import("../components/modal.js").Modal} modal the markup of components/node_window_modal.html
   * @param {object} hooks what the page gives the window
   * @param {{saveSetting: Function, suggestions?: Function}} hooks.editor saves a setting of the node (resolves to null or to why it was refused) and describes the `${...}` suggestions
   * @param {(options: object) => void} hooks.confirm asks a question in the page's one confirm dialog
   * @param {() => {section: Function}|null} hooks.guards the guards of the editor, or null while they are not loaded
   * @param {(node: object) => boolean} hooks.canGuard whether a guard may watch this node
   * @param {(node: object, anchor: HTMLElement) => void} hooks.addGuard opens the page's *Add a guard* next to the button
   * @param {(node: object) => void} hooks.remove asks, and deletes the node when the question is answered yes
   * @param {(node: object) => void} [hooks.onClosed] called once the window is closed, however
   * @param {() => {key: string, foreign: boolean, part: object}[]} [hooks.registers] the parts of the slot node-window-tabs in order (registers other distributions add)
   */
  constructor(modal, hooks) {
    super(modal, t("editor.node_window.could_not_save"));
    this.hooks = hooks;
    this.form = this.root.querySelector("form");
    this.strip = this.root.querySelector("[data-window-tabs]");
    this.panels = this.root.querySelector("[data-window-panels]");
    this.status = this.root.querySelector("[data-window-status]");
    this.guardButton = this.root.querySelector("[data-window-guard]");
    this.deleteButton = this.root.querySelector("[data-window-delete]");
    this.node = null;
    this.extra = []; // the registers other distributions add to the open window: {key, built}
    this.forced = false;
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.run(() => this.#save());
    });
    this.cancelButton.addEventListener("click", () => this.#discard());
    this.guardButton.addEventListener("click", () => hooks.addGuard(this.node, this.guardButton));
    this.deleteButton.addEventListener("click", () => hooks.remove(this.node));
    // closing (Escape, the close button, a click beside) asks first when something was changed; *Cancel* is the answer already
    modal.canClose = () => {
      if (this.busy) return false;
      if (!this.node || this.forced) return true;
      flushDirty(); // text typed in the second register and not left yet counts
      if (!this.#dirty()) return true;
      this.#askDiscard();
      return false;
    };
    this.root.addEventListener("close", () => {
      const node = this.node;
      this.observer?.disconnect();
      forgetOpened(node?.id);
      this.node = null;
      this.main = null;
      this.extra = [];
      if (node) hooks.onClosed?.(node);
    });
  }

  get isOpen() {
    return this.modal.isOpen;
  }

  /**
   * @param {object} job
   * @param {object} job.node the node (its stored values)
   * @param {object} job.type its kind's description (settings, label)
   * @param {object} job.spec what the kind brings (node-window-model.js)
   */
  open({ node, type, spec }) {
    this.node = node;
    this.type = type;
    this.spec = spec;
    this.forced = false;
    this.setError("");
    forgetOpened(node.id);
    this.draft = draftOf(node);
    this.settings = settingsOf(type, spec);
    this.titleEl.textContent = windowTitle(type.label, displayName(node));
    this.#setStatus("", "");
    this.guardButton.hidden = !this.hooks.canGuard(node);
    this.deleteButton.hidden = Boolean(type.fixed);

    this.main = spec.main.build({
      node,
      type,
      editor: this.hooks.editor,
      source: this.hooks.editor.suggestions?.(node) ?? null,
      confirm: (options) => this.hooks.confirm(options),
      status: (text, level) => this.#setStatus(text, level),
    });
    this.strip.replaceChildren();
    this.panels.replaceChildren();
    const bodies = { [spec.main.key]: this.main.element, [SETTINGS_KEY]: this.#settingsPanel() };
    this.extra = [];
    const registers = [];
    for (const register of registersOf(spec, this.hooks.registers?.(), node, type)) {
      if (register.foreign) {
        const built = this.#buildForeign(register, { node, type });
        if (!built) continue; // a register that does not build is left out: the window opens without it
        bodies[register.key] = built.element;
        this.extra.push({ key: register.key, built });
      }
      registers.push(register);
    }
    for (const { key, label } of registers) {
      const tab = make("button", "task-tab", label);
      tab.type = "button";
      tab.id = `node-window-tab-${key}`;
      tab.dataset.tab = key;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", `node-window-panel-${key}`);
      tab.setAttribute("aria-selected", String(key === spec.main.key));
      if (key !== spec.main.key) tab.tabIndex = -1;
      this.strip.append(tab);
      const panel = make("div", "nw-panel");
      panel.id = `node-window-panel-${key}`;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", tab.id);
      panel.hidden = key !== spec.main.key;
      panel.append(bodies[key]);
      this.panels.append(panel);
    }
    this.tabs = new Tabs(this.strip);
    this.modal.open();
    this.#holdHeight();
    this.main.focus();
  }

  /** The body a register of another distribution builds (`build` has the context of the kind's own register), or null when it does not give one. */
  #buildForeign(register, { node, type }) {
    const built = register.part.build?.({
      node,
      type,
      editor: this.hooks.editor,
      source: this.hooks.editor.suggestions?.(node) ?? null,
      confirm: (options) => this.hooks.confirm(options),
      status: (text, level) => this.#setStatus(text, level),
    });
    return built?.element instanceof Node ? built : null;
  }

  /** Call a function of a register of another distribution; a throw is logged and gives `fallback` (the window is not broken by it). */
  #callForeign(extra, name, fallback) {
    try {
      return extra.built[name]?.() ?? fallback;
    } catch (problem) {
      console.error(`page-modules: ${extra.key}.${name} failed`, problem);
      return fallback;
    }
  }

  /** The window keeps the height of the tallest register it has shown, so changing the register does not make it jump (a hidden panel takes no room). */
  #holdHeight() {
    this.observer?.disconnect();
    this.panels.style.removeProperty("--nw-height");
    let seen = 0;
    this.observer = new ResizeObserver((entries) => {
      for (const { contentRect } of entries) {
        const height = Math.ceil(contentRect.height);
        if (height <= seen) continue; // a panel that is hidden reports nothing, one that shrinks is not followed
        seen = height;
        this.panels.style.setProperty("--nw-height", `${height}px`);
      }
    });
    for (const panel of this.panels.children) this.observer.observe(panel);
  }

  /** Close without the question (the node is gone, for one). */
  dismiss() {
    if (!this.node) return;
    this.forced = true;
    this.modal.close();
  }

  // ── the second register ────────────────────────────────────────────

  #settingsPanel() {
    this.settingsHost = make("div", "nw-settings");
    this.#drawSettings();
    return this.settingsHost;
  }

  /** The line about the kind, the kind's other settings (into the draft) and the guards that watch the node. */
  #drawSettings() {
    const key = this.settingsHost.contains(document.activeElement) ? document.activeElement.dataset.focusKey : null;
    const draftEditor = {
      saveSetting: async (_node, setting, value) => {
        writeDraft(this.draft, setting, value);
        return null;
      },
      refresh: () => this.#drawSettings(),
    };
    const parts = [];
    const about = this.spec.about?.();
    if (about) parts.push(make("p", "nw-about", about));
    if (this.settings.length) {
      parts.push(
        buildSettings({
          node: this.draft,
          editor: draftEditor,
          suggest: this.hooks.editor.suggestions?.(this.draft) ?? null,
          skip: this.spec.main.holds ?? [],
          showAll: showsAll(this.settings),
        }),
      );
    }
    const guards = this.hooks.guards();
    if (guards && this.hooks.canGuard(this.node)) parts.push(guards.section(this.node, { button: false }));
    this.settingsHost.replaceChildren(...parts);
    if (key) this.settingsHost.querySelector(`[data-focus-key="${key}"]`)?.focus();
  }

  // ── Done, Cancel, Escape ───────────────────────────────────────────

  #dirty() {
    return Boolean(this.main?.dirty()) || this.extra.some((each) => this.#callForeign(each, "dirty", false)) || changesOf(this.settings, this.node, this.draft).length > 0;
  }

  /** The first register, then each setting that changed; a refusal is thrown (the window shows it and stays) after the register it belongs to is shown. */
  async #save() {
    await flushDirty();
    try {
      await this.main.save();
    } catch (error) {
      this.tabs.select(this.spec.main.key, { focus: true });
      throw error;
    }
    for (const each of this.extra) {
      try {
        await each.built.save?.();
      } catch (error) {
        this.tabs.select(each.key, { focus: true });
        throw error;
      }
    }
    for (const { setting, value } of changesOf(this.settings, this.node, this.draft)) {
      const message = await this.hooks.editor.saveSetting(this.node, setting, value);
      if (message) {
        this.tabs.select(SETTINGS_KEY, { focus: true });
        throw new Error(message);
      }
    }
    this.forced = true; // stored: closing asks nothing
  }

  #discard() {
    this.forced = true;
    this.modal.close();
  }

  #askDiscard() {
    this.hooks.confirm({
      title: t("editor.node_window.discard_title"),
      message: t("editor.node_window.discard_message"),
      confirmLabel: t("editor.node_window.discard"),
      tone: "danger",
      onConfirm: async () => {
        this.forced = true;
        this.modal.close();
      },
    });
  }

  #setStatus(text, level) {
    this.status.textContent = text;
    this.status.dataset.level = level ?? "";
  }
}
