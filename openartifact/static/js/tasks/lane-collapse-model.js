/* The collapsed lanes of the board (card #213, ADR-115). The state belongs to the lane on the server (`collapsed` of the lanes API), so every
 * device shows the same; it is a view and changes no card. Pure, so the grid tracks are tested on their own. */

/** The lanes that are folded, by key, from the lanes the server sent. */
export function collapsedOf(lanes) {
  return new Set(lanes.filter((lane) => lane.collapsed).map((lane) => lane.status));
}

/**
 * The columns of the board's grid while a lane is collapsed: an expanded lane has the width the board gives its lanes (`--lane-track`, set by
 * the stylesheet for the three layouts of the board), a collapsed one is as wide as the collapsed main navigation (`--lane-collapsed-width`,
 * which is `--sidebar-width-collapsed`). `null` while no lane is collapsed: the board keeps its own columns then.
 * @param {string[]} statuses the lanes left to right @param {Set<string>} collapsed
 */
export function trackList(statuses, collapsed) {
  if (!statuses.some((status) => collapsed.has(status))) return null;
  return statuses.map((status) => (collapsed.has(status) ? "var(--lane-collapsed-width)" : "var(--lane-track)")).join(" ");
}
