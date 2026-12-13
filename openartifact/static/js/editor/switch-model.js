/* The rules of a Switch node as the window edits them (ADR-167), without a DOM. A rule is `{id?, name, conditions}`: the server gives the id, the name is
 * optional (the output shows "Case N" without one) and `conditions` is the tree of an If node (components/expression-model.js). The window keeps a list
 * of entries `{uid, id, name, tree}`: `uid` tells an entry from another while it has no id yet, nothing else of it is sent. The server judges what is
 * valid (engine/switch_rules.py); these are the small pure helpers the list needs: what it stores, where a refusal belongs, how a rule is named. */
import { problemOf } from "../components/expression-model.js";

/** The fallbacks in the order the window offers them: the stored values of the setting `fallback`. */
export const FALLBACKS = ["none", "else", "rule"];

/** What the window stores of its entries: the rules in order, an id only where the server gave one, the name without the blanks around it. */
export function readRules(entries) {
  return entries.map((entry) => ({ ...(entry.id ? { id: entry.id } : {}), name: entry.name.trim(), conditions: entry.tree }));
}

/** An entry from a stored rule (the tree is as the window shows it, see `ReferenceNames.displayValue`). */
export const entryOf = (uid, rule, tree = rule.conditions) => ({ uid, id: rule.id ?? null, name: String(rule.name ?? ""), tree });

/** The entries with the one at `from` moved to `to` (a new list; the places are counted from 0, a place outside the list leaves it as it is). */
export function moveEntry(entries, from, to) {
  if (from === to || from < 0 || to < 0 || from >= entries.length || to >= entries.length) return entries;
  const rest = entries.filter((_, index) => index !== from);
  rest.splice(to, 0, entries[from]);
  return rest;
}

/** The entries without the one at `index`; the last rule cannot be removed (a Switch needs one), so the list is then as it was. */
export const withoutEntry = (entries, index) => (entries.length > 1 ? entries.filter((_, at) => at !== index) : entries);

/** How a rule is named in a list of choices and in the words for a screen reader: `Rule 2`, or `Rule 2: Gold` once it has a name. */
export function ruleLabel(place, name) {
  const text = String(name ?? "").trim();
  return text ? `${place}: ${text}` : String(place);
}

/** The refusal of the server as `{rule, path, text}`: the place (counted from 1) of the rule it names, the place in its tree (`items[0]`, "" for the tree itself)
 * and what is wrong; `rule` is null for a refusal that is about the list (too many rules). */
export function refusalOf(message) {
  const found = /^(?:'[^']*':\s*)?Rule (\d+)(?: \([^)]*\))?: ([\s\S]*)$/.exec(message);
  if (!found) return { rule: null, path: "", text: message };
  return { rule: Number(found[1]), ...problemOf(found[2]) };
}

/** The choice of the setting `fallback` as the entries and the stored settings say it: `{fallback, entry}` (the entry whose output a fallback `rule` takes; null otherwise). */
export function fallbackOf(config, entries) {
  const fallback = FALLBACKS.includes(config?.fallback) ? config.fallback : "none";
  const entry = fallback === "rule" ? entries.find((each) => each.id && each.id === config?.fallback_rule) ?? null : null;
  return { fallback: fallback === "rule" && !entry ? "none" : fallback, entry };
}

/** What the window writes for the three settings of the fallback, by the choice: the id is that of the entry once the rules are stored (null: not yet). */
export function fallbackSettings(choice, name) {
  return {
    fallback: choice.fallback,
    fallback_rule: choice.fallback === "rule" ? choice.entry?.id ?? null : null,
    fallback_name: name.trim() === "" ? null : name.trim(),
  };
}
