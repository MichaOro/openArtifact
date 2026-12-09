/* The first register of a Switch node's window (ADR-167): the Rules. Each rule is a card with the name of its output and the rule builder of the If node's
 * conditions (components/rule-builder.js, the schema made by conditions-schema.js); on the right are the options (Case sensitive), what happens when no rule
 * holds (the fallback), the limits and what the outputs mean. The window (node-window.js) owns the title, the registers, the footer and *Done* / *Cancel*;
 * this fills the register and says what it needs from them, as conditions-panel.js does for the If node:
 *
 *   element   the register's content
 *   focus()   where the focus starts (the value of the first rule)
 *   dirty()   whether the rules, the fallback or the case switch differ from what the node stores
 *   save()    saves the rules, then the fallback, then the case switch (settings of the node); resolves when stored, throws the server's refusal after showing it
 *             on the rule and the row it names, so the window says it and stays open
 *
 * The rules are saved first because the server gives a new rule its id and moves the connections of the outputs with the rules; a fallback that is the output of a
 * rule is written with the id the rule has by then.
 */
import { Checkbox } from "../components/checkbox.js";
import { RuleBuilder } from "../components/rule-builder.js";
import { moveButtons } from "../components/move-buttons.js";
import { icon } from "../components/icons.js";
import { countConditions, hasType, newGroup, problemsOf } from "../components/expression-model.js";
import { suggestErrorKindsWhen } from "./error-kind-suggest.js";
import { mentionsErrorKind } from "./error-kinds-model.js";
import { suggestReferences } from "./reference-suggest.js";
import { ReferenceNames } from "./reference-names.js";
import { createControl } from "./setting-controls.js";
import { expressionSpec, footerText } from "./conditions-schema.js";
import { entryOf, fallbackOf, fallbackSettings, moveEntry, readRules, refusalOf, ruleLabel, withoutEntry } from "./switch-model.js";
import { registerNodeWindow } from "./node-window-model.js";
import { t } from "../i18n.js";

/** The settings this register holds. */
const HELD = ["rules", "fallback", "fallback_rule", "fallback_name", "case_sensitive"];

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
 * @param {object} context what the window gives a register (see conditions-panel.js)
 */
