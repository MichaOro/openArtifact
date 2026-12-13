/* Geometry of the graph canvas. Pure functions over plain node/edge objects as the API returns
 * them; what a kind of node looks like and may connect to comes from its view (node-types.js). */
import { FIRST_ROW, HEADER, PAD, STAGE_MARGIN, slotHeights, typeOf } from "./node-types.js";
import { t } from "../i18n.js";
import { EDGE_KINDS, kindOfEdge } from "./edge-kinds.js";

export { PAD, STAGE_MARGIN }; // PAD: unit of spacing; STAGE_MARGIN: the band between a stage's outer and inner border
export const ACTION_GAP = 64; // space between neighbouring actions
export const TOP_LEVEL_GAP = 96; // space between a new node of the main line and its neighbour
export const TOOL_GAP = 120; // space between an agent and the tools hanging below it
export const STAGE_MIN = { width: 320, height: 220 };
export const EDGE_STYLES = { curved: t("editor.geometry.curved"), straight: t("editor.geometry.straight"), elbow: t("editor.geometry.elbow") };

/** What a node is called on the canvas (a linked node carries the name of what it links to). */
export function displayName(node) {
  return typeOf(node).displayName(node);
}

/** The same name in two parts for the card: what the user named and the system's number of a placement (or null). */
export function nameParts(node) {
  return typeOf(node).nameParts(node);
}

/** Node size in world units. */
export function sizeOf(node) {
  return typeOf(node).size(node);
}

/** Top-left corner on the canvas; a node inside a stage is positioned relative to the stage's body. */
export function originOf(node, nodes) {
  if (!node.stage_id) return { x: node.x, y: node.y };
  const stage = nodes.get(node.stage_id);
  return { x: stage.x + node.x, y: stage.y + HEADER + node.y };
}

/** The node's rectangle on the canvas. */
export function boxOf(node, nodes) {
  return { ...originOf(node, nodes), ...sizeOf(node) };
}

/** Where a port sits on the canvas (`slot` picks one of a stage's three points per side). */
export function portPoint(node, port, nodes, slot = 0) {
  const origin = originOf(node, nodes);
  const local = typeOf(node).portLocal(node, port, slot, nodes);
  return { x: origin.x + local.x, y: origin.y + local.y };
}

/** May `source.sourcePort` feed `target.targetPort`? Mirrors the server's rules (node_types.py). */
export function canConnect(source, sourcePort, target, targetPort) {
  const from = typeOf(source);
  const to = typeOf(target);
  if (!from.outputs.some((p) => p.name === sourcePort) || !to.inputs.some((p) => p.name === targetPort)) return false;
  if (!from.isVisible(source, sourcePort) || !to.isVisible(target, targetPort)) return false;
  return from.canFeed(source, sourcePort, target, targetPort);
}

/**
 * May a connection that was pressed at `start` end at `other`? Pressed at an output (or a stage's two-way point) it feeds
 * `other`, pressed at an input it is fed by `other`: the rule is `canConnect` with the two ends in their own roles, so a
 * connection reads the same whichever end it was drawn from. Each end is {node, port, direction}.
 */
export function canConnectFrom(start, other) {
  if (start.direction === "input") return other.direction !== "input" && canConnect(other.node, other.port, start.node, start.port);
  return other.direction !== "output" && canConnect(start.node, start.port, other.node, other.port);
}

export const CORNER = 12; // radius of rounded corners
/** How far a routed edge keeps away from the nodes. At the least size of a stage this and the corner (40) still fit the band (STAGE_MARGIN, 56) under its lowest action; in a larger stage the line stays this close to the nodes. */
export const DETOUR = 28;
const TIGHT = 48; // a forward connection with less room than this would bend too sharply

/**
 * The path of an edge in the given style. A connection that has to go back, or that has too little
 * room to bend, leaves to the right, runs below both nodes and comes in from the left instead of
 * cutting across them (rounded for curved and elbow, with sharp corners for straight).
 */
