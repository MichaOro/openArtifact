/* The attach dialog of the guards (ADR-060): "Attach guard" of the shield popup opens it. One field, a combobox
 * (components/combobox.js) of the guards of the library that may watch the scope and are not attached to it yet; typing
 * narrows the list (name first, then its description and what it does: "hea" finds the Health guard and a guard that
 * says it watches health). Attach is there once one is chosen. A chosen guard whose action declares inputs (ADR-177 §5.7)
 * brings the rows "Inputs of ACTION" below the combobox (the rows of the inputs dialog, inputs-dialog.js) and the dialog
 * grows to them; Attach sends what is filled. A required input may stay empty: the place can be set up before its value
 * exists, and the dialog says what the guard does then. While the rows are there, the explorer button of the node windows
 * stands beside the close button. A refusal of the server is said in the dialog, which stays open. */
import { Combobox } from "../components/combobox.js";
import { drawExplorerButton } from "../editor/mock-chrome.js";
import { t } from "../i18n.js";
import { inputsControl } from "./inputs-dialog.js";
import * as model from "./model.js";

export class GuardAttachDialog {
  /**
   * @param {import("../components/modal.js").Modal} modal the #guard-attach-modal (templates/components/guard_attach_modal.html)
   * @param {{attach: (guard: object, scope: object, inputValues: object) => Promise<string|null>, attached: (scope: object) => Promise<void>,
   *   inputsOf?: (guard: object) => Promise<{inputs: object[], action: {name: string}}>, source?: (scope: object) => object,
   *   explore?: (scope: object, opener: HTMLElement|null) => void}} hooks
   *   `attach`: null when it is attached, else why not; `attached`: after the dialog closed; `inputsOf`: the declared inputs of the guard's action
   *   (none: `[]`); `source`: what a mapping field of the scope offers; `explore`: open the mapping explorer for the scope
   */
  constructor(modal, hooks) {
    this.modal = modal;
    this.hooks = hooks;
    this.root = modal.dialog;
    this.submit = this.root.querySelector("[data-submit]");
    this.scopeText = this.root.querySelector("[data-attach-scope]");
    this.inputs = this.root.querySelector("[data-attach-inputs]");
    this.empty = this.root.querySelector("[data-attach-empty]");
    this.error = this.root.querySelector("[data-attach-error]");
    this.control = null;
    this.box = new Combobox(this.root.querySelector("[data-attach-combobox]"), {
      label: t("guards.guard"),
      options: [],
      placeholder: t("guards.attach_placeholder"),
      emptyText: t("guards.no_match"),
      onChange: (option) => {
        this.submit.disabled = !option;
        this.#showInputs(option?.guard ?? null);
      },
    });
    this.root.querySelector("[data-cancel]").addEventListener("click", () => this.modal.close());
    this.root.addEventListener("close", () => this.#showInputs(null)); // the rows go with the dialog: nothing typed stays for the next guard
    this.root.querySelector("form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const chosen = this.box.selected;
      if (!chosen) return;
      this.submit.disabled = true;
      this.#say(null);
      const values = this.control ? this.control.value() : {};
      const refused = await this.hooks.attach(chosen.guard, this.scope, values);
      if (refused) {
        this.#say(refused); // the typed values stay: the user corrects one and attaches again
        this.submit.disabled = false;
        return;
      }
      this.modal.close(); // first: closing gives the focus back to where the dialog was opened, the popup then takes it
      await this.hooks.attached(this.scope);
    });
  }

  /** Open it for a scope: `guards` is the library (with its attachments), `schema` the rule builder's guard schema. */
  open({ scope, guards, schema }) {
    this.scope = scope;
    this.box.input.value = "";
    this.box.selected = null;
    this.submit.disabled = true;
    this.#showInputs(null);
    this.#say(null);
    this.box.setOptions(
      model.attachable(guards, scope.type, scope.id).map((guard) => ({ value: guard.id, label: guard.name, description: model.summaryLine(guard, schema), keywords: guard.description ?? "", guard })),
    );
    this.scopeText.textContent = t(`guards.attach_to_${scope.type}`, { name: scope.name });
    this.modal.open();
    this.box.focus();
  }

  /** The rows of the chosen guard's inputs, or nothing (no guard, no action, an action that declares none). */
  async #showInputs(guard) {
    this.control = null;
    this.inputs.replaceChildren();
    this.inputs.hidden = true;
    this.empty.hidden = true;
    this.#explorerButton(false);
    const turn = (this.turn = (this.turn ?? 0) + 1);
    if (!guard?.runs_action_id || !this.hooks.inputsOf) return;
    const found = await this.hooks.inputsOf(guard);
    if (turn !== this.turn || this.box.selected?.guard !== guard || !found.inputs.length) return; // another guard was chosen meanwhile
    this.control = inputsControl({
      key: "guard_attach_inputs",
      inputs: found.inputs,
      values: {},
      scopeType: this.scope.type,
      label: t("guards.inputs.of_action", { action: found.action.name || "?" }),
      source: this.hooks.source?.(this.scope) ?? null,
      save: async () => null, // nothing is stored before Attach: it sends the rows
    });
    this.control.status.hidden = true; // no "saved" here: Attach saves
    this.inputs.replaceChildren(this.control.element);
    this.inputs.hidden = false;
    const required = found.inputs.some((spec) => spec.required && !String(spec.default ?? "").trim());
    this.empty.textContent = required ? model.emptyRequiredText(guard) : "";
    this.empty.hidden = !required;
    this.#explorerButton(true);
  }

  /** The explorer button beside the close button: there while the rows are. */
  #explorerButton(shown) {
    if (shown && this.hooks.explore) drawExplorerButton(this.root, () => this.hooks.explore(this.scope, this.root.querySelector("[data-explorer-node]")));
    const button = this.root.querySelector("[data-explorer-node]");
    if (button) button.hidden = !shown;
  }

  #say(message) {
    this.error.textContent = message ?? "";
    this.error.hidden = !message;
  }
}
