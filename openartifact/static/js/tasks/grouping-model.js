/* The pure part of the Grouped board view (ADR-095): which cards leave their lane column and which rows an accordion holds.
 *
 * Nothing here changes a card. The view only decides where a card is drawn: a card with a parent that is on the board and without
 * children of its own is not drawn in its lane but as a row in the accordion of its parent. A card that is a child AND has children
 * (a work package between an epic and its tasks) is a row too, and its row holds a nested accordion of its own children (ADR-095 add.6):
 * one card, one place, on every level up to `MAX_DEPTH`. Each accordion holds the direct children only.
 *
 * A task here is `{id, number, title, lane_id, parent_id, archived_children}`; `tasks` is what is on the board (archived cards are not).
 * `archived_children` is how many archived cards have the task as parent (the server counts them, the board does not load them): they
 * make the last row of the accordion, "+N archived", which opens the list of them (ADR-095 add.1). */

/** How many archived cards have this card as their parent (0 when the server did not say). */
export function archivedCount(task) {
  const n = Number(task?.archived_children);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}

/** The direct children of every card that has some on the board: `Map<parentId, task[]>`, each list in the order of the numbers. */
export function childrenByParent(tasks) {
  const ids = new Set(tasks.map((task) => task.id));
  const found = new Map();
  for (const task of tasks) {
    if (!task.parent_id || !ids.has(task.parent_id)) continue; // no parent, or one that is archived or deleted: the card is nobody's child here
    if (!found.has(task.parent_id)) found.set(task.parent_id, []);
    found.get(task.parent_id).push(task);
  }
  for (const list of found.values()) list.sort((a, b) => a.number - b.number);
  return found;
}

/** How many accordions can stand in one another below a card drawn in a lane: its children are level 1, theirs level 2 … up to this one. A card
 * below it is not a row but a card of its lane again, so a very deep or a broken tree never makes a card vanish (ADR-095 add.6). */
export const MAX_DEPTH = 5;

/**
 * The tree the Grouped view draws: the roots (cards with no parent on the board) are drawn in their lanes, every other card is a row under its parent,
 * on every level. A parent link that would close a cycle, or that lies deeper than `maxDepth`, is not followed: the card at its end becomes a root of
 * its own (cycles: the lowest number of the cycle is the root), so each card is drawn exactly once.
 * @returns {{children: Map<string, object[]>, depth: Map<string, number>, root: Map<string, string>}}
 *   `children`: the rows of every card that has some, by number. `depth`: 0 for a root. `root`: the root every card hangs under (its own id for a root).
 */
export function buildTree(tasks, maxDepth = MAX_DEPTH) {
  const direct = childrenByParent(tasks);
  const ids = new Set(tasks.map((task) => task.id));
  const children = new Map();
  const depth = new Map();
  const root = new Map();
  const grow = (start) => {
    depth.set(start.id, 0);
    root.set(start.id, start.id);
    const queue = [start];
    for (let at = 0; at < queue.length; at += 1) {
      const parent = queue[at];
      const level = depth.get(parent.id);
      if (level >= maxDepth) continue;
      for (const child of direct.get(parent.id) ?? []) {
        if (depth.has(child.id)) continue; // already placed: a cycle, or the card of another tree
        depth.set(child.id, level + 1);
        root.set(child.id, root.get(parent.id));
        if (!children.has(parent.id)) children.set(parent.id, []);
        children.get(parent.id).push(child);
        queue.push(child);
      }
    }
  };
  const byNumber = [...tasks].sort((a, b) => a.number - b.number);
  for (const task of byNumber) if (!task.parent_id || !ids.has(task.parent_id)) grow(task);
  for (const task of byNumber) if (!depth.has(task.id)) grow(task); // what no root reaches: a cycle, or a card below the depth limit
  return { children, depth, root };
}

/** The ids of the cards the Grouped view does not draw in their lane: every card that is a row under a parent on the board, on any level
 * (a card with children of its own too: its accordion is nested in its row, ADR-095 add.6). */
export function hiddenIds(tasks) {
  const { depth } = buildTree(tasks);
  const hidden = new Set();
  for (const [id, level] of depth) if (level > 0) hidden.add(id);
  return hidden;
}

/**
 * The number the header of an accordion shows: the children on the board (the rows that are cards, ADR-095 add.1), and the archived ones only when there
 * are none on the board: a parent whose children are all archived has no such rows, and "0" would say it has no children.
 */
export function childCount(task, children) {
  const live = children?.length ?? 0;
  return live > 0 ? live : archivedCount(task);
}

/** Whether a card has an accordion in the Grouped view: it has children on the board or archived ones. */
export function hasAccordion(task, children) {
  return (children?.length ?? 0) > 0 || archivedCount(task) > 0;
}

/**
 * The rows of the accordion of a card, in order: its children (the ones that match while a search is on), then, last, the row of the
 * archived ones when there are some. A search looks at the cards on the board only, so while one is on that row is not drawn.
 * @returns {({kind: "child", task: object}|{kind: "archived", count: number})[]}
 */
export function accordionRows(task, rows, searching) {
  const list = rows.map((child) => ({ kind: "child", task: child }));
  const archived = archivedCount(task);
  if (archived > 0 && !searching) list.push({ kind: "archived", count: archived });
  return list;
}