export function buildSwitchPanel({ node, type, editor, source, confirm, status }) {
  const setting = (key) => type.settings.find((s) => s.key === key);
  const rulesSetting = setting("rules");
  const caseSetting = setting("case_sensitive");
  const spec = expressionSpec(rulesSetting);
  const maxRules = rulesSetting.max_rules;
  const maxName = rulesSetting.max_name_length;
  const names = source?.nodes ? new ReferenceNames(() => source.nodes()) : null;
  const shown = (tree) => (names ? names.displayValue(tree) : tree);
  const kept = (tree) => (names ? names.storedValue(tree) : tree);
  const stored = (key) => node.config?.[key] ?? setting(key)?.default ?? "";

  let uids = 0;
  const entries = (Array.isArray(node.config?.rules) && node.config.rules.length ? node.config.rules : rulesSetting.default).map((rule) =>
    entryOf((uids += 1), rule, shown(structuredClone(rule.conditions))),
  );
  const builders = new Map(); // uid -> {builder, card, number, nameInput, tools}
  let choice = fallbackOf(node.config ?? {}, entries);
  let elseName = String(stored("fallback_name"));
  const caseOn = (node.config?.case_sensitive ?? caseSetting.default) !== false;
  const baseline = { rules: JSON.stringify(readRules(entries)), fallback: JSON.stringify(fallbackSettings(choice, elseName)) };

  const element = make("div", "cd-wrap");
  element.dataset.switchRules = "";
  const body = make("div", "cd-body");
  const left = make("div", "sw-rules");
  const list = make("ol", "sw-list");
  list.setAttribute("aria-label", t("editor.switch.rules_label"));
  const add = make("button", "button button--ghost button--sm sw-add");
  add.type = "button";
  add.dataset.switchAdd = "";
  add.append(icon("plus"), make("span", "", t("editor.switch.add_rule")));
  left.append(list, add);
  const sideBox = make("div", "cd-side");
  body.append(left, sideBox);
  element.append(body);

  // ── the options and the limits ──
  const caseNote = Object.assign(make("p", "cd-note"), { id: "switch-case-note" });
  const caseBox = new Checkbox({ label: caseSetting.label, checked: caseOn });
  caseBox.input.dataset.switchCase = "";
  caseBox.input.setAttribute("aria-describedby", caseNote.id);
  const optionsBox = make("div");
  optionsBox.append(caseBox.element, caseNote);
  const countRules = make("p");
  const countConds = make("p");

  // ── the fallback ──
  const fallbackBox = make("div", "sw-fallback");
  const fallbackControl = createControl(setting("fallback"), choice.fallback, async (value) => {
    choice = { ...choice, fallback: value, entry: value === "rule" ? choice.entry ?? entries[0] : null };
    drawFallback();
    return null;
  }, null);
  fallbackControl.input.dataset.switchFallback = "";
  const nameControl = createControl(setting("fallback_name"), elseName, async (value) => {
    elseName = String(value ?? "");
    return null;
  }, null);
  nameControl.input.dataset.switchElseName = "";
  const ruleHost = make("div");

  /** The choice of the rule whose output the fallback takes: made again when the rules change, as the names of the choices do. */
  function drawRuleChoice() {
    const wrap = make("div", "field");
    const label = make("label", "field__label", setting("fallback_rule").label);
    const select = make("select", "field__control");
    select.id = "switch-fallback-rule";
    label.htmlFor = select.id;
    select.dataset.switchFallbackRule = "";
    entries.forEach((entry, index) => select.append(new Option(t("editor.switch.rule_choice", { rule: ruleLabel(index + 1, entry.name) }), String(entry.uid))));
    select.value = String((choice.entry ?? entries[0]).uid);
    select.addEventListener("change", () => {
      choice = { ...choice, entry: entries.find((entry) => String(entry.uid) === select.value) ?? null };
    });
    wrap.append(label, select);
    ruleHost.replaceChildren(wrap);
  }

  function drawFallback() {
    fallbackControl.input.value = choice.fallback;
    nameControl.element.hidden = choice.fallback !== "else";
    ruleHost.hidden = choice.fallback !== "rule";
    if (choice.fallback === "rule") {
      choice.entry ??= entries[0];
      drawRuleChoice();
    }
  }
  fallbackBox.append(fallbackControl.element, ruleHost, nameControl.element);
  if (choice.fallback === "rule") drawRuleChoice();

  sideBox.append(
    side(t("editor.conditions.options"), optionsBox),
    side(t("editor.switch.fallback_heading"), fallbackBox),
    side(t("editor.conditions.limits"), countRules, countConds),
    side(t("editor.conditions.outputs"), Object.assign(make("p"), { textContent: t("editor.switch.outputs_text") })),
  );

  // ── the rules ──
  const trees = () => entries.map((entry) => entry.tree);
  const problems = () => {
    const found = new Map();
    entries.forEach((entry, index) => {
      for (const [path, problem] of problemsOf(spec, entry.tree)) found.set(`${index + 1}.${path}`, problem);
    });
    return found;
  };
  const refresh = () => {
    const all = trees();
    countRules.textContent = t("editor.switch.limits_rules", { count: entries.length, max: maxRules });
    countConds.textContent = t("editor.conditions.limits_count", { count: all.reduce((sum, tree) => sum + countConditions(tree), 0), max: spec.maxConditions * entries.length });
    const strings = all.some((tree) => hasType(tree, "string"));
    caseBox.input.disabled = !strings;
    caseNote.textContent = strings ? t("editor.conditions.case_note") : t("editor.conditions.case_none");
    const found = problems();
    const text = footerText(found);
    status(text || t("editor.conditions.saved_with_node"), [...found.values()].some((p) => p.level === "error") ? "error" : "");
  };
  const decorate = (input, role, current) => {
    if (!source) return;
    suggestReferences(input, source, { allowSecrets: false });
    if (role === "right") suggestErrorKindsWhen(input, () => mentionsErrorKind(current().left));
  };

  /** The card of a rule: its place, the name of its output, the arrows and the bin, and the conditions below. */
  function makeCard(entry) {
    const card = make("li", "sw-rule");
    card.dataset.switchRule = "";
    const head = make("div", "sw-rule__head");
    const number = make("span", "sw-rule__number");
    const nameInput = make("input", "field__control sw-rule__name");
    nameInput.type = "text";
    nameInput.maxLength = maxName;
    nameInput.value = entry.name;
    nameInput.dataset.switchName = "";
    nameInput.addEventListener("input", () => {
      entry.name = nameInput.value;
      if (choice.fallback === "rule") drawRuleChoice();
    });
    const tools = make("span", "sw-rule__tools");
    const arrows = moveButtons({ name: "", onMove: (step) => move(entries.indexOf(entry), entries.indexOf(entry) + step) });
    const bin = make("button", "icon-button icon-button--sm");
    bin.type = "button";
    bin.dataset.switchRemove = "";
    bin.append(icon("trash"));
    bin.addEventListener("click", () => remove(entries.indexOf(entry)));
    tools.append(arrows.up, arrows.down, bin);
    head.append(number, nameInput, tools);
    const treeBox = make("div", "sw-rule__tree");
    treeBox.dataset.conditionsTree = "";
    card.append(head, treeBox);
    const builder = new RuleBuilder(treeBox, { expression: spec }, { onChange: (tree) => { entry.tree = tree; refresh(); }, confirm, decorate });
    builder.load(entry.tree);
    builders.set(entry.uid, { builder, card, number, nameInput, arrows, bin });
    return card;
  }

  /** The numbers, the names the cards give themselves for a screen reader, and which arrows and bin can be used: after every change of the list. */
  function renumber() {
    entries.forEach((entry, index) => {
      const part = builders.get(entry.uid);
      const place = index + 1;
      part.number.textContent = String(place);
      part.nameInput.placeholder = t("editor.switch.name_placeholder", { n: place });
      part.nameInput.setAttribute("aria-label", t("editor.switch.name_label", { n: place }));
      part.arrows.up.setAttribute("aria-label", t("common.move_up", { name: t("editor.switch.rule_n", { n: place }) }));
      part.arrows.down.setAttribute("aria-label", t("common.move_down", { name: t("editor.switch.rule_n", { n: place }) }));
      part.arrows.update({ index, last: entries.length - 1 });
      part.bin.setAttribute("aria-label", t("editor.switch.remove_rule", { n: place }));
      part.bin.disabled = entries.length === 1;
      part.card.setAttribute("aria-label", t("editor.switch.rule_n", { n: place }));
    });
    add.disabled = entries.length >= maxRules;
    if (choice.fallback === "rule") drawRuleChoice();
    refresh();
  }

  function place() {
    list.replaceChildren(...entries.map((entry) => builders.get(entry.uid).card));
    renumber();
  }

  function move(from, to) {
    const next = moveEntry(entries, from, to);
    if (next === entries) return;
    entries.splice(0, entries.length, ...next);
    place();
    builders.get(entries[to].uid).arrows[to > from ? "down" : "up"].focus();
  }

  function remove(index) {
    const gone = entries[index];
    const next = withoutEntry(entries, index);
    if (next === entries) return;
    entries.splice(0, entries.length, ...next);
    builders.delete(gone.uid);
    if (choice.entry === gone) choice = { fallback: choice.fallback === "rule" ? "none" : choice.fallback, entry: null };
    drawFallback();
    place();
    builders.get(entries[Math.min(index, entries.length - 1)].uid).nameInput.focus();
  }

  add.addEventListener("click", () => {
    if (entries.length >= maxRules) return;
    const entry = entryOf((uids += 1), { name: "" }, newGroup(spec, "all"));
    entries.push(entry);
    list.append(makeCard(entry));
    renumber();
    builders.get(entry.uid).card.querySelector("[data-rb-key^='left-']")?.focus();
  });

  for (const entry of entries) list.append(makeCard(entry));
  renumber();
  drawFallback();

  const rulesChanged = () => JSON.stringify(readRules(entries)) !== baseline.rules;
  const fallbackChanged = () => JSON.stringify(fallbackSettings(choice, elseName)) !== baseline.fallback;
  const caseChanged = () => !caseBox.input.disabled && caseBox.checked !== caseOn;

  /** Write the settings of the fallback that differ from what the node stores: an unset one is its default, so `null` against a default is no change. */
  async function saveFallback() {
    const wanted = fallbackSettings(choice, elseName);
    for (const key of ["fallback", "fallback_rule", "fallback_name"]) {
      const standing = setting(key).default ?? "";
      if ((wanted[key] ?? standing) === (node.config?.[key] ?? standing)) continue;
      const message = await editor.saveSetting(node, setting(key), wanted[key]);
      if (message) throw new Error(message);
    }
  }

  return {
    element,
    focus: () => list.querySelector("[data-rb-key^='left-']")?.focus(),
    dirty: () => rulesChanged() || fallbackChanged() || caseChanged() || fallbackControl.isDirty() || nameControl.isDirty(),
    /** Save what changed: the rules (then the ids the server gave are kept), the fallback, the case switch. A refusal of the rules is shown on its rule and row and thrown. */
    async save() {
      if (rulesChanged()) {
        const rules = readRules(entries).map((rule) => ({ ...rule, conditions: kept(rule.conditions) }));
        const message = await editor.saveSetting(node, rulesSetting, rules);
        if (message) {
          const refusal = refusalOf(message);
          const part = refusal.rule ? builders.get(entries[refusal.rule - 1]?.uid) : null;
          part?.builder.setProblems(new Map([[refusal.path, { level: "error", text: refusal.text }]]));
          status(refusal.text, "error");
          throw new Error(message);
        }
        const savedRules = node.config?.rules ?? [];
        entries.forEach((entry, index) => {
          entry.id = savedRules[index]?.id ?? entry.id;
        });
        baseline.rules = JSON.stringify(readRules(entries));
      }
      await saveFallback();
      baseline.fallback = JSON.stringify(fallbackSettings(choice, elseName));
      if (caseChanged()) {
        const message = await editor.saveSetting(node, caseSetting, caseBox.checked);
        if (message) throw new Error(message);
      }
    },
  };
}

registerNodeWindow({
  kind: "switch",
  main: {
    key: "rules",
    label: () => t("editor.switch.heading"),
    holds: HELD,
    build: buildSwitchPanel,
  },
  about: () => t("editor.node_window.switch_about"),
});