export function edgePath(from, to, fromBox, toBox, { routed = true, style = "curved", kind = EDGE_KINDS.flow } = {}) {
  if (kind.route === "hang") return attachmentPath(from, to, fromBox, toBox, { routed, style }); // the route of the kind (edge-kinds.js)
  if (kind.route === "back") return backPath(from, to, fromBox, toBox, { routed, style });
  const dx = to.x - from.x;
  const level = Math.abs(to.y - from.y) < 1; // a straight run needs no room to bend: it is drawn as it is
  if (routed && dx < TIGHT && !(dx > 0 && level)) {
    const low = Math.max(fromBox.y + fromBox.height, toBox.y + toBox.height) + DETOUR;
    const points = [from, { x: from.x + DETOUR, y: from.y }, { x: from.x + DETOUR, y: low }, { x: to.x - DETOUR, y: low }, { x: to.x - DETOUR, y: to.y }, to];
    return polyline(points, style === "straight" ? 0 : CORNER);
  }
  if (style === "straight") return polyline([from, to], 0);
  if (style === "elbow") {
    const middle = from.x + dx / 2;
    return polyline([from, { x: middle, y: from.y }, { x: middle, y: to.y }, to], CORNER);
  }
  const reach = Math.min(Math.max(dx / 2, 48), 220);
  return `M ${from.x} ${from.y} C ${from.x + reach} ${from.y}, ${to.x - reach} ${to.y}, ${to.x} ${to.y}`;
}

/** How far a mapping line may bend out of its side of a card (screen-independent, in canvas units). */
const MAPPING_REACH = { least: 24, most: 160 };

/**
 * The line of a mapping (the kind `mapping`, edge-kinds.js): it joins two CARDS, not two ports, so it leaves the side of the first that faces the second and ends at the side of the
 * second that faces the first (the sides across the wider gap: left and right when the cards lie side by side, top and bottom when one is above the other), at the middle of
 * the side. `offset` moves the line sideways, to the right-hand side of the way it runs when positive (so a line and the line back run on different sides), and keeps it clear of a connection of the flow that joins the same two cards at the middle of their sides.
 * @returns {{d: string, start: {x: number, y: number}, end: {x: number, y: number}}}
 */
export function mappingPath(fromBox, toBox, { offset = 0 } = {}) {
  const centre = (box) => ({ x: box.x + box.width / 2, y: box.y + box.height / 2 });
  const from = centre(fromBox);
  const to = centre(toBox);
  const across = Math.max(toBox.x - (fromBox.x + fromBox.width), fromBox.x - (toBox.x + toBox.width));
  const below = Math.max(toBox.y - (fromBox.y + fromBox.height), fromBox.y - (toBox.y + toBox.height));
  const side = Math.sign(to.x - from.x) || 1;
  const down = Math.sign(to.y - from.y) || 1;
  let start;
  let end;
  let tangent;
  if (across >= below) {
    start = { x: side > 0 ? fromBox.x + fromBox.width : fromBox.x, y: from.y + offset * side };
    end = { x: side > 0 ? toBox.x : toBox.x + toBox.width, y: to.y + offset * side };
    tangent = { x: side, y: 0 };
  } else {
    start = { x: from.x - offset * down, y: down > 0 ? fromBox.y + fromBox.height : fromBox.y };
    end = { x: to.x - offset * down, y: down > 0 ? toBox.y : toBox.y + toBox.height };
    tangent = { x: 0, y: down };
  }
  return { d: mappingCurve(start, end, tangent).d, start, end };
}

/**
 * The curve of a mapping line between two points that lie on the sides of two cards: a cubic Bezier whose tangent at both ends is the normal of the side (`tangent`, the unit
 * vector the line leaves the first card by; it arrives along the same direction) and whose reach is half the distance, between the least and the most of `MAPPING_REACH`.
 * `mappingPath` draws exactly this; the router of the Mapping tab (mapping-routes-model.js) draws it for a line that is free, with an own place on each side.
 * @returns {{d: string, controls: [{x: number, y: number}, {x: number, y: number}]}} the path and the two control points
 */
