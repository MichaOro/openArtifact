/* The first register of an If node's window (card #451, #456): the Conditions. The rule builder with expression rows (components/rule-builder.js, schema
 * `expression` made by conditions-schema.js) on the left, and on the right the options (Case sensitive, which is only about the strings of the conditions),
 * the limits and what the outputs mean. It is what the dialog of card #451 was, now a panel of the node window (node-window.js): the window owns the
 * title, the registers, the footer and *Done* / *Cancel*; this fills the register and says what it needs from them:
 *
 *   element   the register's content
 *   focus()   where the focus starts (the first text of the tree)
 *   dirty()   whether the tree or the case switch differs from what the node stores
 *   save()    saves the tree, then the case switch (two settings of the node); resolves when stored, throws the server's refusal after showing it on the
 *             row it names (`items[1]`), so the window says it and stays open
 *
 * This file also makes the If known to the window (registerNodeWindow): the name of the register, the settings it holds, the line about the node.
 */
import { Checkbox } from "../components/checkbox.js";
import { RuleBuilder } from "../components/rule-builder.js";
import { countConditions, hasType, problemOf, problemsOf } from "../components/expression-model.js";
import { suggestErrorKindsWhen } from "./error-kind-suggest.js";
import { mentionsErrorKind } from "./error-kinds-model.js";
import { suggestReferences } from "./reference-suggest.js";
import { ReferenceNames } from "./reference-names.js";
import { DEFAULT_TREE } from "./conditions-model.js";
import { CONFIRM_DEPTH, dialogSettings, expressionSpec, footerText } from "./conditions-schema.js";
import { registerNodeWindow } from "./node-window-model.js";
import { t } from "../i18n.js";

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

function side(title, ...children) {
  const section = make("section");
  section.append(make("h3", "", title), ...children);
  return section;
}

/**
 * @param {object} context what the window gives a register
 * @param {object} context.node the node (its stored values are what *Done* compares with)
 * @param {{settings: object[]}} context.type the kind's description
 * @param {{saveSetting: (node: object, setting: object, value: unknown) => Promise<string|null>}} context.editor saves a setting, resolves to null or to why it was refused
 * @param {object|null} context.source what the graph offers the `${...}` suggestions (editor.suggestions)
 * @param {(options: object) => void} context.confirm asks the question of components/confirm-dialog.js (the page's one)
 * @param {(text: string, level?: string) => void} context.status the line in the window's footer
 */
export function buildConditionsPanel({ node, type, editor, source, confirm, status }) {
  const setting = type.settings.find((s) => s.key === "conditions");
  const caseSetting = type.settings.find((s) => s.key === "case_sensitive") ?? null;
  const stored = node.config?.conditions ?? setting.default;
  const spec = expressionSpec(setting);

  const body = make("div", "cd-body");
  const treeBox = make("div", "cd-tree");
  treeBox.dataset.conditionsTree = "";
  const sideBox = make("div", "cd-side");
  const count = make("p");
  const depth = make("p");
  const optionsBox = make("div");
  const caseNote = Object.assign(make("p", "cd-note"), { id: "conditions-case-note" });
  const caseOn = caseSetting ? (node.config?.case_sensitive ?? caseSetting.default) !== false : true;
  const caseBox = caseSetting ? new Checkbox({ label: caseSetting.label, checked: caseOn }) : null;
  if (caseBox) {
    caseBox.input.dataset.conditionsCase = "";
    caseBox.input.setAttribute("aria-describedby", caseNote.id);
    optionsBox.append(caseBox.element, caseNote);
  }
  const sections = [];
  if (caseBox) sections.push(side(t("editor.conditions.options"), optionsBox));
  sections.push(side(t("editor.conditions.limits"), count, depth), side(t("editor.conditions.outputs"), Object.assign(make("p"), { textContent: t("editor.conditions.outputs_text") })));
  sideBox.append(...sections);
  body.append(treeBox, sideBox);
  const element = make("div", "cd-wrap");
  element.append(body);

  const footer = (problems) => {
    const text = footerText(problems);
    status(text || t("editor.conditions.saved_with_node"), [...problems.values()].some((p) => p.level === "error") ? "error" : "");
  };
  const changed = (tree) => {
    count.textContent = t("editor.conditions.limits_count", { count: countConditions(tree), max: spec.maxConditions });
    depth.textContent = t("editor.conditions.limits_depth", { from: CONFIRM_DEPTH, max: spec.maxDepth });
    if (caseBox) {
      const strings = hasType(tree, "string");
      caseBox.input.disabled = !strings;
      caseNote.textContent = strings ? t("editor.conditions.case_note") : t("editor.conditions.case_none");
    }
    footer(problemsOf(spec, tree));
  };
  /** The suggestions of a text field: `${...}` references (no secret: a branch could reveal it), and the error kinds for the text compared with an error kind. */
  const decorate = (input, role, current) => {
    if (!source) return;
    suggestReferences(input, source, { allowSecrets: false });
    if (role === "right") suggestErrorKindsWhen(input, () => mentionsErrorKind(current().left));
  };
  const builder = new RuleBuilder(treeBox, { expression: spec }, { onChange: changed, confirm, decorate });
  // the window shows the names of the nodes the texts refer to, never their ids, and saves the ids (ADR-082, update of 2026-12-06): one converter both ways, so a
  // node that is gone goes back to its own id
  const names = source?.nodes ? new ReferenceNames(() => source.nodes()) : null;
  const shownTree = (tree) => (names ? names.displayValue(tree) : tree);
  builder.load(shownTree(structuredClone(stored && typeof stored === "object" ? stored : DEFAULT_TREE)));
  const baseline = JSON.stringify(builder.read());
  changed(builder.read());

  return {
    element,
    focus: () => treeBox.querySelector("[data-rb-key^='left-']")?.focus(),
    dirty: () => JSON.stringify(builder.read()) !== baseline || (caseBox !== null && !caseBox.input.disabled && caseBox.checked !== caseOn),
    /** Save what changed: the tree, then the case switch. A refusal of the tree is shown on its row and thrown, so the window says it and stays. */
    async save() {
      const tree = builder.read();
      if (JSON.stringify(tree) !== baseline) {
        const message = await editor.saveSetting(node, setting, names ? names.storedValue(tree) : tree);
        if (message) {
          const { path, text } = problemOf(message);
          builder.setProblems(new Map([[path, { level: "error", text }]]));
          footer(new Map([[path, { level: "error", text }]]));
          throw new Error(message);
        }
      }
      if (caseBox && !caseBox.input.disabled && caseBox.checked !== caseOn) {
        const message = await editor.saveSetting(node, caseSetting, caseBox.checked);
        if (message) throw new Error(message);
      }
    },
  };
}

registerNodeWindow({
  kind: "if",
  main: {
    key: "conditions",
    label: () => t("editor.conditions.heading"),
    holds: ["conditions", ...dialogSettings("conditions")],
    build: buildConditionsPanel,
  },
  about: () => t("editor.node_window.if_about"),
});
