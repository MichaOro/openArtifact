/* The pure part of the Grouped board view (static/js/tasks/grouping-model.js, ADR-095): which cards leave their lane, which rows an
 * accordion holds, what a search keeps, and what is stored about the open accordions. */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  accordionRows,
  archivedCount,
  childCount,
  childTree,
  childrenByParent,
  MAX_DEPTH,
  buildTree,
  hasAccordion,
  hiddenIds,
  isOpen,
  laneGrouped,
  laneTotal,
  listHeight,
  overlayBlocks,
  plan,
  readOpen,
  rowLabel,
  showGroupExpand,
  writeOpen,
} from "../../openartifact/static/js/tasks/grouping-model.js";
import { matches, parseQuery } from "../../openartifact/static/js/tasks/board-search-model.js";

const card = (number, title, status, parent = null) => ({ id: `id${number}`, number, title, lane_id: status, parent_id: parent ? `id${parent}` : null });
/** An epic (#1) with a work package (#6) that has three tasks, one more task directly under the epic, and a card of nobody. */
const TREE = [
  card(1, "Epic", "next"),
  card(6, "Work package", "progress", 1),
  card(100, "Task a", "backlog", 6),
  card(200, "Task b", "progress", 6),
  card(300, "Task c", "done", 6),
  card(7, "Loose task under the epic", "backlog", 1),
  card(9, "Nobody's card", "backlog"),
];
const numbers = (ids) => [...ids].map((id) => Number(id.slice(2))).sort((a, b) => a - b);

// ADR-095 add.6 (card #291): a card with a parent on the board is a row under that parent on every level, in one place only; the first
// version let a child with children of its own stand in its lane as well ("depth without nesting"), which hid the grandchildren.
test("every card with a parent on the board is hidden from its lane, whether it has children of its own or not", () => {
  assert.deepEqual(numbers(hiddenIds(TREE)), [6, 7, 100, 200, 300]);
});

test("a card that is a child and a parent (#6 under #1) is a row of #1 only, and its own children are the rows of its nested accordion", () => {
  const { hidden, children, rows } = plan(TREE);
  assert.equal(hidden.has("id6"), true); // one place: it is not drawn in its lane any more
  assert.deepEqual(children.get("id1").map((c) => c.number), [6, 7]); // it is a row of #1
  assert.deepEqual(children.get("id6").map((c) => c.number), [100, 200, 300]); // and #6 has the rows of its own children
  assert.deepEqual(rows.get("id1").map((c) => c.number), [6, 7]);
  assert.equal(children.has("id100"), false); // a task without children has no accordion
});

test("the rows are the direct children only, in the order of their numbers, whatever order the cards come in", () => {
  const shuffled = [TREE[5], TREE[3], TREE[0], TREE[4], TREE[1], TREE[2], TREE[6]];
  assert.deepEqual(childrenByParent(shuffled).get("id6").map((c) => c.number), [100, 200, 300]);
  assert.deepEqual(childrenByParent(shuffled).get("id1").map((c) => c.number), [6, 7]); // not the grandchildren
});

test("a parent that is not on the board (archived, deleted) makes its children cards of their own again", () => {
  const withoutParent = TREE.filter((task) => task.number !== 6); // #6 was archived: the board has no card of it
  const { hidden, children } = plan(withoutParent);
  assert.deepEqual(numbers(hidden), [7]); // #100, #200, #300 stand in their lanes: nobody would show them otherwise
  assert.equal(children.has("id6"), false);
  assert.deepEqual(children.get("id1").map((c) => c.number), [7]);
});

test("a card whose parent is unknown to the board is not hidden", () => {
  assert.deepEqual([...hiddenIds([card(5, "Orphan", "next", 99)])], []);
});

test("the lane counts the cards it draws; the cards in accordions are counted apart", () => {
  const { hidden } = plan(TREE);
  assert.equal(laneTotal(TREE, hidden, "backlog"), 1); // #9 only: #100 and #7 are rows
  assert.equal(laneGrouped(TREE, hidden, "backlog"), 2);
  assert.equal(laneTotal(TREE, hidden, "progress"), 0); // #6 and #200 are rows
  assert.equal(laneGrouped(TREE, hidden, "progress"), 2);
  assert.equal(laneTotal(TREE, hidden, "next"), 1);
  assert.equal(laneGrouped(TREE, hidden, "next"), 0);
});

