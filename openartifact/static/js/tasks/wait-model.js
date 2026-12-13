/* What a card says of its waiting for its children (ADR-182): the pure part of the chip on the board and of the line in the card window. No document
 * access: tests/js/wait-model.test.mjs. The server derives `waiting_for_children` and `wake_remembered` when it reads the card (from the row of the parked
 * card); `children_done` and `children_total` are the progress of ADR-109. */

/** The state of a card that waits for its children, or null when it does not: how far the children are, and whether a wake is kept for the card. */
export function childrenWaiting(task) {
  if (!task?.waiting_for_children) return null;
  return { done: Number(task.children_done ?? 0), total: Number(task.children_total ?? 0), remembered: Boolean(task.wake_remembered) };
}

/** The label of the card window for a card that waits for its children (the same chip as the labels of the card rules): `say(state)` is its text, the tone is calm.
 * An empty list for a card that does not wait. */
export function waitingLabels(task, say) {
  const state = childrenWaiting(task);
  return state ? [{ text: say(state), tone: "blue" }] : [];
}