export function mappingCurve(start, end, tangent) {
  const reach = Math.min(Math.max(Math.hypot(end.x - start.x, end.y - start.y) / 2, MAPPING_REACH.least), MAPPING_REACH.most);
  const first = { x: start.x + tangent.x * reach, y: start.y + tangent.y * reach };
  const second = { x: end.x - tangent.x * reach, y: end.y - tangent.y * reach };
  return { d: `M ${start.x} ${start.y} C ${first.x} ${first.y}, ${second.x} ${second.y}, ${end.x} ${end.y}`, controls: [first, second] };
}

/**
 * The line that leads the end of a loop's branch back to the loop node's input at its bottom (kind `loop`): out to the right of the last node of the
 * branch, down below both nodes, left under the loop node and up into its bottom port, in the corner style of the other routed lines (rounded for curved and
 * elbow, sharp for straight). It always runs below the two nodes it joins, so it reads as the way back whatever the nodes' places are. While it is dragged
 * (`routed` false, no second box yet) it runs below the lower of the two points.
 */
export function backPath(from, to, fromBox, toBox, { routed = true, style = "curved" } = {}) {
  const floor = routed && fromBox && toBox ? Math.max(fromBox.y + fromBox.height, toBox.y + toBox.height) : Math.max(from.y, to.y);
  const low = floor + DETOUR;
  const out = from.x + DETOUR;
  const points = [from, { x: out, y: from.y }, { x: out, y: low }, { x: to.x, y: low }, to];
  return polyline(points, style === "straight" ? 0 : CORNER);
}

/** How far below the bottom of the agent the tool's top must be for the short direct line (a tool lower than this hangs below its agent). */
const HANG = 24;

/**
 * A tool's attachment (the same for every tool kind): from the attachment port at the top of the tool to the port at the bottom of the agent.
 * A tool that hangs BELOW its agent takes the short line up in the chosen style (a curve, a straight line, or up, across and up with rounded
 * corners). A tool that is above its agent, or beside it with its
 * top higher than the agent's bottom, would make that line run through a card: the line then goes round, up above both cards, out to the side
 * that is nearer (past both cards), down below both and back to the agent's port from underneath. Rounded for curved and elbow, sharp corners for
 * straight. While a connection is dragged (`routed` false, one box) the direct line stays: there is no second card yet.
 */
export function attachmentPath(from, to, fromBox, toBox, { routed = true, style = "curved" } = {}) {
  if (!routed || !fromBox || !toBox || from.y - to.y >= HANG) {
    if (style === "straight") return polyline([from, to], 0);
    if (style === "elbow") {
      const middle = from.y + (to.y - from.y) / 2;
      return polyline([from, { x: from.x, y: middle }, { x: to.x, y: middle }, to], CORNER);
    }
    const reach = Math.min(Math.max(Math.abs(from.y - to.y) / 2, 32), 160);
    return `M ${from.x} ${from.y} C ${from.x} ${from.y - reach}, ${to.x} ${to.y + reach}, ${to.x} ${to.y}`;
  }
  const top = Math.min(fromBox.y, toBox.y) - DETOUR;
  const low = Math.max(fromBox.y + fromBox.height, toBox.y + toBox.height) + DETOUR;
  const right = Math.max(fromBox.x + fromBox.width, toBox.x + toBox.width) + DETOUR;
  const left = Math.min(fromBox.x, toBox.x) - DETOUR;
  const side = right - Math.max(from.x, to.x) <= Math.min(from.x, to.x) - left ? right : left;
  const points = [from, { x: from.x, y: top }, { x: side, y: top }, { x: side, y: low }, { x: to.x, y: low }, to];
  return polyline(points, style === "straight" ? 0 : CORNER);
}

/** A polyline whose inner corners are replaced by quadratic curves of the given radius. */
export function polyline(points, radius) {
  let d = `M ${points[0].x} ${points[0].y}`;
  for (let i = 1; i < points.length - 1; i += 1) {
    const [a, b, c] = [points[i - 1], points[i], points[i + 1]];
    const before = Math.min(radius, Math.hypot(b.x - a.x, b.y - a.y) / 2);
    const after = Math.min(radius, Math.hypot(c.x - b.x, c.y - b.y) / 2);
    const toward = (p, q, length) => {
      const size = Math.hypot(q.x - p.x, q.y - p.y) || 1;
      return { x: p.x + ((q.x - p.x) / size) * length, y: p.y + ((q.y - p.y) / size) * length };
    };
    const start = toward(b, a, before);
    const end = toward(b, c, after);
    d += ` L ${start.x} ${start.y} Q ${b.x} ${b.y} ${end.x} ${end.y}`;
  }
  const last = points[points.length - 1];
  return `${d} L ${last.x} ${last.y}`;
}

