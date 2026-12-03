/* The Conditions dialog of an If node (card #451): the rule builder with expression rows (components/rule-builder.js, schema `expression` made by
 * conditions-schema.js) on the left, and on the right the options (Case sensitive, which is only about the strings of the conditions), the limits and what the
 * outputs mean. The node's name is in the title, as in every dialog that edits something of one thing. *Done* saves what was changed (the tree and the case
 * switch, two settings of the node) and closes; *Cancel* and Escape leave everything as it was. A refusal of the server stays in the dialog: the text in the footer
 * and, when the server names the place (`items[1]`), on that row. */
import { ActionDialog } from "../components/action-dialog.js";
import { Checkbox } from "../components/checkbox.js";
import { RuleBuilder } from "../components/rule-builder.js";
import { countConditions, hasType, problemOf, problemsOf } from "../components/expression-model.js";
import { suggestErrorKindsWhen } from "./error-kind-suggest.js";
import { mentionsErrorKind } from "./error-kinds-model.js";
import { suggestReferences } from "./reference-suggest.js";
import { CONFIRM_DEPTH, expressionSpec, footerText } from "./conditions-schema.js";
import { t } from "../i18n.js";

export class ConditionsDialog extends ActionDialog {
  /**
   * @param {import("../components/modal.js").Modal} modal the markup of components/conditions_modal.html
   * @param {{confirm: (options: object) => void}} hooks `confirm`: asks the question of components/confirm-dialog.js (the page's one)
   */
  constructor(modal, { confirm }) {
    super(modal, t("editor.conditions.could_not_save"));
    this.confirm = confirm;
    this.form = this.root.querySelector("form");
    this.treeBox = this.root.querySelector("[data-conditions-tree]");
    this.options = this.root.querySelector("[data-conditions-options]");
    this.count = this.root.querySelector("[data-conditions-count]");
    this.depth = this.root.querySelector("[data-conditions-depth]");
    this.footer = this.root.querySelector("[data-conditions-footer]");
    this.chip = this.root.querySelector("[data-modal-chip]");
    this.builder = null;
    this.job = null;
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.run(() => this.#save());
    });
    this.cancelButton.addEventListener("click", () => this.modal.close());
    this.root.addEventListener("close", () => this.job?.onClosed?.());
  }

  /**
   * @param {object} job
   * @param {string} job.name the name of the node, in the title
   * @param {string} job.kind the name of its kind, in the chip
   * @param {object} job.setting the server's description of the `conditions` setting (`value_types`, `limits`)
   * @param {object} job.tree the tree stored now
   * @param {{label: string, value: boolean, save: (value: boolean) => Promise<string|null>}|null} job.caseSwitch the node's case switch
   * @param {object|null} job.source what the graph offers the `${...}` suggestions (editor.suggestions)
   * @param {(tree: object) => Promise<string|null>} job.save saves the tree, resolves to null or to why it was refused
   * @param {(tree: object) => void} job.onSaved tells the control that the tree is stored
   * @param {() => void} [job.onClosed] called once the dialog is closed, however
   */
  open(job) {
    this.job = job;
    this.setError("");
    this.titleEl.textContent = t("editor.conditions.title", { name: job.name });
    this.chip.textContent = job.kind;
    this.spec = expressionSpec(job.setting);
    this.builder = new RuleBuilder(this.treeBox, { expression: this.spec }, {
      onChange: (tree) => this.#changed(tree),
      confirm: (options) => this.confirm(options),
      decorate: (input, role, current) => this.#decorate(input, role, current),
    });
    this.tree = structuredClone(job.tree);
    this.builder.load(this.tree);
    this.caseBox = job.caseSwitch ? this.#caseBox(job.caseSwitch) : null;
    this.options.replaceChildren(...(this.caseBox ? [this.caseBox.element, this.caseNote] : []));
    this.options.closest("section").hidden = !this.caseBox;
    this.#changed(this.tree);
    this.modal.open();
    this.treeBox.querySelector("[data-rb-key^='left-']")?.focus();
  }

  /** The suggestions of a text field: `${...}` references (no secret: a branch could reveal it), and the error kinds for the text compared with an error kind. */
  #decorate(input, role, current) {
    if (!this.job.source) return;
    suggestReferences(input, this.job.source, { allowSecrets: false });
    if (role === "right") suggestErrorKindsWhen(input, () => mentionsErrorKind(current().left));
  }

  #caseBox({ label, value }) {
    const box = new Checkbox({ label, checked: value });
    box.input.dataset.conditionsCase = "";
    this.caseNote = Object.assign(document.createElement("p"), { className: "cd-note" });
    this.caseNote.id = "conditions-case-note";
    box.input.setAttribute("aria-describedby", this.caseNote.id);
    return box;
  }

  /** The tree changed: the numbers beside it, the case switch (it needs a String condition), the footer line. */
  #changed(tree) {
    this.tree = tree;
    this.count.textContent = t("editor.conditions.limits_count", { count: countConditions(tree), max: this.spec.maxConditions });
    this.depth.textContent = t("editor.conditions.limits_depth", { from: CONFIRM_DEPTH, max: this.spec.maxDepth });
    if (this.caseBox) {
      const strings = hasType(tree, "string");
      this.caseBox.input.disabled = !strings;
      this.caseNote.textContent = strings ? t("editor.conditions.case_note") : t("editor.conditions.case_none");
    }
    this.#footer(problemsOf(this.spec, tree));
  }

  #footer(problems) {
    const text = footerText(problems);
    this.footer.textContent = text || t("editor.conditions.saved_with_node");
    this.footer.dataset.level = [...problems.values()].some((p) => p.level === "error") ? "error" : "";
  }

  /** Save what changed: the tree, then the case switch. A refusal of the tree is shown on its row and thrown, so the dialog says it and stays. */
  async #save() {
    const tree = this.builder.read();
    if (JSON.stringify(tree) !== JSON.stringify(this.job.tree)) {
      const message = await this.job.save(tree);
      if (message) {
        const { path, text } = problemOf(message);
        this.builder.setProblems(new Map([[path, { level: "error", text }]]));
        this.#footer(new Map([[path, { level: "error", text }]]));
        throw new Error(message);
      }
      this.job.onSaved(tree);
    }
    const sw = this.job.caseSwitch;
    if (sw && this.caseBox && !this.caseBox.input.disabled && this.caseBox.checked !== sw.value) {
      const message = await sw.save(this.caseBox.checked);
      if (message) throw new Error(message);
    }
  }
}
