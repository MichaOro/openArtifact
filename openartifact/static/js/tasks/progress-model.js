/* The progress of a parent card and the check mark that closes it (ADR-109), without the page, so it is tested alone.
 *
 * The server says how far a parent is: `children_total` (its direct children, an archived one included), `children_done` (the ones that stand in a lane
 * that means done; an archived child is never done) and `all_children_done`. The lanes say what they mean (`meaning`: "backlog", "in_progress" or
 * "done"). Nothing here decides that a parent is done: the check mark only offers to move it into a done lane, and the user clicks it. */

/** The progress to draw on a parent, or null for a card without children: `{done, total, ratio}`. */
export function progressOf(task) {
  const total = Number(task?.children_total ?? 0);
  if (!(total > 0)) return null;
  const done = Math.min(Math.max(Number(task.children_done ?? 0), 0), total);
  return { done, total, ratio: done / total };
}

/** The lanes that mean done, in board order. */
export const doneLanes = (lanes) => lanes.filter((lane) => lane.meaning === "done");

/**
 * The check mark of a parent card: whether it is shown, the done lanes it moves the parent to and why it cannot be used right now.
 *
 * It is shown only when the parent has at least one child, ALL its children stand in a done lane now (none archived, none elsewhere: the server's
 * `all_children_done`), the parent itself is not finished (its own lane does not mean done) and the board has a done lane at all. It is disabled
 * (shown, with the reason) while a run is working on the parent, because a card that is being processed cannot be moved.
 * @param {{all_children_done?: boolean, archived_at?: string|null, phase?: string|null, status: string}} task
 * @param {{status: string, title: string, meaning?: string|null}[]} lanes
 * @param {{locked?: boolean}} [options]
 * @returns {{visible: boolean, targets: {status: string, title: string}[], blocked: "processing"|null}}
 */
export function closeCheck(task, lanes, { locked = false } = {}) {
  const own = lanes.find((lane) => lane.status === task?.status);
  const finished = task?.phase === "done" || own?.meaning === "done";
  const targets = doneLanes(lanes).filter((lane) => lane.status !== task?.status);
  const visible = Boolean(task?.all_children_done) && !task?.archived_at && !finished && targets.length > 0;
  return { visible, targets: visible ? targets : [], blocked: visible && locked ? "processing" : null };
}