/** The actions inside a stage. */
export function actionsOf(stage, nodes) {
  return [...nodes.values()].filter((n) => n.stage_id === stage.id);
}

/**
 * Where a new stage (or timer) goes: right of the last node of the main line, or of the trigger.
 * `nodes` is the editor's Map of nodes.
 */
export function nextTopLevelPosition(nodes, kind) {
  const line = [...nodes.values()].filter((n) => typeOf(n).chain);
  const right = Math.max(...line.map((n) => n.x + sizeOf(n).width), 60);
  return { x: Math.round(right + TOP_LEVEL_GAP), y: kind === "stage" ? 40 : 172 };
}

/**
 * Where a new tool goes (ADR-040): below the agent `selectedId` names (or the last agent), right of the
 * tools already attached to it; `null` when there is no agent. `agentId` is the agent to attach it to.
 */
export function nextToolPosition(nodes, edges, selectedId) {
  const agents = [...nodes.values()].filter((n) => n.kind === "agent");
  const agent = nodes.get(selectedId)?.kind === "agent" ? nodes.get(selectedId) : agents[agents.length - 1];
  if (!agent) return null;
  const tools = [...edges.values()].filter((e) => e.target_id === agent.id && kindOfEdge(e).hangs).map((e) => nodes.get(e.source_id)).filter(Boolean);
  const x = tools.length ? Math.max(...tools.map((t) => t.x + sizeOf(t).width)) + ACTION_GAP / 2 : agent.x;
  return { agentId: agent.id, x, y: agent.y + sizeOf(agent).height + TOOL_GAP };
}

/**
 * Where an action may be put in its stage: not left of or above the inner border, STAGE_MARGIN from the stage's edge (the
 * highest row is FIRST_ROW below the header, see slotHeights). Right and below the stage grows with the action (fitStage), so
 * the inner border keeps its distance there too.
 */
export function clampInStage(x, y) {
  return { x: Math.max(STAGE_MARGIN, x), y: Math.max(FIRST_ROW, y) };
}

/** Where a new action goes: flows run left to right, so right of the last action of its stage, in the highest row. */
export function nextActionPosition(stage, nodes) {
  const actions = actionsOf(stage, nodes);
  const x = actions.length ? Math.max(...actions.map((a) => a.x + sizeOf(a).width)) + ACTION_GAP : STAGE_MARGIN;
  return { x, y: FIRST_ROW };
}

/** The least a stage may measure: its actions plus STAGE_MARGIN to the right and below, and never below STAGE_MIN. One function for both grips and fitStage. */
export function minStageSize(actions) {
  let width = STAGE_MIN.width;
  let height = STAGE_MIN.height;
  for (const action of actions) {
    const size = sizeOf(action);
    width = Math.max(width, action.x + size.width + STAGE_MARGIN);
    height = Math.max(height, HEADER + action.y + size.height + STAGE_MARGIN);
  }
  return { width, height };
}

/** A stage grows to hold its actions and never shrinks by itself; only a resize makes it smaller. */
export function fitStage(stage, actions) {
  const least = minStageSize(actions);
  return { width: Math.max(stage.width, least.width), height: Math.max(stage.height, least.height) };
}

/**
 * Where a node dragged by its port heights should settle so that a connection runs straight: `pairs` are
 * `{ own, other }` heights of one of its ports and the port it is connected to. The nearest pair within `threshold`
 * wins; the result is how far to move the node and the height that is then shared, or null when nothing is near.
 */
export function snapY(pairs, threshold) {
  let best = null;
  for (const { own, other } of pairs) {
    const delta = other - own;
    if (Math.abs(delta) <= threshold && (!best || Math.abs(delta) < Math.abs(best.delta))) best = { delta, y: other };
  }
  return best;
}