test("a search keeps the parent of a row that matches and shows only the rows that match; a hidden card is never shown by itself", () => {
  const keeps = (query) => (task) => matches(task, parseQuery(query));
  const found = plan(TREE, keeps("task b"));
  assert.deepEqual(found.rows.get("id6").map((c) => c.number), [200]);
  assert.deepEqual(found.rows.get("id1").map((c) => c.number), [6]); // #6 is kept as the way to the match, though it does not match itself
  assert.deepEqual(numbers(found.shown), [1]); // the root of the match is the only card drawn in a lane
  assert.equal(found.shown.has("id200"), false); // a row is drawn by its parent, not in the lane
  const word = plan(TREE, keeps("work"));
  assert.deepEqual(numbers(word.shown), [1]); // #6 matches itself, so #1 has a matching row
  assert.deepEqual(word.rows.get("id1").map((c) => c.number), [6]); // the row of #7 does not match and is not drawn
  const none = plan(TREE, keeps("nothing like it"));
  assert.deepEqual([...none.shown], []);
  assert.deepEqual(none.rows.get("id6"), []);
});

test("a number in the search finds a card that is a row, through its parent", () => {
  const found = plan(TREE, (task) => matches(task, parseQuery("#300")));
  assert.deepEqual(numbers(found.shown), [1]);
  assert.deepEqual(found.rows.get("id6").map((c) => c.number), [300]);
});

test("an accordion follows the user's choice for the card, else the setting, and is open while a search has rows in it", () => {
  const stored = new Map([["id1", true], ["id7", false]]);
  assert.equal(isOpen(stored, "id1", false, 3), true);
  assert.equal(isOpen(stored, "id6", false, 3), false); // closed by default
  assert.equal(isOpen(stored, "id6", false, 3, true), true); // the setting "open" is the default of a card without a choice
  assert.equal(isOpen(stored, "id7", false, 3, true), false); // a card closed by hand stays closed under that setting
  assert.equal(isOpen(stored, "id6", true, 2), true); // a search opens it
  assert.equal(isOpen(stored, "id6", true, 0), false); // a search without a row in it does not
  assert.equal(isOpen(stored, "id1", true, 0), true); // the user's choice stays
});

test("what is kept about the accordions is read back, an earlier list reads as open, and a damaged value is no choice", () => {
  assert.deepEqual([...readOpen('{"a":true,"b":false}')], [["a", true], ["b", false]]);
  assert.deepEqual([...readOpen('["a","b"]')], [["a", true], ["b", true]]); // the format of the first version of the view
  assert.deepEqual([...readOpen(null)], []);
  assert.deepEqual([...readOpen("not json")], []);
  assert.deepEqual([...readOpen('{"a":1}')], []);
  assert.deepEqual([...readOpen('["a",1,null]')], [["a", true]]);
  assert.equal(writeOpen(new Map([["a", true], ["b", false]])), '{"a":true,"b":false}');
});

test("a row names its card by number and title", () => {
  assert.equal(rowLabel({ number: 21, title: "Run history" }), "#21 Run history");
});

const withArchived = (task, n) => ({ ...task, archived_children: n });

test("the number of archived children is what the server says, and nothing else counts", () => {
  assert.equal(archivedCount(withArchived(card(1, "E", "next"), 4)), 4);
  assert.equal(archivedCount(card(1, "E", "next")), 0); // the server did not say
  assert.equal(archivedCount({ archived_children: -2 }), 0);
  assert.equal(archivedCount({ archived_children: "x" }), 0);
});

test("the archive row is the last row of an accordion, and only there when a child is archived", () => {
  const epic = withArchived(card(1, "Epic", "next"), 3);
  const rows = accordionRows(epic, [card(6, "WP", "progress", 1), card(7, "Task", "backlog", 1)], false);
  assert.deepEqual(rows.map((r) => r.kind), ["child", "child", "archived"]);
  assert.equal(rows.at(-1).count, 3);
  assert.deepEqual(accordionRows(card(1, "Epic", "next"), [card(6, "WP", "progress", 1)], false).map((r) => r.kind), ["child"]); // none archived: no row
  assert.deepEqual(accordionRows(epic, [card(6, "WP", "progress", 1)], true).map((r) => r.kind), ["child"]); // a search looks at the board only
});

test("a parent whose children are all archived still has an accordion, with the archive row only", () => {
  const parent = withArchived(card(1, "Epic", "next"), 2);
  const tasks = [parent];
  assert.equal(hasAccordion(parent, childrenByParent(tasks).get("id1")), true);
  assert.deepEqual(accordionRows(parent, [], false), [{ kind: "archived", count: 2 }]);
  assert.equal(hasAccordion(card(9, "Alone", "next"), undefined), false);
});

