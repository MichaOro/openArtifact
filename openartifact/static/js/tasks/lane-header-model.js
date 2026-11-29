/* What the header of a lane shows (card #213, ADR-115). Pure.
 *
 * The elements the owner can configure are the card count, the mark of a sorted lane, Add and the collapse arrow. The lane's context menu is
 * always there. A lane's own choice wins over the board's default; an element nobody turned off is shown. */

/** The configurable elements, in the order they are drawn (left to right). */
export const ELEMENTS = ["count", "sort", "add", "collapse"];

/**
 * What a lane shows of the configurable elements: the lane's own choice wins over the board's default.
 * @param {Partial<Record<string, boolean|null>>} [own] @param {Partial<Record<string, boolean>>} [fallback]
 */
export function resolve(own = {}, fallback = {}) {
  return Object.fromEntries(ELEMENTS.map((key) => [key, typeof own?.[key] === "boolean" ? own[key] : fallback?.[key] !== false]));
}

/**
 * The elements that exist in the header at all: the ones that are configured (the sort mark also needs a sorted lane). A collapsed lane has
 * only its expand arrow, whatever is configured: it can never get stuck.
 * @param {{shown: Record<string, boolean>, sorted: boolean, collapsed: boolean}} state
 * @returns {string[]} keys in the order they are drawn
 */
export function configured({ shown, sorted, collapsed }) {
  if (collapsed) return ["collapse"];
  return ELEMENTS.filter((key) => shown[key] && (key !== "sort" || sorted));
}

/**
 * The body that saves the whole set: the default, and every lane that decides something itself (a lane with no choice is left out, so it follows the
 * default). `changes` is applied to the board's default (`id` is `null`) or to the lane with this id (`null` in `changes` takes a lane's own choice back).
 * @param {{default: Record<string, boolean>, lanes: {id: string, name: string}[]}} config as the server answers
 * @param {string|null} id @param {Partial<Record<string, boolean|null>>} changes
 */
export function saveBody(config, id, changes) {
  const lanes = config.lanes
    .map((lane) => ({ lane: lane.id, ...Object.fromEntries(ELEMENTS.map((key) => [key, lane[key] ?? null])), ...(lane.id === id ? changes : {}) }))
    .filter((lane) => ELEMENTS.some((key) => typeof lane[key] === "boolean"))
    .map((lane) => Object.fromEntries(Object.entries(lane).filter(([key, value]) => key === "lane" || typeof value === "boolean")));
  return { default: Object.fromEntries(ELEMENTS.map((key) => [key, id === null && key in changes ? changes[key] : config.default[key]])), lanes };
}
