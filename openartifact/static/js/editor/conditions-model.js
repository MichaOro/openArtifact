/* The condition tree of an If node as the editor reads it (card #450): `{type: "group", mode: "all" | "any", items: [group | condition]}` with
 * conditions `{type: "condition", value_type, operator, left, right}`. The server judges the tree (engine/conditions.py); these are the
 * small pure helpers the card's caption and the setting's control need, and nothing that decides what is valid. */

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

/**
 * The text of a tree for the field: indented JSON.
 * @param {object|null} tree
 */
export const treeText = (tree) => JSON.stringify(tree ?? DEFAULT_TREE, null, 2);

/**
 * The tree a text holds, or why it is not one. Only what the editor can say without the server's rules: JSON, an object, a group on top.
 * @param {string} text
 * @returns {{tree: object}|{error: string}}
 */
export function readTree(text) {
  let tree;
  try {
    tree = JSON.parse(text);
  } catch (error) {
    return { error: error.message };
  }
  if (tree === null || typeof tree !== "object" || Array.isArray(tree)) return { error: "not an object" };
  if (tree.type !== "group") return { error: "the top level must be a group" };
  return { tree };
}