/**
 * What the Grouped view shows for the cards on the board.
 * @param {object[]} tasks the cards on the board
 * @param {(task: object) => boolean} [keeps] the board search: whether a card matches (omitted: no search is on)
 * @returns {{hidden: Set<string>, children: Map<string, object[]>, rows: Map<string, object[]>, shown: Set<string>, hits: Set<string>, root: Map<string, string>}}
 *   `hidden`: cards not drawn in their lane. `children`: the direct children of every parent. `rows`: the rows its accordion shows (all children, or while
 *   a search is on those that match or have a descendant that matches: the way to the hit). `shown`: the cards that stay drawn in a lane while a search is
 *   on: a root that matches itself or has a row, never a hidden card. `hits`: the cards that match themselves (empty without a search). `root`: the root of every card.
 */
export function plan(tasks, keeps = null) {
  const { children, depth, root } = buildTree(tasks);
  const hidden = new Set();
  for (const [id, level] of depth) if (level > 0) hidden.add(id);
  const byId = new Map(tasks.map((task) => [task.id, task]));
  const hits = new Set();
  const live = new Set(); // the cards that match or have a descendant that does
  if (keeps) {
    for (const id of [...depth.keys()].reverse()) { // placed parents first, so backwards reaches a child before its parent
      const self = keeps(byId.get(id));
      if (self) hits.add(id);
      if (self || (children.get(id) ?? []).some((child) => live.has(child.id))) live.add(id);
    }
  }
  const rows = new Map();
  for (const [parentId, list] of children) rows.set(parentId, keeps ? list.filter((child) => live.has(child.id)) : list);
  const shown = new Set();
  for (const task of tasks) {
    if (hidden.has(task.id)) continue;
    if (!keeps || live.has(task.id)) shown.add(task.id);
  }
  return { hidden, children, rows, shown, hits, root };
}

/** How many cards a lane draws in the Grouped view: the cards of the lane that are not hidden. */
export function laneTotal(tasks, hidden, status) {
  let n = 0;
  for (const task of tasks) if (task.lane_id === status && !hidden.has(task.id)) n += 1;
  return n;
}

/** How many cards of a lane are in the accordions of other cards (not counted in the lane's badge in the Grouped view). */
export function laneGrouped(tasks, hidden, status) {
  let n = 0;
  for (const task of tasks) if (task.lane_id === status && hidden.has(task.id)) n += 1;
  return n;
}

/** Whether the accordion of a card is open: the user's choice for this card (kept in the browser) when there is one, else the setting
 * *Accordions* (`defaultOpen`); while a search has rows for it, it is open. */
export function isOpen(choices, id, searching, rowCount, defaultOpen = false) {
  if (searching && rowCount > 0) return true;
  return choices.has(id) ? choices.get(id) : defaultOpen;
}

/** The choices of the user as stored: `Map<id, open>`. An earlier version stored the ids of the open ones as a list (each reads as open);
 * a damaged value is no choice at all. */
export function readOpen(raw) {
  try {
    const value = JSON.parse(raw ?? "{}");
    if (Array.isArray(value)) return new Map(value.filter((id) => typeof id === "string").map((id) => [id, true]));
    if (value && typeof value === "object") {
      return new Map(Object.entries(value).filter(([, open]) => typeof open === "boolean"));
    }
  } catch {
    // no choice
  }
  return new Map();
}

/** The choices as they are stored. */
export function writeOpen(choices) {
  return JSON.stringify(Object.fromEntries(choices));
}

/** The text a row shows for a card: its number and title (the row cuts it to one line). */
export function rowLabel(task) {
  return `#${task.number} ${task.title}`;
}

/**
 * The two blocks of the window with all the children of a card (ADR-095 add.4): the children on the board in the order of the numbers, and the
 * archived ones, the newest archived first. A block that is empty is left out (`null`), so the window shows what there is.
 * @param {object[]} active the children on the board @param {object[]} archived the archived children (`archived_at` as an ISO string)
 * @returns {{active: object[]|null, archived: object[]|null}}
 */
export function overlayBlocks(active, archived) {
  const live = [...(active ?? [])].sort((a, b) => a.number - b.number);
  const old = [...(archived ?? [])].sort((a, b) => String(b.archived_at ?? "").localeCompare(String(a.archived_at ?? "")) || b.number - a.number);
  return { active: live.length ? live : null, archived: old.length ? old : null };
}

/**
 * The children of a card and of every child below it, as far as accordions stand in one another (`maxDepth` levels): `Map<id, task[]>`, each list in the
 * order of the numbers, a card listed once (a link back to a card above it is not followed). The window with all the children of a card draws its nested
 * accordions from it; the cards it gets its children from are the ones on the board.
 * @param {object} parent @param {(task: object) => object[]} childrenOf the children on the board of a card
 */
export function childTree(parent, childrenOf, maxDepth = MAX_DEPTH) {
  const tree = new Map();
  const seen = new Set([parent.id]);
  const walk = (task, depth) => {
    const kids = depth < maxDepth ? [...childrenOf(task)].filter((kid) => !seen.has(kid.id)).sort((a, b) => a.number - b.number) : [];
    for (const kid of kids) seen.add(kid.id);
    tree.set(task.id, kids);
    for (const kid of kids) walk(kid, depth + 1);
  };
  walk(parent, 0);
  return tree;
}

/** The expand control of an accordion is shown while the accordion is open and its list scrolls (the same rule as the text expand, ADR-096). */
export function showGroupExpand({ open, scrolls }) {
  return Boolean(open && scrolls);
}

/** The height of an accordion's list: `rows` rows and the gaps between them, from what one row measures (so "scrolls from the 4th row on" holds at any font size). */
export function listHeight(rowHeight, gap, rows = 3) {
  return rowHeight * rows + gap * (rows - 1);
}
