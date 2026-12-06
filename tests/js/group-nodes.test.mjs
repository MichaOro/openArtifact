/* The nodes of an accordion level in the Grouped board view (tasks/group-nodes.js): a row per child, the nested accordion under a row that is a
 * parent itself (its count, its progress in words, the way to the window with all its children, its rows when open), the archive row last. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { FakeNode, installDocument, uninstallDocument } from "./support.mjs";

beforeEach(() => installDocument(["chevron-down", "expand"]));
afterEach(uninstallDocument);

const { groupNodes, nestItem } = await import("../../openartifact/static/js/tasks/group-nodes.js");

const task = (id, number, extra = {}) => ({ id, number, title: `Card ${number}`, ...extra });

/** The view a board gives: the rows are labelled nodes, so a test can read the order; `kids` says who has children, `open` which nests are open. */
function view({ kids = {}, open = [], searching = false, rowsOf = null } = {}) {
  const calls = { isOpen: [] };
  const labelled = (label) => Object.assign(new FakeNode("li"), { label });
  return {
    calls,
    searching,
    kidsOf: (id) => kids[id] ?? [],
    rowsOf: rowsOf ?? ((id) => kids[id] ?? []),
    isOpen: (id, n) => {
      calls.isOpen.push([id, n]);
      return open.includes(id);
    },
    row: (t) => labelled(`row ${t.number}`),
    archivedRow: (parent, count) => labelled(`archived ${parent.number}: ${count}`),
  };
}

const labels = (nodes) => nodes.map((node) => node.label ?? `nest ${node.dataset.groupNest}`);
/** The first node below `node` that has the data attribute (`nestToggle` for data-nest-toggle): the nodes keep them in `dataset`. */
function find(node, key) {
  for (const child of node.children) {
    if (!(child instanceof FakeNode)) continue;
    if (child.dataset[key] !== undefined) return child;
    const deeper = find(child, key);
    if (deeper) return deeper;
  }
  return null;
}

test("a level is a row per child, in the order given, and a leaf has nothing under it", () => {
  const parent = task("p", 1);
  const nodes = groupNodes(parent, [task("a", 2), task("b", 3)], view());
  assert.deepEqual(labels(nodes), ["row 2", "row 3"]);
});

test("a child that is a parent itself is followed by its nested accordion", () => {
  const a = task("a", 2);
  const grandchild = task("g", 4);
  const nodes = groupNodes(task("p", 1), [a, task("b", 3)], view({ kids: { a: [grandchild] } }));
  assert.deepEqual(labels(nodes), ["row 2", "nest a", "row 3"]);
  assert.equal(nodes[1].tagName, "li");
  assert.equal(nodes[1].className, "group-nest");
});

test("the archive row comes last and not while a search is on", () => {
  const parent = task("p", 1, { archived_children: 3 });
  assert.deepEqual(labels(groupNodes(parent, [task("a", 2)], view())), ["row 2", "archived 1: 3"]);
  assert.deepEqual(labels(groupNodes(parent, [task("a", 2)], view({ searching: true }))), ["row 2"]);
});

test("a parent whose children are all archived has a nest that counts the archived ones", () => {
  const a = task("a", 2, { archived_children: 2 });
  const [row, nest] = groupNodes(task("p", 1), [a], view());
  assert.equal(row.label, "row 2");
  assert.equal(nest.dataset.groupNest, "a");
  assert.equal(find(nest, "nestCount").textContent, "2");
});

test("a nest has a toggle that says what it holds and whether it is open, the count, and the way to all its children", () => {
  const kids = [task("k1", 5), task("k2", 6), task("k3", 7)];
  const item = nestItem(task("a", 2), kids, view({ kids: { a: kids } }));
  const toggle = find(item, "nestToggle");
  assert.equal(toggle.tagName, "button");
  assert.equal(toggle.dataset.nestToggle, "a");
  assert.equal(toggle.attributes["aria-expanded"], "false");
  assert.equal(toggle.attributes["aria-label"], "#2 Linked artifacts (3): show or hide");
  assert.equal(toggle.title, toggle.attributes["aria-label"]);
  assert.equal(toggle.children[0].iconName, "chevron-down");
  assert.equal(find(toggle, "nestCount").textContent, "3");
  const expand = find(item, "nestExpand");
  assert.equal(expand.dataset.nestExpand, "a");
  assert.equal(expand.title, "Show all sub-artifacts");
  assert.equal(expand.attributes["aria-label"], "#2 Show all sub-artifacts");
  assert.equal(expand.children[0].iconName, "expand");
});

test("the progress is the card's own, in words, and is left out of a card without children counted", () => {
  const kids = [task("k1", 5)];
  const withProgress = nestItem(task("a", 2, { children_total: 4, children_done: 1 }), kids, view({ kids: { a: kids } }));
  const progress = withProgress.children[0].children.find((node) => node.className === "group-nest__progress");
  assert.equal(progress.textContent, "1 of 4");
  const without = nestItem(task("b", 3), kids, view({ kids: { b: kids } }));
  assert.equal(without.children[0].children.some((node) => node.className === "group-nest__progress"), false);
});

test("a search shows the rows that lead to a hit out of all the children", () => {
  const kids = [task("k1", 5), task("k2", 6), task("k3", 7)];
  const item = nestItem(task("a", 2), kids, view({ kids: { a: kids }, searching: true, rowsOf: () => [kids[1]] }));
  assert.equal(find(item, "nestCount").textContent, "1/3");
});

test("a closed nest has no list; the view is asked with the number of rows it would show", () => {
  const kids = [task("k1", 5), task("k2", 6)];
  const v = view({ kids: { a: kids } });
  const item = nestItem(task("a", 2), kids, v);
  assert.deepEqual(v.calls.isOpen, [["a", 2]]);
  assert.equal(item.children.length, 1); // the head only
});

test("an open nest holds a list with the same level again, nested accordions of its rows included", () => {
  const inner = task("k1", 5);
  const leaf = task("g", 8);
  const kids = [inner, task("k2", 6)];
  const v = view({ kids: { a: kids, k1: [leaf] }, open: ["a", "k1"] });
  const item = nestItem(task("a", 2), kids, v);
  const list = item.children[1];
  assert.equal(list.tagName, "ul");
  assert.equal(list.className, "group-nest__list");
  assert.deepEqual(labels(list.children), ["row 5", "nest k1", "row 6"]);
  const innerList = list.children[1].children[1];
  assert.deepEqual(labels(innerList.children), ["row 8"]);
});
