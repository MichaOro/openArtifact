/* The collapsed lanes of the board (card #213, ADR-115). The state belongs to the lane on the server (`collapsed` of the lanes API), so every
 * device shows the same; it is a view and changes no card. The widths are the stylesheet's (components.css `.board`), from the class the server renders. */

/** The lanes that are folded, by key, from the lanes the server sent. */
export function collapsedOf(lanes) {
  return new Set(lanes.filter((lane) => lane.collapsed).map((lane) => lane.id));
}
