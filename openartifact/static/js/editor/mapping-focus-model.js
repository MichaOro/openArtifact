/* What selecting a card does in the Mapping tab (ADR-181 addendum 1), without a DOM: how many lines come to a card and leave it (the counters on the cards), which lines are its own (what stays full
 * while the others step back), the two lists of its details window ("gets from", "gives to"), the order the lines are reached with the keyboard, and the stubs the other lines are reduced to in a crowded graph.
 * Nothing is stored and nothing is resolved here: a line is what `mappingOf` made of the references (mapping-lines-model.js), and the words of a row are those the details of a line use
 * (mapping-details.js); this file only arranges them. The canvas paints what it says (canvas.js `#paintActive`, `#describeMapping`); the paths of the lines are mapping-routes-model.js. */
import { lineLabelWithState, placeLabelOf, verdictWords } from "./mapping-details.js";

/** More lines in the graph than this: while a card is selected the lines that are not its own are reduced to their two ends (stubs); with this many or fewer they only step back (dimmed). */
export const STUB_THRESHOLD = 8;
/** How much of a line is left at each end of it when it is reduced to stubs, in canvas units. */
export const STUB_LENGTH = 34;
/** Two cards whose tops lie this near are in one row of cards when the lines are put in the order of the keyboard. */
export const ROW_TOLERANCE = 40;

/** The lines of a graph, each once (a list that repeats a line is read as one that does not), and only those between two different cards. */
function distinctOf(lines) {
  const seen = new Set();
  const found = [];
  for (const line of lines ?? []) {
    if (!line || line.from === line.to || seen.has(line.id)) continue;
    seen.add(line.id);
    found.push(line);
  }
  return found;
}

/**
 * How many lines come to each card and how many leave it. A line is one pair of cards in one direction, however many references it holds (two references of one pair are one line, as on the canvas), so the
 * number is the number of cards the data comes from, and goes to.
 * @param {{id: string, from: string, to: string}[]} lines the lines of `mappingOf`
 * @returns {Map<string, {gets: number, gives: number}>} for each card that is on a line (a card with no line is not in it)
 */
export function countsOf(lines) {
  const counts = new Map();
  const of = (id) => {
    if (!counts.has(id)) counts.set(id, { gets: 0, gives: 0 });
    return counts.get(id);
  };
  for (const line of distinctOf(lines)) {
    of(line.from).gives += 1;
    of(line.to).gets += 1;
  }
  return counts;
}

/**
 * The lines of a card: those that end at it (what it gets) and those that start at it (what it gives), the ids of both, and the cards at their other ends.
 * @returns {{gets: object[], gives: object[], lineIds: Set<string>, ends: Set<string>}}
 */
export function focusOf(lines, cardId) {
  const mine = distinctOf(lines).filter((line) => line.from === cardId || line.to === cardId);
  const gets = mine.filter((line) => line.to === cardId);
  const gives = mine.filter((line) => line.from === cardId);
  return { gets, gives, lineIds: new Set(mine.map((line) => line.id)), ends: new Set(mine.map((line) => (line.from === cardId ? line.to : line.from))) };
}

/** Whether a graph with this many lines reduces the lines that are not the selected card's to stubs (more than `STUB_THRESHOLD`). */
export function stubsWanted(lineCount) {
  return Number.isFinite(lineCount) && lineCount > STUB_THRESHOLD;
}

/**
 * The two ends of a path that is reduced to stubs, as path data: `length` units from its start and from its end, with nothing between. A path that is not much longer than the two stubs together has
 * nothing to leave out, so there is none (the line stays as it is).
 * @param {{x: number, y: number}[]} points the points of the path in order (mapping-routes-model.js gives one every 2 units)
 * @returns {string|null} `M x y L x y ... M x y L x y ...`, or null
 */
export function stubsOf(points, length = STUB_LENGTH) {
  const list = (points ?? []).filter((p) => p && Number.isFinite(p.x) && Number.isFinite(p.y));
  if (list.length < 2) return null;
  const along = [0];
  for (let i = 1; i < list.length; i += 1) along.push(along[i - 1] + Math.hypot(list[i].x - list[i - 1].x, list[i].y - list[i - 1].y));
  const total = along[along.length - 1];
  if (!(total > 2 * length + 12)) return null; // the two stubs would nearly meet: nothing worth leaving out
  const at = (p) => `${Math.round(p.x * 100) / 100} ${Math.round(p.y * 100) / 100}`;
  const pointAt = (distance) => {
    const i = Math.max(1, along.findIndex((each) => each >= distance));
    const span = along[i] - along[i - 1];
    const k = span > 0 ? (distance - along[i - 1]) / span : 0;
    return { x: list[i - 1].x + (list[i].x - list[i - 1].x) * k, y: list[i - 1].y + (list[i].y - list[i - 1].y) * k };
  };
  const part = (from, to) => [pointAt(from), ...list.filter((_, i) => along[i] > from && along[i] < to), pointAt(to)];
  const piece = (points) => `M ${at(points[0])} ${points.slice(1).map((p) => `L ${at(p)}`).join(" ")}`;
  return `${piece(part(0, length))} ${piece(part(total - length, total))}`;
}

/**
 * The order the lines are reached in with the keyboard (and read in by a screen reader): by where the card each comes from lies, left to right in a row and the rows from the top down, and within a
 * card by where the line starts. The order of the settings, in which the lines are made, has nothing to do with what is seen. A line whose place is not known comes last, in the order it came.
 * @param {{id: string, from: string}[]} lines
 * @param {{boxOf: (cardId: string) => ({x: number, y: number}|null|undefined), startOf?: (line: object) => ({x: number, y: number}|null|undefined)}} where `boxOf` is the rectangle of a card in canvas
 *   units, `startOf` the point a line starts at (its route)
 * @returns {object[]} the same lines in the new order
 */
