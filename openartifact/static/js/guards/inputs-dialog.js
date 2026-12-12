/* What one place of a guard gives the inputs of the guard's action (ADR-177 §5.7). Two ways in, one set of rows:
 *   - the dialog "Guard inputs – NAME" (`GuardInputsDialog`, templates/components/guard_inputs_modal.html), opened by the Inputs entry of the guard's
 *     row in the shield popup: a line on what runs and where, the mapping rows, the sentence on an empty required input, and the explorer button
 *     beside the close button. Each change is saved at once (`PUT /api/guard-attachments/{id}/inputs`), as a node window saves its settings; the
 *     server's refusal (`${input.x}` on a stage, an unknown name ...) is shown at the rows;
 *   - the attach dialog (attach-dialog.js) shows the same rows once a guard that needs them is chosen, and sends them with Attach.
 * The rows are the MappingControl of the node windows (editor/setting-controls.js), so the suggestions, the names shown for node ids and the explorer
 * (which inserts into the field that has the focus of the topmost modal window) work as everywhere; the control gets the scope of the place, so a
 * field of a place that is not a node says `data-reference-scope="guard"` and the explorer copies an `input.` or `loop.` entry instead of inserting
 * it (§5.6). No mapping system of its own. */
import { createControl } from "../editor/setting-controls.js";
import { drawExplorerButton } from "../editor/mock-chrome.js";
import { typeOf } from "../editor/node-types.js";
import { t } from "../i18n.js";
import * as model from "./model.js";

/**
 * The mapping rows of a place: one MappingControl for the declared inputs of the guard's action. The field is the setting `input_values` of the
 * action kind (graph/nodes/action.yaml, the server checks a place's values by the same setting), with the label of the place and its reference scope.
 * @param {{key: string, inputs: object[], values?: object, scopeType: string, label: string, source: object, save: (value: object) => Promise<string|null>}} what
 *   `key`: what the ids of the rows are made of (one per dialog: a node window with an action's own rows may be open below it);
 *   `source`: what the editor offers a field of this place (its nodes, the loop names at a node, the contracts ...), as for a node setting
 */
export function inputsControl({ key, inputs, values = {}, scopeType, label, source, save }) {
  const declared = typeOf("action")?.settings?.find((s) => s.key === "input_values") ?? { key: "input_values", type: "mapping" };
  // the help of the node's setting speaks of "what this node runs": the place says its own words under the rows
  const setting = { ...declared, key, label, help: null, help_doc: null, references: "context", reference_scope: model.referenceScopeOf(scopeType) };
  return createControl(setting, values ?? {}, save, { ...source, node: null, inputsOf: () => inputs });
}

/** Where a place is, in the words of the intro line ("at the stage "Review""). */
export function whereText(scope) {
  switch (scope.type) {
    case "pipeline":
      return t("guards.inputs.where_pipeline", { name: scope.name });
    case "stage":
      return t("guards.inputs.where_stage", { name: scope.name });
    case "action":
      return t("guards.inputs.where_action", { name: scope.name });
    case "definition":
      return t("guards.inputs.where_definition", { name: scope.name });
    default:
      return t("guards.inputs.where_node", { name: scope.name });
  }
}

export class GuardInputsDialog {
  /**
   * @param {import("../components/modal.js").Modal} modal the #guard-inputs-modal
   * @param {{save: (attachment: object, values: object) => Promise<string|null>, source: (scope: object) => object,
   *   explore: (scope: object, opener: HTMLElement) => void, closed: () => void}} hooks
   *   `save`: send the whole mapping, null or the server's sentence; `source`: what a field of the place offers; `explore`: open the mapping explorer
   *   for the place (at the watched node, or at no node); `closed`: the dialog was closed
   */
  constructor(modal, hooks) {
    this.modal = modal;
    this.hooks = hooks;
    this.root = modal.dialog;
    this.title = this.root.querySelector(".modal__title");
    this.intro = this.root.querySelector("[data-inputs-intro]");
    this.rows = this.root.querySelector("[data-inputs-rows]");
    this.empty = this.root.querySelector("[data-inputs-empty]");
    this.control = null;
    this.root.querySelector("[data-inputs-close]").addEventListener("click", () => this.modal.close());
    // a value typed and not committed yet (Escape, a click on the backdrop) is saved as it goes: nothing typed is lost
    this.root.addEventListener("close", () => {
      if (this.control?.isDirty()) this.control.commit();
      this.control = null;
      this.hooks.closed?.();
    });
  }

  /**
   * Open it for one place.
   * @param {{attachment: object, guard: object, scope: {type: string, id: string, name: string}, inputs: object[], action: {name: string, version: number|null}, focus?: string|null}} what
   *   `focus`: the input whose field gets the focus (the Mapping tab opens the dialog on the input a reference stands in); else the first
   */
  open({ attachment, guard, scope, inputs, action, focus = null }) {
    this.attachment = attachment;
    this.title.textContent = t("guards.inputs.title", { name: guard.name });
    this.intro.textContent = model.inputsIntro({ actionName: action.name || "?", version: action.version, where: whereText(scope) });
    this.control = inputsControl({
      key: "guard_inputs",
      inputs,
      values: attachment.input_values ?? {},
      scopeType: scope.type,
      label: t("guards.inputs.of_action", { action: action.name || "?" }),
      source: this.hooks.source(scope),
      save: (values) => this.hooks.save(this.attachment, values),
    });
    this.rows.replaceChildren(this.control.element);
    const required = inputs.some((spec) => spec.required && !String(spec.default ?? "").trim());
    this.empty.textContent = required ? model.emptyRequiredText(guard) : "";
    this.empty.hidden = !required;
    drawExplorerButton(this.root, () => this.hooks.explore(scope, this.root.querySelector("[data-explorer-node]")));
    this.modal.open();
    ((focus && this.control.rows?.get(focus)) || this.control.labelTarget())?.focus({ preventScroll: true });
  }

  get isOpen() {
    return this.modal.isOpen;
  }
}