test("a child with archived children of its own is a row too: its nested accordion is where they are reached", () => {
  const tasks = [card(1, "Epic", "next"), withArchived(card(6, "WP", "progress", 1), 1), card(7, "Task", "backlog", 1)];
  assert.deepEqual(numbers(hiddenIds(tasks)), [6, 7]); // ADR-095 add.6: one place, the row under #1
  assert.deepEqual(numbers(plan(tasks).shown), [1]);
  assert.equal(hasAccordion(tasks[1], plan(tasks).children.get("id6")), true); // the archive row lives in the nested accordion of #6
});

test("the window with all children: active ones by number, archived ones newest first, an empty block is left out", () => {
  const live = [card(300, "c", "x", 1), card(100, "a", "x", 1), card(200, "b", "x", 1)];
  const old = [
    { ...card(40, "old", "x", 1), archived_at: "2026-11-20T10:00:00Z" },
    { ...card(41, "newer", "x", 1), archived_at: "2026-11-26T10:00:00Z" },
  ];
  const blocks = overlayBlocks(live, old);
  assert.deepEqual(blocks.active.map((t) => t.number), [100, 200, 300]);
  assert.deepEqual(blocks.archived.map((t) => t.number), [41, 40]);
  assert.equal(overlayBlocks([], old).active, null, "a parent with archived children only has no active block");
  assert.equal(overlayBlocks(live, []).archived, null, "a parent without archived children has no archived block");
  assert.deepEqual(overlayBlocks(undefined, undefined), { active: null, archived: null });
});

test("the expand control of an accordion needs an open accordion whose list scrolls", () => {
  assert.equal(showGroupExpand({ open: true, scrolls: true }), true);
  assert.equal(showGroupExpand({ open: true, scrolls: false }), false, "three rows fit: nothing to expand");
  assert.equal(showGroupExpand({ open: false, scrolls: true }), false, "closed: the accordion would be pointless otherwise");
});

test("the list is as high as three rows and the two gaps between them", () => {
  assert.equal(listHeight(60, 4), 188);
  assert.equal(listHeight(60, 4, 4), 252);
});

test("the number of children of an accordion counts the archived ones: a parent whose children are all archived does not say 0", () => {
  const onBoard = [card(1, "Epic", "next"), card(2, "A", "next", 1), card(3, "B", "next", 1)];
  const plain = plan(onBoard).children;
  assert.equal(childCount(onBoard[0], plain.get("id1")), 2, "no archived child: the number of rows, as before");
  const allArchived = withArchived(card(4, "Parent", "next"), 18);
  assert.equal(childCount(allArchived, undefined), 18, "all children archived: the real number, not 0");
  const mixed = withArchived(card(1, "Epic", "next"), 3);
  assert.equal(childCount(mixed, plain.get("id1")), 2, "children on the board and archived ones: the header counts the cards on the board, as before");
});

// ADR-095 add.6 (card #291): several levels in one place.
/** The example of the card: #252 (epic) -> #281 -> #288, #289, #290, #292, and #281 stands in another lane than its parent. */
const DEEP = [
  card(252, "Epic", "mvp"),
  card(281, "Package", "optional", 252),
  card(288, "A", "mvp", 281),
  card(289, "B", "optional", 281),
  card(290, "C", "done", 281),
  card(292, "D", "done", 281),
];

test("a grandchild is a row of its parent's nested accordion, and only the root is drawn in a lane", () => {
  const { hidden, children, shown } = plan(DEEP);
  assert.deepEqual(numbers(hidden), [281, 288, 289, 290, 292]);
  assert.deepEqual(children.get("id252").map((c) => c.number), [281]);
  assert.deepEqual(children.get("id281").map((c) => c.number), [288, 289, 290, 292]);
  assert.deepEqual(numbers(shown), [252]);
  assert.equal(laneTotal(DEEP, hidden, "optional"), 0, "the lane of the package draws nothing: it is in the accordion of the epic");
  assert.equal(laneGrouped(DEEP, hidden, "optional"), 2, "and says so in its count note, so no card vanishes");
});

test("the tree knows the depth and the root of every card", () => {
  const tree = buildTree(DEEP);
  assert.equal(tree.depth.get("id252"), 0);
  assert.equal(tree.depth.get("id281"), 1);
  assert.equal(tree.depth.get("id290"), 2);
  assert.equal(tree.root.get("id290"), "id252");
  assert.equal(tree.root.get("id252"), "id252");
});