/**
 * The heights an action (or any node of a stage) can settle on so that a line to its stage's points is straight: its input
 * level with each of the stage's three points on the left edge, its first output level with each on the right edge. Each
 * entry is `{ own, other, from, to }` as `snapY` takes it (`from` and `to` are where the guide line starts and ends).
 */
export function slotPairs(node, nodes) {
  const stage = node.stage_id ? nodes.get(node.stage_id) : null;
  if (!stage) return [];
  const view = typeOf(node);
  const pairs = [];
  for (const [side, ports, edge] of [["in", view.inputs, "start"], ["out", view.outputs, "end"]]) {
    const port = ports.find((p) => !p.side && view.isVisible(node, p.name));
    if (!port) continue;
    const mine = portPoint(node, port.name, nodes);
    const heights = slotHeights(stage.height, side);
    heights.forEach((y) => pairs.push({ own: mine.y, other: stage.y + y, from: mine.x, to: edge === "start" ? stage.x : stage.x + stage.width }));
  }
  return pairs;
}

const LINES = { x: (b) => [b.x, b.x + b.width / 2, b.x + b.width], y: (b) => [b.y, b.y + b.height / 2, b.y + b.height] }; // left/centre/right, top/middle/bottom

/**
 * Where a dragged node settles on the edges and centres of other nodes. `box` is the node's rectangle and `candidates` are the
 * other nodes' rectangles, all in ONE frame (the canvas: use `boxOf`, never a stage-relative position). The horizontal position
 * settles when a left, centre or right line of the node lies within `threshold` of such a line of a candidate, the vertical one
 * likewise with top, middle and bottom. The nearest line wins per direction (the first candidate when equally near).
 * `portDelta` is how far a connected port would move the node vertically (`snapY`, or null): a port wins over an edge unless
 * the edge is strictly nearer, and then `y` is null (the port's own guide shows it).
 * Returns `{ x, y }`, each null or `{ delta, at, from, to }`: how far to move, the coordinate of the shared line and the
 * span (on the other axis) of the guide that runs through the node and every candidate sharing that line.
 */
export function snapToNodes(box, candidates, threshold, portDelta = null) {
  const result = { x: null, y: null };
  for (const axis of ["x", "y"]) {
    const across = axis === "x" ? ["y", "height"] : ["x", "width"];
    let best = null;
    for (const other of candidates) {
      for (const theirs of LINES[axis](other)) {
        for (const mine of LINES[axis](box)) {
          const delta = theirs - mine;
          if (Math.abs(delta) <= threshold && (!best || Math.abs(delta) < Math.abs(best.delta))) best = { delta, at: theirs };
        }
      }
    }
    if (!best || (axis === "y" && portDelta !== null && Math.abs(portDelta) <= Math.abs(best.delta))) continue;
    // the guide spans the node (where it settles) and every candidate that has a line there
    const placed = { ...box, [axis]: box[axis] + best.delta };
    const sharing = [placed, ...candidates.filter((c) => LINES[axis](c).some((line) => Math.abs(line - best.at) < 0.5))];
    best.from = Math.min(...sharing.map((b) => b[across[0]]));
    best.to = Math.max(...sharing.map((b) => b[across[0]] + b[across[1]]));
    result[axis] = best;
  }
  return result;
}

/**
 * The rectangles a dragged `node` may settle on (`snapToNodes`, `snapSpacing`): the other nodes of its own level, the same stage or,
 * for a free node (a stage among them), the free ones, in the canvas frame. Not the nodes in `moving` (moved with it). A tool that
 * hangs below an agent is a node like any other here (card #297); only its ports are not levelled (see `levelsPorts`).
 */
export function snapCandidates(node, nodes, moving) {
  return [...nodes.values()]
    .filter((other) => !moving.has(other.id) && (other.stage_id ?? null) === (node.stage_id ?? null))
    .map((other) => boxOf(other, nodes));
}

/** How far two spans [a0, a1] and [b0, b1] overlap (zero or less when they do not meet). */
const overlap = (a0, a1, b0, b1) => Math.min(a1, b1) - Math.max(a0, b0);

