/* The progress of a parent card and the check mark that closes it (ADR-109), without the page, so it is tested alone.
 *
 * The server says how far a parent is: `children_total` (its direct children, an archived one included), `children_done` (the ones that stand in a lane
 * that means done; an archived child counts as it did when it was archived: done when its lane meant done) and `all_children_done`. The lanes say what they mean (`meaning`: "backlog", "in_progress" or
 * "done"). Nothing here decides that a parent is done: the check mark only offers to move it into a done lane, and the user clicks it. */

/** The progress to draw on a parent, or null for a card without children: `{done, total, ratio}`. */
export function progressOf(task) {
  const total = Number(task?.children_total ?? 0);
  if (!(total > 0)) return null;
  const done = Math.min(Math.max(Number(task.children_done ?? 0), 0), total);
  return { done, total, ratio: done / total };
}

/**
 * The parents to read again after a card changed (ADR-109): the one it has now and the one it had before. A card that left a parent, or came to
 * another, changes the progress of both; a card that only moved between lanes changes the one it stays with. Nothing for a card without a parent.
 * @param {string|null|undefined} before the parent the card had until now
 * @param {string|null|undefined} now the parent it has now
 * @returns {string[]} each id once
 */
export const parentsToRefresh = (before, now) => [...new Set([before, now].filter(Boolean))];

/** The ways the progress of a parent can be shown (the setting *Parent progress*): the bar and the number, only the bar, only the number. */
export const PROGRESS_MODES = ["both", "bar", "number"];

/** The mode a stored value stands for (an unknown or missing one: the default, bar and number). */
export const progressMode = (value) => (PROGRESS_MODES.includes(value) ? value : "both");

/** What the row shows in a mode: the bar, the number (the check mark is not part of it: it stays in every mode). */
export const shownIn = (mode) => ({ bar: progressMode(mode) !== "number", number: progressMode(mode) !== "bar" });

/** Where the children stand, in words ("1 in Backlog, 2 in Done, 1 archived"): one entry per lane that holds children, as the server lists them. */
export function placesText(task, { inLane, archived }) {
  return (task?.children_by_lane ?? []).map((entry) => (entry.archived ? archived(entry.count) : inLane(entry.count, entry.lane))).join(", ");
}

/** The lanes that mean done, in board order. */
export const doneLanes = (lanes) => lanes.filter((lane) => lane.meaning === "done");

/**
 * The check mark of a parent card: whether it is shown, the done lanes it moves the parent to and why it cannot be used right now.
 *
 * It is shown only when the parent has at least one child, ALL its children are done (in a done lane, or archived from one; none elsewhere: the server's
 * `all_children_done`), the parent itself is not finished (its own lane does not mean done) and the board has a done lane at all. It is disabled
 * (shown, with the reason) while a run is working on the parent, because a card that is being processed cannot be moved.
 * @param {{all_children_done?: boolean, archived_at?: string|null, phase?: string|null, lane_id: string}} task
 * @param {{id: string, title: string, meaning?: string|null}[]} lanes
 * @param {{locked?: boolean}} [options]
 * @returns {{visible: boolean, targets: {id: string, title: string}[], blocked: "processing"|null}}
 */
export function closeCheck(task, lanes, { locked = false } = {}) {
  const own = lanes.find((lane) => lane.id === task?.lane_id);
  const finished = task?.phase === "done" || own?.meaning === "done";
  const targets = doneLanes(lanes).filter((lane) => lane.id !== task?.lane_id);
  const visible = Boolean(task?.all_children_done) && !task?.archived_at && !finished && targets.length > 0;
  return { visible, targets: visible ? targets : [], blocked: visible && locked ? "processing" : null };
}