test("a search for a number deep in the tree keeps the way to it, marks the hit, and shows only the root in a lane", () => {
  const found = plan(DEEP, (task) => matches(task, parseQuery("#290")));
  assert.deepEqual(found.rows.get("id252").map((c) => c.number), [281]); // the ancestor is the path, opened by the search
  assert.deepEqual(found.rows.get("id281").map((c) => c.number), [290]); // the card itself is a row
  assert.deepEqual([...found.hits], ["id290"]); // only the card itself is the hit, not its ancestors
  assert.deepEqual(numbers(found.shown), [252]);
  assert.equal(isOpen(new Map(), "id281", true, found.rows.get("id281").length), true); // every ancestor opens by itself
  const title = plan(DEEP, (task) => matches(task, parseQuery("package")));
  assert.deepEqual([...title.hits], ["id281"]);
  assert.deepEqual(title.rows.get("id281"), [], "a match without matching children shows no rows below it");
  assert.deepEqual(title.rows.get("id252").map((c) => c.number), [281]);
});

test("the cards that match are the same whether the tree is nested or not: a count of the hits is a count of cards", () => {
  const keeps = (task) => matches(task, parseQuery("a"));
  const { hits } = plan(DEEP, keeps);
  assert.equal(hits.size, DEEP.filter(keeps).length);
});

test("a cycle of parent links cannot loop: its cards are shown once, the lowest number is the root", () => {
  const loop = [card(10, "X", "next", 12), card(11, "Y", "next", 10), card(12, "Z", "next", 11)];
  const { hidden, children, shown } = plan(loop);
  assert.deepEqual(numbers(shown), [10]);
  assert.deepEqual(numbers(hidden), [11, 12]);
  assert.deepEqual(children.get("id10").map((c) => c.number), [11]);
  assert.deepEqual(children.get("id11").map((c) => c.number), [12]);
  assert.equal(children.has("id12"), false, "the link that closes the cycle is not followed");
  const self = plan([card(5, "Self", "next", 5)]);
  assert.deepEqual(numbers(self.shown), [5]);
  assert.equal(self.hidden.size, 0);
});

test("nesting stops at the depth limit and the cards below it are drawn in their lanes, so no card vanishes", () => {
  assert.equal(MAX_DEPTH, 5);
  const chain = [card(1, "L0", "a")];
  for (let n = 2; n <= 8; n += 1) chain.push(card(n, `L${n - 1}`, "a", n - 1));
  const tree = buildTree(chain);
  assert.equal(tree.depth.get("id6"), 5, "the sixth card is on the last level");
  assert.deepEqual(numbers(plan(chain).shown), [1, 7], "#7 is below the limit: a root again, with #8 as its row");
  assert.equal(plan(chain).children.has("id6"), false, "the last level has no accordion of children below it");
  assert.deepEqual(numbers(plan(chain).hidden), [2, 3, 4, 5, 6, 8]);
  const short = buildTree(chain, 2); // the limit is a parameter
  assert.equal(short.depth.get("id3"), 2);
  assert.equal(short.depth.get("id4"), 0, "#4 is below a limit of 2: a root");
});

test("the header number of an accordion counts the direct children only, on every level", () => {
  const { children } = plan(DEEP);
  assert.equal(childCount(DEEP[0], children.get("id252")), 1, "the epic has one child; its grandchildren are counted by their parent");
  assert.equal(childCount(DEEP[1], children.get("id281")), 4);
});

// The window with all the children of a card draws the nested accordion of a child that has children of its own, from what is on the board.
test("the tree of the window holds the children of the card and of each child below it, by number, and nothing below the limit", () => {
  const on = (task) => TREE.filter((other) => other.parent_id === task.id);
  const tree = childTree(TREE[0], (task) => on(task).reverse()); // whatever order the board hands them over in
  assert.deepEqual(tree.get("id1").map((c) => c.number), [6, 7]);
  assert.deepEqual(tree.get("id6").map((c) => c.number), [100, 200, 300], "the grandchildren, by their parent");
  assert.deepEqual(tree.get("id7"), [], "a child without children has an empty list");
  assert.equal(childCount(TREE[1], tree.get("id6")), 3, "the counter of the child is its direct children");
  assert.deepEqual([...childTree(TREE[0], on, 1).get("id6")], [], "below the limit the children are not listed");
});

test("a card that links back to one above it is listed once in the tree of the window", () => {
  const loop = [card(1, "A", "a", 2), card(2, "B", "a", 1)];
  const tree = childTree(loop[0], (task) => loop.filter((other) => other.parent_id === task.id));
  assert.deepEqual(tree.get("id1").map((c) => c.number), [2]);
  assert.deepEqual(tree.get("id2"), [], "#1 is the card of the window: it is not listed again below #2");
});
