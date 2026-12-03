/* The data of a rule builder whose conditions are expressions (card #451), without a DOM: a condition is a text, a type, an operator of that type and
 * a text to compare with, `{type: "condition", value_type, operator, left, right}`; the groups are the ones of rule-model.js (`all` / `any`, items).
 * That is the shape the server takes (engine/conditions.py). The schema is `{types: [{key, label, operators: [{key, label, unary}], hint?, insert?}],
 * maxDepth, maxConditions, confirmDepth?, problem?}`: the types and operators are the server's, the labels and hints the interface's (the If node's is
 * made by editor/conditions-schema.js). Every edit returns a new tree; what is valid stays the server's to say, these rules only keep a tree editable:
 * a group is never empty and the tree always has a condition. */
import { addItem, countConditions, depthOf, itemAt, replaceItem, setMode } from "./rule-model.js";

export { addItem, countConditions, depthOf, itemAt, replaceItem, setMode };

const typeOf = (spec, key) => spec.types.find((type) => type.key === key) ?? spec.types[0];
const operatorOf = (spec, condition) => typeOf(spec, condition.value_type).operators.find((o) => o.key === condition.operator);

/** A fresh condition of a type (the first of the schema): the first operator of the type, both texts empty. */
export function newCondition(spec, typeKey = spec.types[0].key) {
  const type = typeOf(spec, typeKey);
  return { type: "condition", value_type: type.key, operator: type.operators[0].key, left: "", right: "" };
}

/** A fresh group with one condition: a group without one is not valid, so the builder never makes one. */
export const newGroup = (spec, mode = "any") => ({ type: "group", mode, items: [newCondition(spec)] });

/** The same condition of another type: the operator stays when the new type has it (`is empty` is in every type), else it is the first one. */
export function withType(spec, condition, typeKey) {
  if (condition.value_type === typeKey) return condition;
  const type = typeOf(spec, typeKey);
  const operator = type.operators.some((o) => o.key === condition.operator) ? condition.operator : type.operators[0].key;
  return { ...condition, value_type: type.key, operator };
}

/** The same condition with another operator; the texts stay (an operator without a right value only hides it, and the value is back with the next one). */
export const withOperator = (condition, operator) => ({ ...condition, operator });

/** The same condition with a text: `side` is `left` or `right`. */
export const withText = (condition, side, text) => ({ ...condition, [side]: text });

/** Whether the operator of the condition looks at the left text only (is empty, is true): no text to compare with. */
export const isUnary = (spec, condition) => Boolean(operatorOf(spec, condition)?.unary);

/** The tree without the item at `path`; a group that is left without an item goes too, up to the root (which is only left empty when asked to, see `canRemove`). */
export function removeItem(tree, path) {
  const [head, ...rest] = path;
  const items = tree.items.flatMap((item, index) => {
    if (index !== head) return [item];
    if (!rest.length) return [];
    const inner = removeItem(item, rest);
    return inner.items.length ? [inner] : [];
  });
  return { ...tree, items };
}

/** Whether the item at `path` may be removed: the tree has to keep one condition. */
export const canRemove = (tree, path) => countConditions(removeItem(tree, path)) >= 1;

/** Whether a group may be added to the group at `path` within the server's depth limit (the root is depth 1). */
export const canNest = (path, maxDepth) => newGroupDepth(path) <= maxDepth;

/** The depth a group added to the group at `path` has (a group added to the root is 2). */
export const newGroupDepth = (path) => path.length + 2;

/** Whether adding a group to the group at `path` is where the interface asks "are you sure": from `from` on (no ban, only a hint: the server has a limit of its own). */
export const asksBeforeNesting = (path, from) => newGroupDepth(path) >= from;

/** Whether some condition of the tree has this type (the case switch of the node is only about strings). */
export function hasType(tree, typeKey) {
  return tree.items.some((item) => (item.type === "group" ? hasType(item, typeKey) : item.value_type === typeKey));
}

/** The place of an item the way the server names it: `items[2].items[0]`; the root is "". */
export const pathKey = (path) => path.map((index) => `items[${index}]`).join(".");

/** The indexes of a place the server named, or null when the text is no place. */
export function pathOf(key) {
  if (key === "") return [];
  if (!/^items\[\d+\](\.items\[\d+\])*$/.test(key)) return null;
  return [...key.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1]));
}

const PLACE = /(?:^|[:\s])((?:items\[\d+\])(?:\.items\[\d+\])*|tree): /;

/** A message of the server (the refusal of a save, a finding of the check) as `{path, text}`: its place (`items[1].items[0]`, "" for the tree itself) and what is wrong. */
export function problemOf(message) {
  const found = PLACE.exec(message);
  if (!found) return { path: "", text: message };
  return { path: found[1] === "tree" ? "" : found[1], text: message.slice(found.index + found[0].length) };
}

/** The problems the schema's own check finds in the conditions of a tree, `Map` of place to `{level, text}` (empty without a check). */
export function problemsOf(spec, tree, path = []) {
  const found = new Map();
  tree.items.forEach((item, index) => {
    const here = [...path, index];
    if (item.type === "group") {
      for (const [key, problem] of problemsOf(spec, item, here)) found.set(key, problem);
      return;
    }
    const problem = spec.problem?.(item);
    if (problem) found.set(pathKey(here), problem);
  });
  return found;
}
