/* The data of a list of rules, without a DOM (rule-list.js draws it): a rule is `{when, action, name, enabled}` plus,
 * while a dialog is open, `removed` (taken out of the list but still there, so Undo can reach it until it is saved).
 * Every change returns a new list, the original is never changed. The shape that is saved is `kept(rules)`. */
import { t } from "../i18n.js";
import * as model from "./rule-model.js";

/** What a rule does: its `actions` (the card rules: one to six `{action, params}`) or its one `action` with its `params` (retention, guards). */
const doing = (r) => (r.actions ? { actions: r.actions } : { action: r.action, ...(r.params ? { params: r.params } : {}) });

/** Why a rule is off when the application switched it off (`disabled_reason`, the loop guard of the moves, card #369): kept with the rule while it is off,
 * gone as soon as it is on (the server forgets it too). */
const reasonOf = (r) => (r.enabled === false && r.disabled_reason ? { disabled_reason: r.disabled_reason } : {});

/** What a dialog holds for stored rules: a rule from before names and switches reads as unnamed and on. */
export const normalize = (rules) => (rules ?? []).map((r) => ({ when: r.when, ...doing(r), name: r.name ?? "", enabled: r.enabled !== false, ...reasonOf(r) }));

/** A rule is called by its name, else "Rule N" (N counted from one in the list). */
export const labelOf = (rule, index) => rule.name?.trim() || t("components.rule_set.rule", { number: index + 1 });

export const patch = (rules, index, change) => rules.map((r, i) => (i === index ? { ...r, ...change } : r));
export const setEnabled = (rules, index, enabled) => patch(rules, index, enabled ? { enabled, disabled_reason: undefined } : { enabled });
export const setName = (rules, index, name) => patch(rules, index, { name });

/** The list with one more rule (a new one is on and has no conditions); a full list takes no more. */
export const append = (rules, rule, max) => (rules.length >= max ? rules : [...rules, { ...rule, name: rule.name ?? "", enabled: rule.enabled !== false }]);

/** Take a rule out of the list for now: it stays, marked, until the list is saved. */
export const removeStaged = (rules, index) => patch(rules, index, { removed: true });

/** Undo `removeStaged`. */
export const restore = (rules, index) => rules.map((r, i) => {
  if (i !== index) return r;
  const { removed, ...rest } = r;
  return rest;
});

/** What is saved: the rules that are not taken out, with the name or null and the switch. */
export const kept = (rules) => rules.filter((r) => !r.removed).map((r) => ({ when: r.when, ...doing(r), name: r.name?.trim() ? r.name.trim() : null, enabled: r.enabled !== false, ...reasonOf(r) }));

/** What a row tells about its rule: the sentence, or that there are no conditions yet or that one is unfinished. A rule with several actions names
 * each in turn ("Set the state: Closed; Labels: + Shipped, − Bug, when ..."). */
export function summaryOf(rule, schema) {
  const text = model.describeRule(rule, schema);
  const found = model.actionsOf(rule).map((item) => ({ item, spec: schema.actions.find((a) => a.key === item.action) }));
  // an action whose settings name something that is not there (a state, a label) says so, in the row of the list
  const problem = found.map(({ item, spec }) => spec?.problem?.(item.params ?? {})).find(Boolean);
  if (problem) return { state: "incomplete", text: problem };
  const lacking = model.lackOf(schema, rule);
  if (lacking) return { state: "incomplete", text: lacking };
  const parts = found.map(({ item, spec }) => {
    const detail = spec?.detail?.(item.params ?? {});
    return { detail, named: detail ? `${spec.label}: ${detail}` : (spec?.label ?? item.action) };
  });
  const named = parts.map((p) => p.named).join("; ");
  const needsCondition = found.some(({ spec }) => spec?.needsCondition);
  // card rules (schema.always): no condition and not "only when" is a rule that holds for every card
  if (!text && schema.always && !rule.conditional && !needsCondition) return { state: "ok", text: t("components.rule_list.always", { action: named }) };
  if (!text) return { state: "empty", text: t("components.rule_list.no_conditions_yet") };
  if (!model.isComplete(rule.when, schema)) return { state: "incomplete", text: t("components.rule_list.unfinished") };
  // an action with settings names them in front of the conditions ("Lane meaning: Done, when Title contains x")
  return { state: "ok", text: parts.some((p) => p.detail) || found.length > 1 ? t("components.rule_list.detail_when", { action: named, conditions: model.describe(rule.when, schema) }) : text };
}

const live = (rules) => rules.map((rule, index) => ({ rule, index })).filter(({ rule }) => !rule.removed && rule.enabled);

/** How many rules are on (not taken out). */
export const countOn = (rules) => live(rules).length;

/** The sentences of the rules that are on, in the order of the list ({label, text}); a rule without conditions says nothing. */
export const activeSentences = (rules, schema) => live(rules).map(({ rule, index }) => ({ label: labelOf(rule, index), text: model.describeRule(rule, schema) })).filter((s) => s.text);