/**
 * Where a dragged node settles so that gaps are equal (card #248, stage 2): horizontal gaps between boxes of a row, vertical gaps
 * between boxes of a column. Like `snapToNodes` it works on rectangles of ONE frame (`boxOf`). Per direction there are two cases,
 * both only with neighbours that overlap the node in the OTHER direction:
 * 1. "between": the node lies between a neighbour before it and one after it and settles where both gaps are equal;
 * 2. "pair": the gap to one neighbour becomes the gap of an existing pair of neighbouring candidates (no candidate in between) of that row or column.
 * The shift must be within `threshold`; the nearest wins, the first found when equally near ("between" before "pair"), and a position
 * that would lie on a node is not offered. `beaten` is, per direction, the distance of a snap that already exists there (an edge
 * alignment or a connected port): spacing is used only when STRICTLY nearer, so each direction keeps one snap and the older one wins ties.
 * Returns `{ x, y }`, each null or `{ delta, rule, gaps }`: how far to move, the case, and the gaps to mark as segments
 * `{ from, to, at }` along the direction (`at` is the coordinate on the other axis, the middle of the overlap of the two boxes).
 */
export function snapSpacing(box, candidates, threshold, beaten = { x: null, y: null }) {
  const result = { x: null, y: null };
  for (const axis of ["x", "y"]) {
    const [pos, size, cross, span] = axis === "x" ? ["x", "width", "y", "height"] : ["y", "height", "x", "width"];
    const end = (b) => b[pos] + b[size];
    const meets = (a, b) => overlap(a[cross], a[cross] + a[span], b[cross], b[cross] + b[span]) > 0;
    const middle = (a, b) => { const lo = Math.max(a[cross], b[cross]); return lo + (Math.min(a[cross] + a[span], b[cross] + b[span]) - lo) * 0.75; }; // three quarters down the shared span: clear of the ports and their lines in the middle
    const row = candidates.filter((c) => meets(box, c));
    const centre = box[pos] + box[size] / 2;
    const options = [];
    // 1. between the nearest neighbour before and the nearest one after
    const before = row.filter((c) => c[pos] + c[size] / 2 < centre).sort((a, b) => end(b) - end(a))[0];
    const after = row.filter((c) => c[pos] + c[size] / 2 > centre).sort((a, b) => a[pos] - b[pos])[0];
    if (before && after && after[pos] - end(before) >= box[size]) {
      const target = (end(before) + after[pos] - box[size]) / 2;
      options.push({ target, gaps: (placed) => [{ from: end(before), to: target, at: middle(before, placed) }, { from: end(placed), to: after[pos], at: middle(placed, after) }], rule: "between" });
    }
    // 2. the same gap as an existing pair
    for (const a of candidates) {
      for (const b of candidates) {
        const gap = b[pos] - end(a);
        if (a === b || gap <= 0 || !meets(a, b)) continue;
        const crowded = candidates.some((c) => c !== a && c !== b && c[pos] < b[pos] && end(c) > end(a) && (meets(c, a) || meets(c, b)));
        if (crowded) continue; // something lies in the gap: it is not a gap of the row
        for (const n of row) {
          for (const target of [end(n) + gap, n[pos] - gap - box[size]]) {
            const reference = { from: end(a), to: b[pos], at: middle(a, b) };
            options.push({ target, rule: "pair", gaps: (placed) => [target > n[pos] ? { from: end(n), to: target, at: middle(n, placed) } : { from: end(placed), to: n[pos], at: middle(placed, n) }, reference] });
          }
        }
      }
    }
    let best = null;
    for (const option of options) {
      const delta = option.target - box[pos];
      if (Math.abs(delta) > threshold || (best && Math.abs(delta) >= Math.abs(best.delta))) continue;
      const placed = { ...box, [pos]: option.target };
      if (candidates.some((c) => meets(placed, c) && overlap(placed[pos], end(placed), c[pos], end(c)) > 0)) continue; // it would lie on a node
      best = { ...option, delta, placed };
    }
    const older = beaten[axis];
    if (!best || (older !== null && older !== undefined && Math.abs(best.delta) >= older)) continue;
    result[axis] = { delta: best.delta, rule: best.rule, gaps: best.gaps(best.placed) };
  }
  return result;
}
