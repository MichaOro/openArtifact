/* The nodes of an accordion level and of the nested accordion of a row that is a parent itself (ADR-095 add.6): drawn once, for the accordion of a card on
 * the board (board.js) and for the window with all the children of a card (children-overlay.js), so a child with children of its own looks and counts the same
 * in both. The nodes carry data attributes (`data-nest-toggle`, `data-nest-expand`, `data-nest-count`); what a click on them does is the caller's.
 *
 * The caller says what is around the nodes in `view`:
 *   searching     whether a board search is on (the count of a nest reads "rows/total")
 *   kidsOf(id)    the direct children of a card, in the order of the numbers (the nest of a row that has some)
 *   rowsOf(id)    the rows its accordion shows (all the children, or while a search is on those that lead to a hit)
 *   isOpen(id, n) whether the nest of a card is open, `n` being the rows it has
 *   row(task)     the long row of a card @ archivedRow(parent, count)  the quiet "+N archived" row */
import { icon } from "../components/icons.js";
import { t } from "../i18n.js";
import { accordionRows, childCount, hasAccordion } from "./grouping-model.js";
import { progressOf } from "./progress-model.js";

/** The nodes of one accordion level: a row per child (with the nested accordion of that child under it when it has children), the archive row last. */
export function groupNodes(parent, rows, view) {
  const nodes = [];
  for (const row of accordionRows(parent, rows, view.searching)) {
    if (row.kind === "archived") {
      nodes.push(view.archivedRow(parent, row.count));
      continue;
    }
    nodes.push(view.row(row.task));
    const kids = view.kidsOf(row.task.id);
    if (hasAccordion(row.task, kids)) nodes.push(nestItem(row.task, kids, view));
  }
  return nodes;
}

/** The accordion of a row that is a parent itself: its count and progress, the way to the window with all its children, and, open, its rows (the same level
 * again). The progress is the card's own (`children_total`, `children_done`: its direct children, ADR-095). */
export function nestItem(task, kids, view) {
  const rows = view.rowsOf(task.id);
  const open = view.isOpen(task.id, rows.length);
  const item = document.createElement("li");
  item.className = "group-nest";
  item.dataset.groupNest = task.id;
  const head = document.createElement("div");
  head.className = "group-nest__head";
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "task-card__group-toggle";
  toggle.dataset.nestToggle = task.id;
  toggle.setAttribute("aria-expanded", String(open));
  const total = childCount(task, kids);
  const label = `#${task.number} ${t("tasks.board.group_toggle", { count: total })}`;
  toggle.setAttribute("aria-label", label);
  toggle.title = label;
  const count = document.createElement("span");
  count.dataset.nestCount = "";
  count.textContent = view.searching ? `${rows.length}/${total}` : String(total);
  toggle.append(icon("chevron-down"), count);
  head.append(toggle);
  const progress = progressOf(task); // the bar of a card in a lane is the card's own; a row says the same in words
  if (progress) {
    const done = document.createElement("span");
    done.className = "group-nest__progress";
    done.textContent = t("tasks.board.progress", { done: progress.done, total: progress.total });
    head.append(done);
  }
  const expand = document.createElement("button");
  expand.type = "button";
  expand.className = "icon-button icon-button--quiet icon-button--xs group-nest__expand";
  expand.dataset.nestExpand = task.id;
  expand.title = t("tasks.board.group_expand");
  expand.setAttribute("aria-label", `#${task.number} ${t("tasks.board.group_expand")}`);
  expand.append(icon("expand"));
  head.append(expand);
  item.append(head);
  if (open) {
    const list = document.createElement("ul");
    list.className = "group-nest__list";
    list.append(...groupNodes(task, rows, view));
    item.append(list);
  }
  return item;
}
