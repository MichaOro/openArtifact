/* The condition tree of an If node as the editor reads it: `{type: "group", mode: "all" | "any", items: [group | condition]}` with conditions
 * `{type: "condition", value_type, operator, left, right}`. The server judges the tree (engine/conditions.py); these are the small pure helpers the card's
 * caption and the setting's summary need, and nothing that decides what is valid. Editing the tree is components/expression-model.js (card #451). */

/** The tree a new If node starts with: one group "all" with one empty string condition (the server's default says the same). */
export const DEFAULT_TREE = Object.freeze({
  type: "group",
  mode: "all",
  items: [{ type: "condition", value_type: "string", operator: "equals", left: "", right: "" }],
});

const isGroup = (item) => item !== null && typeof item === "object" && item.type === "group" && Array.isArray(item.items);

/** The conditions of a tree in reading order (depth first); anything that is no group or condition is skipped. */
export function conditionsOf(tree) {
  const found = [];
  const walk = (item) => {
    if (isGroup(item)) item.items.forEach(walk);
    else if (item !== null && typeof item === "object" && item.type === "condition") found.push(item);
  };
  walk(tree);
  return found;
}

/** The first condition of the tree, or null. */
export const firstCondition = (tree) => conditionsOf(tree)[0] ?? null;

/** How many conditions the tree has. */
export const countConditions = (tree) => conditionsOf(tree).length;

/** How deep the groups are nested (a lone group is 1). */
export function depthOf(tree) {
  const walk = (item) => (isGroup(item) ? 1 + Math.max(0, ...item.items.map(walk)) : 0);
  return walk(tree);
}