export function tabOrder(lines, { boxOf, startOf = () => null }) {
  const known = (p) => p && Number.isFinite(p.x) && Number.isFinite(p.y);
  const list = (lines ?? []).map((line, index) => ({ line, index, card: boxOf(line.from), start: startOf(line) }));
  const placed = list.filter((item) => known(item.card));
  const rest = list.filter((item) => !known(item.card));
  // the rows of cards: the cards from the top down, a new row where a card's top lies more than the tolerance below the first of its row
  const cards = [...new Map(placed.map((item) => [item.line.from, item.card])).entries()].sort(([ida, a], [idb, b]) => a.y - b.y || a.x - b.x || (ida < idb ? -1 : ida > idb ? 1 : 0));
  const rowOf = new Map();
  let anchor = null;
  let row = -1;
  for (const [id, box] of cards) {
    if (anchor === null || box.y - anchor > ROW_TOLERANCE) {
      row += 1;
      anchor = box.y;
    }
    rowOf.set(id, row);
  }
  const compare = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  placed.sort((a, b) => {
    if (a.line.from !== b.line.from) return rowOf.get(a.line.from) - rowOf.get(b.line.from) || a.card.x - b.card.x || compare(a.line.from, b.line.from);
    const [p, q] = [known(a.start) ? a.start : { x: Infinity, y: Infinity }, known(b.start) ? b.start : { x: Infinity, y: Infinity }];
    return p.y - q.y || p.x - q.x || compare(a.line.id, b.line.id) || a.index - b.index;
  });
  return [...placed, ...rest].map((item) => item.line);
}

/** The place a reference of a line sits in, as the details of a line name it: a setting of the card that holds it, or the place of a guard (`guard` is then true, for its shield). */
function placesOf(line, reader, settingOf) {
  const seen = new Set();
  const places = [];
  for (const occurrence of line.occurrences ?? []) {
    const label = placeLabelOf(reader, occurrence, settingOf);
    if (seen.has(label)) continue;
    seen.add(label);
    places.push({ label, guard: Boolean(occurrence.guard) });
  }
  return places;
}

/** The sign a row carries for what is wrong with its line: the worst of its references (the verdicts of mapping-validity-model.js), in the words of the details of a line. */
function stateOfRow(judged, nameOf, from) {
  const verdicts = judged?.verdicts ?? [];
  const worst = ["unfit", "warning"].find((state) => verdicts.some((verdict) => verdict.state === state));
  if (!worst) return { state: "ok", stateLabel: "" };
  const words = verdictWords(verdicts.find((verdict) => verdict.state === worst), { node: from ? nameOf(from) : "" });
  return { state: worst, stateLabel: words?.label ?? "" };
}

/**
 * What the details of a selected card say: its name and, in two groups, one row for each line that comes to it (`gets`, the card the data comes from) and leaves it (`gives`, the card that uses it).
 * A row says the other card, what is on the line (its label), where the references sit (the settings of the card that holds them, a guard's place with its shield), what is wrong with the line, and
 * the name of the line for a screen reader (the same as the line's own); `lineId` is what activating the row selects. A group with no row is not there.
 * @param {string} cardId
 * @param {object[]} lines the lines of `mappingOf`
 * @param {Map<string, object>|object[]} nodes the nodes of the graph
 * @param {{nameOf: (node: object) => string, settingOf: (node: object, key: string) => string}} words how a node and a setting of it are called
 * @param {(lineId: string) => ({state: string, verdicts: object[]}|undefined)} [judgedOf] what `validityOf` says of a line
 * @returns {{id: string, title: string, counts: {gets: number, gives: number}, groups: {key: "gets"|"gives", rows: {lineId: string, other: string, label: string, places: {label: string, guard: boolean}[], references: number,
 *   state: string, stateLabel: string, name: string}[]}[]}}
 */
export function cardDetailsOf(cardId, lines, nodes, { nameOf, settingOf }, judgedOf = () => undefined) {
  const byId = nodes instanceof Map ? nodes : new Map((nodes ?? []).map((node) => [node.id, node]));
  const focus = focusOf(lines, cardId);
  const row = (line, otherId) => {
    const other = byId.get(otherId);
    const judged = judgedOf(line.id);
    return {
      lineId: line.id,
      other: other ? nameOf(other) : "",
      label: line.label,
      places: placesOf(line, byId.get(line.to), settingOf), // the references sit in the settings of the card the line leads to
      references: line.occurrences?.length ?? 0,
      ...stateOfRow(judged, nameOf, byId.get(line.from)),
      name: lineLabelWithState(line, byId, nameOf, judged),
    };
  };
  const byName = (a, b) => a.other.localeCompare(b.other) || (a.lineId < b.lineId ? -1 : a.lineId > b.lineId ? 1 : 0);
  const groups = [
    { key: "gets", rows: focus.gets.map((line) => row(line, line.from)).sort(byName) },
    { key: "gives", rows: focus.gives.map((line) => row(line, line.to)).sort(byName) },
  ].filter((group) => group.rows.length);
  const card = byId.get(cardId);
  return { id: `card:${cardId}`, title: card ? nameOf(card) : "", counts: { gets: focus.gets.length, gives: focus.gives.length }, groups };
}
