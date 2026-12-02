import assert from "node:assert/strict";
import { before, test } from "node:test";
import { loadTypes } from "./support.mjs";

const JS = "../../openartifact/static/js/editor/";
const { loadNodeTypes } = await import(`${JS}node-types.js`);
const g = await import(`${JS}geometry.js`);

before(() => loadTypes(loadNodeTypes));

const stage = { id: "s", kind: "stage", name: "Build", x: 100, y: 40, width: 400, height: 300 };
const action = (id, x, fields = {}) => ({ id, kind: "action", name: "Action", stage_id: "s", x, y: 48, ...fields });
const nodesOf = (...list) => new Map(list.map((n) => [n.id, n]));

test("constants", () => {
  assert.deepEqual([g.PAD, g.ACTION_GAP, g.TOP_LEVEL_GAP, g.STAGE_MIN], [24, 64, 96, { width: 320, height: 220 }]);
  assert.equal(g.STAGE_MARGIN, 56, "the band between a stage's outer and inner border");
  assert.deepEqual(g.EDGE_STYLES, { curved: "Curved", straight: "Straight", elbow: "Elbow" });
});

test("displayName and sizeOf follow the kind", () => {
  assert.equal(g.displayName(action("a", 0, { definition_name: "Deploy" })), "Deploy");
  assert.deepEqual(g.sizeOf(stage), { width: 400, height: 300 });
});

test("a node of a stage is placed relative to the stage body, below its header", () => {
  const a = action("a", 24);
  const nodes = nodesOf(stage, a);
  assert.deepEqual(g.originOf(stage, nodes), { x: 100, y: 40 });
  assert.deepEqual(g.originOf(a, nodes), { x: 124, y: 40 + 44 + 48 });
  assert.deepEqual(g.boxOf(a, nodes), { x: 124, y: 132, width: 228, height: 76 });
});

test("portPoint adds the local position to the origin; a stage port honours its slot", () => {
  const a = action("a", 24, {});
  const nodes = nodesOf(stage, a);
  assert.deepEqual(g.portPoint(a, "in", nodes), { x: 124, y: 132 + 38 });
  const [top, middle, bottom] = [0, 1, 2].map((slot) => g.portPoint(stage, "end", nodes, slot).y - 40);
  assert.ok(Math.abs(middle - (top + bottom) / 2) < 1e-9, "the middle point is halfway between the top and the bottom one");
  assert.deepEqual(g.portPoint(stage, "start", nodes, 0).x, 100);
  assert.deepEqual(g.portPoint(stage, "end", nodes, 0).x, 500);
});

test("the attachment points of a stage follow the stage's height, not its actions", () => {
  const level = (x, y, message) => assert.ok(Math.abs(x - y) < 1e-9, `${message}: ${x} against ${y}`);
  const heights = (nodes, side = "start") => [0, 1, 2].map((slot) => g.portPoint(stage, side, nodes, slot).y);
  const a = action("a", 24, {});
  const low = action("b", 300, { y: 160 });
  assert.deepEqual(heights(nodesOf(stage)), heights(nodesOf(stage, a)), "an action changes nothing");
  assert.deepEqual(heights(nodesOf(stage, a, low)), heights(nodesOf(stage)), "nor do two, one far below the other");
  assert.deepEqual(heights(nodesOf(stage, a), "end"), heights(nodesOf(stage), "end"), "the same on the right");
  // the top point is level with the input of an action placed where a new action goes
  const first = action("n", 24, { y: g.nextActionPosition(stage, nodesOf(stage)).y });
  level(g.portPoint(stage, "start", nodesOf(stage, first), 0).y, g.portPoint(first, "in", nodesOf(stage, first)).y, "top = first row (input)");
  level(g.portPoint(stage, "end", nodesOf(stage, first), 0).y, g.portPoint(first, "pass", nodesOf(stage, first)).y, "top = first row (On Pass)");
  // the bottom point is level with the input of an action dragged to the inner border at the bottom (without the stage growing)
  const lowest = action("z", 56, { y: stage.height - 44 - g.STAGE_MARGIN - 76 });
  const lowestNodes = nodesOf(stage, lowest);
  assert.equal(g.fitStage(stage, g.actionsOf(stage, lowestNodes)).height, stage.height, "the stage does not grow for it");
  level(g.portPoint(stage, "start", lowestNodes, 2).y, g.portPoint(lowest, "in", lowestNodes).y, "bottom = lowest action (input)");
  level(g.portPoint(stage, "end", lowestNodes, 2).y, g.portPoint(lowest, "pass", lowestNodes).y, "bottom = lowest action (On Pass)");
  level(heights(lowestNodes)[1], (heights(lowestNodes)[0] + heights(lowestNodes)[2]) / 2, "the middle one is halfway");
});

test("the top point is level with an action at the very top: where the drag stops, the highest row", () => {
  const level = (x, y, message) => assert.ok(Math.abs(x - y) < 1e-9, `${message}: ${x} against ${y}`);
  // an action dragged far above the stage is stopped by clampInStage: its input is then level with the top point
  const dragged = action("d", 24, { ...g.clampInStage(24, -500) });
  const nodes = nodesOf(stage, dragged);
  assert.equal(dragged.y, g.nextActionPosition(stage, nodesOf(stage)).y, "the highest row is where a new action goes");
  level(g.portPoint(stage, "start", nodes, 0).y, g.portPoint(dragged, "in", nodes).y, "top = the highest an action can sit (input)");
  level(g.portPoint(stage, "end", nodes, 0).y, g.portPoint(dragged, "pass", nodes).y, "top = the highest an action can sit (On Pass)");
  const [top, middle, bottom] = [0, 1, 2].map((slot) => g.portPoint(stage, "start", nodes, slot).y);
  level(middle, (top + bottom) / 2, "the middle one is halfway between the top and the bottom one");
  assert.ok(top < middle && middle < bottom, "in order");
  const smallest = { ...stage, height: g.STAGE_MIN.height };
  const [a, b, c] = [0, 1, 2].map((slot) => g.portPoint(smallest, "start", nodesOf(smallest), slot).y - smallest.y);
  assert.ok(a < b && b < c && c <= smallest.height - 8, `in order inside the edge at the smallest size: ${a}, ${b}, ${c}`);
});

test("the attachment points follow a resized stage at once", () => {
  const taller = { ...stage, height: 460 };
  const [top, , bottom] = [0, 1, 2].map((slot) => g.portPoint(stage, "start", nodesOf(stage), slot).y - stage.y);
  const [top2, , bottom2] = [0, 1, 2].map((slot) => g.portPoint(taller, "start", nodesOf(taller), slot).y - taller.y);
  assert.equal(top2, top, "the first row does not move");
  assert.equal(bottom2 - bottom, 160, "the bottom point moves with the bottom edge");
});

test("an attachment point never leaves its stage's edge", () => {
  const small = { ...stage, height: 100 };
  const [first, , last] = [0, 1, 2].map((slot) => g.portPoint(small, "start", nodesOf(small), slot).y - small.y);
  assert.ok(last <= small.height - 8, `the lowest point stays inside: ${last}`);
  assert.ok(first >= 22 && first <= last, `the first point stays below the header's middle and above the last: ${first}`);
});

test("an action's ports offer the heights of its stage's points to settle on", () => {
  const a = action("a", 24, { config: { on_failure: "error_output" }, y: 100 });
  const nodes = nodesOf(stage, a);
  const pairs = g.slotPairs(a, nodes);
  assert.equal(pairs.length, 6, "three on the left for its input, three on the right for its On Pass");
  const own = g.portPoint(a, "in", nodes);
  const left = pairs.filter((pair) => pair.own === own.y);
  assert.deepEqual(left.map((pair) => pair.other), [0, 1, 2].map((slot) => g.portPoint(stage, "start", nodes, slot).y));
  assert.deepEqual(left.map((pair) => [pair.from, pair.to]), [0, 1, 2].map(() => [own.x, 100]), "the guide runs from the port to the stage's edge");
  const right = pairs.filter((pair) => pair.own === g.portPoint(a, "pass", nodes).y);
  assert.deepEqual(right.map((pair) => pair.other), [0, 1, 2].map((slot) => g.portPoint(stage, "end", nodes, slot).y));
  assert.deepEqual(g.slotPairs(stage, nodes), [], "a stage has no stage of its own");
  assert.deepEqual(g.slotPairs({ ...a, kind: "code" }, nodes).length > 0, true, "any node of a stage settles on its points");
});

test("minStageSize is what the actions need, however large the stage is", () => {
  assert.deepEqual(g.minStageSize([]), { width: 320, height: 220 });
  const far = { x: 400, y: 200, kind: "action", config: {} };
  assert.deepEqual(g.minStageSize([far]), { width: 400 + 228 + g.STAGE_MARGIN, height: 44 + 200 + 76 + g.STAGE_MARGIN }, "its actions plus the band, on the right and below alike");
  // fitStage keeps a larger stage; minStageSize is the floor a resize may go down to
  assert.deepEqual(g.fitStage({ width: 900, height: 700 }, [far]), { width: 900, height: 700 });
});

test("snapY: equally near candidates keep the order given (a connected point is listed first)", () => {
  assert.deepEqual(g.snapY([{ own: 100, other: 104, connected: true }, { own: 100, other: 96 }], 8), { delta: 4, y: 104 });
});

test("snapY pulls a node level with a connected port within the threshold and ignores the rest", () => {
  assert.deepEqual(g.snapY([{ own: 100, other: 105 }], 8), { delta: 5, y: 105 });
  assert.equal(g.snapY([{ own: 100, other: 109 }], 8), null, "outside the threshold");
  assert.deepEqual(g.snapY([{ own: 100, other: 107 }, { own: 100, other: 96 }], 8), { delta: -4, y: 96 }, "the nearest wins");
  assert.deepEqual(g.snapY([{ own: 100, other: 100 }], 8), { delta: 0, y: 100 }, "already level");
  assert.equal(g.snapY([], 8), null);
});

test("canConnect needs both ports to exist and be shown, then asks the kind", () => {
  const a = action("a", 24, { config: {} });
  const b = action("b", 300);
  assert.equal(g.canConnect(a, "pass", b, "in"), true);
  assert.equal(g.canConnect(a, "nope", b, "in"), false, "no such output");
  assert.equal(g.canConnect(a, "out", b, "nope"), false, "no such input");
  assert.equal(g.canConnect(a, "error", b, "in"), false, "On Error is hidden unless the action goes on through the error output (ADR-061)");
  assert.equal(g.canConnect(b, "pass", { ...a, stage_id: "x" }, "in"), false, "an action of another stage");
  assert.equal(g.canConnect({ ...a, config: { on_failure: "error_output" } }, "error", b, "in"), true);
  const output = { id: "o", kind: "output", fail_enabled: false };
  const code = { id: "c", kind: "code" };
  assert.equal(g.canConnect(code, "fail", output, "fail"), false, "the Fail port is hidden");
  assert.equal(g.canConnect(code, "pass", output, "pass"), true);
  assert.equal(g.canConnect(code, "pass", { ...output, fail_enabled: true }, "fail"), true);
});

const box = (x, y, width = 100, height = 50) => ({ x, y, width, height });

test("edgePath: a forward connection is a cubic curve with a bounded reach", () => {
  const near = g.edgePath({ x: 0, y: 0 }, { x: 60, y: 20 }, box(-100, -25), box(60, -5));
  assert.equal(near, "M 0 0 C 48 0, 12 20, 60 20", "reach never below 48");
  const mid = g.edgePath({ x: 0, y: 0 }, { x: 200, y: 20 }, box(-100, -25), box(200, -5));
  assert.equal(mid, "M 0 0 C 100 0, 100 20, 200 20");
  const far = g.edgePath({ x: 0, y: 0 }, { x: 1000, y: 0 }, box(-100, -25), box(1000, -25));
  assert.equal(far, "M 0 0 C 220 0, 780 0, 1000 0", "reach never above 220");
});

test("edgePath: a short forward connection between level ports is drawn straight, not routed around the nodes", () => {
  const level = g.edgePath({ x: 0, y: 50 }, { x: 24, y: 50 }, box(-100, 20), box(24, 20));
  assert.doesNotMatch(level, /Q/, "no detour: nothing has to bend");
  assert.match(level, /^M 0 50 C /);
  const off = g.edgePath({ x: 0, y: 50 }, { x: 24, y: 80 }, box(-100, 20), box(24, 50));
  assert.match(off, /Q/, "ports at different heights with little room still go around");
  assert.match(g.edgePath({ x: 40, y: 50 }, { x: 10, y: 50 }, box(-60, 20), box(10, 20)), /Q/, "a connection that goes back is still routed");
});

test("edgePath: straight and elbow forward connections", () => {
  const from = { x: 0, y: 0 };
  const to = { x: 200, y: 100 };
  assert.equal(g.edgePath(from, to, box(-100, -25), box(200, 75), { style: "straight" }), "M 0 0 L 200 100");
  assert.equal(
    g.edgePath(from, to, box(-100, -25), box(200, 75), { style: "elbow" }),
    "M 0 0 L 88 0 Q 100 0 100 12 L 100 88 Q 100 100 112 100 L 200 100",
  );
});

test("edgePath: a backward or too tight connection runs below both nodes", () => {
  const from = { x: 300, y: 20 };
  const to = { x: 100, y: 120 };
  const below = Math.max(0 + 50, 100 + 50) + 28;
  const rounded = g.edgePath(from, to, box(200, 0), box(100, 100));
  assert.ok(rounded.startsWith("M 300 20 L 316 20 Q 328 20 328 32"), rounded);
  assert.ok(rounded.includes(`${below}`), "passes below the lower node");
  assert.ok(rounded.endsWith("L 100 120"));
  const sharp = g.edgePath(from, to, box(200, 0), box(100, 100), { style: "straight" });
  assert.equal(sharp, `M 300 20 L 328 20 Q 328 20 328 20 L 328 ${below} Q 328 ${below} 328 ${below} L 72 ${below} Q 72 ${below} 72 ${below} L 72 120 Q 72 120 72 120 L 100 120`);
  // 47 pixels of room is still too tight, 48 is enough (the ports are at different heights: level ports run straight, see below)
  assert.ok(g.edgePath({ x: 0, y: 0 }, { x: 47, y: 10 }, box(-100, -25), box(47, -25)).includes(" Q "));
  assert.ok(g.edgePath({ x: 0, y: 0 }, { x: 48, y: 10 }, box(-100, -25), box(48, -25)).includes(" C "));
  // routed: false keeps the plain curve even going backwards
  assert.match(g.edgePath(from, to, box(200, 0), box(100, 100), { routed: false }), /^M 300 20 C /);
});

test("edgePath: two coincident points do not divide by zero", () => {
  const path = g.edgePath({ x: 5, y: 5 }, { x: 5, y: 5 }, box(0, 0), box(0, 0));
  assert.ok(!path.includes("NaN"), path);
});

test("actionsOf lists the nodes of a stage only", () => {
  const nodes = nodesOf(stage, action("a", 24), action("b", 300), action("c", 0, { stage_id: "t" }), { id: "tr", kind: "trigger", x: 0, y: 0 });
  assert.deepEqual(g.actionsOf(stage, nodes).map((n) => n.id), ["a", "b"]);
});

test("a new stage or timer goes to the right of the main line; the other kinds are not on it", () => {
  const trigger = { id: "t", kind: "trigger", x: 40, y: 40 };
  const only = nodesOf(trigger);
  assert.deepEqual(g.nextTopLevelPosition(only, "stage"), { x: 40 + 160 + 96, y: 40 });
  assert.deepEqual(g.nextTopLevelPosition(only, "timer"), { x: 296, y: 172 });
  const more = nodesOf(trigger, stage, { id: "x", kind: "action", x: 5000, y: 0, stage_id: "s" });
  assert.deepEqual(g.nextTopLevelPosition(more, "stage"), { x: 500 + 96, y: 40 }, "an action in a stage is not on the line");
  assert.deepEqual(g.nextTopLevelPosition(new Map(), "stage"), { x: 156, y: 40 }, "an empty graph starts at 60 + gap");
});

test("a new action goes right of the last one of its stage, or at the inner border", () => {
  assert.deepEqual(g.nextActionPosition(stage, nodesOf(stage)), { x: g.STAGE_MARGIN, y: 12 });
  const nodes = nodesOf(stage, action("a", 24), action("b", 300));
  assert.deepEqual(g.nextActionPosition(stage, nodes), { x: 300 + 228 + 64, y: 12 });
});

test("fitStage grows to hold the actions and never shrinks", () => {
  assert.deepEqual(g.fitStage({ width: 100, height: 100 }, []), { width: 320, height: 220 }, "the minimum");
  assert.deepEqual(g.fitStage({ width: 900, height: 700 }, []), { width: 900, height: 700 }, "the stage's own size wins when larger");
  const far = action("a", 400, { y: 200 });
  assert.deepEqual(g.fitStage({ width: 100, height: 100 }, [far]), { width: 400 + 228 + g.STAGE_MARGIN, height: 44 + 200 + 76 + g.STAGE_MARGIN });
  const small = action("b", 0, { y: 0 });
  assert.deepEqual(g.fitStage({ width: 100, height: 100 }, [small]), { width: 320, height: 220 });
});

test("a connection pressed at an input is fed by an output that fits, and one pressed at an output feeds an input that fits", () => {
  const a = action("a", 24);
  const b = action("b", 300);
  const end = (node, port, direction) => ({ node, port, direction });
  // from the input of b, a's On Pass is a source that fits (the same rule as pressing a's On Pass and dropping on b's input)
  assert.equal(g.canConnectFrom(end(b, "in", "input"), end(a, "pass", "output")), true);
  assert.equal(g.canConnect(a, "pass", b, "in"), true);
  // the other way round and the end that does not exist for this role
  assert.equal(g.canConnectFrom(end(a, "pass", "output"), end(b, "in", "input")), true);
  assert.equal(g.canConnectFrom(end(b, "in", "input"), end(a, "in", "input")), false); // an input is no source
  assert.equal(g.canConnectFrom(end(a, "pass", "output"), end(b, "pass", "output")), false); // an output feeds no output
  // a stage's two-way point can be the source for an action's input pressed at the input
  assert.equal(g.canConnectFrom(end(a, "in", "input"), end(stage, "start", "both")), g.canConnect(stage, "start", a, "in"));
});

test("the margin is the measured distance between a stage's top edge and the top of an action in the first row", () => {
  // the header and the first row: the one number the four sides share (not a second hard-coded value)
  assert.equal(g.STAGE_MARGIN, 44 + g.nextActionPosition(stage, nodesOf(stage)).y);
  assert.equal(g.STAGE_MARGIN, 44 + g.clampInStage(0, -999).y);
});

test("clampInStage stops an action at the inner border on the left and at the top; right and below the stage grows with it, keeping the band", () => {
  assert.deepEqual(g.clampInStage(-50, -50), { x: g.STAGE_MARGIN, y: 12 });
  assert.deepEqual(g.clampInStage(200, 90), { x: 200, y: 90 }, "inside it nothing changes");
  const nodes = nodesOf(stage, action("a", 700, { y: 400 }));
  const grown = g.fitStage(stage, g.actionsOf(stage, nodes));
  assert.equal(grown.width - (700 + 228), g.STAGE_MARGIN, "right: the outer border keeps the band's width from the action");
  assert.equal(grown.height - (44 + 400 + 76), g.STAGE_MARGIN, "below: likewise");
});

test("the right and the bottom grip stop at the same distance from the actions", () => {
  const a = action("a", 100, { y: 60 });
  const least = g.minStageSize([a]);
  assert.equal(least.width - (a.x + 228), least.height - (44 + a.y + 76), "the same band on both sides");
  assert.equal(g.fitStage({ width: 1, height: 1 }, [a]).width, Math.max(least.width, 320));
});

test("a loop back runs DETOUR below the lowest of the two nodes, whatever the size of the stage", () => {
  const a = action("a", 100, { y: 60 });
  const b = action("b", 400, { y: 60 });
  const nodes = nodesOf(stage, a, b);
  const from = g.portPoint(b, "error", nodes);
  const to = g.portPoint(a, "in", nodes);
  const lowest = Math.max(g.boxOf(a, nodes).y + 76, g.boxOf(b, nodes).y + 76);
  // a stage's size is not an input of the path: a taller stage gives the same line
  const d = g.edgePath(from, to, g.boxOf(b, nodes), g.boxOf(a, nodes), { style: "straight", within: { x: stage.x, y: stage.y, width: 700, height: 900 }, below: lowest + 300 });
  const ys = d.match(/-?\d+(\.\d+)?/g).map(Number).filter((_, i) => i % 2 === 1);
  assert.equal(Math.max(...ys), lowest + g.DETOUR, "the lowest run: DETOUR below the lowest node, not at the stage's bottom");
});

test("at the least size of a stage the loop, with its corner, still lies inside the outer border", () => {
  assert.ok(g.DETOUR + g.CORNER <= g.STAGE_MARGIN, "the detour and its corner fit into the band");
  const a = action("a", 100, { y: 60 });
  const b = action("b", 400, { y: 60 });
  const nodes = nodesOf(stage, a, b);
  const least = g.minStageSize([a, b]);
  const from = g.portPoint(b, "error", nodes);
  const to = g.portPoint(a, "in", nodes);
  const lowest = Math.max(g.boxOf(a, nodes).y + 76, g.boxOf(b, nodes).y + 76);
  const d = g.edgePath(from, to, g.boxOf(b, nodes), g.boxOf(a, nodes), { style: "straight" });
  const ys = d.match(/-?\d+(\.\d+)?/g).map(Number).filter((_, i) => i % 2 === 1);
  assert.equal(Math.max(...ys), lowest + g.DETOUR, "DETOUR below the lowest action");
  assert.ok(Math.max(...ys) <= stage.y + least.height - g.CORNER, "and inside the outer border at the least size");
});

const rect = (x, y, width = 100, height = 60) => ({ x, y, width, height });

test("snapToNodes: left, centre and right edges settle the horizontal position, with a vertical guide through both nodes", () => {
  const other = rect(200, 300); // lines 200, 250, 300
  const left = g.snapToNodes(rect(195, 0), [other], 8);
  assert.deepEqual(left.x, { delta: 5, at: 200, from: 0, to: 360 });
  assert.equal(left.y, null);
  assert.equal(g.snapToNodes(rect(228, 0, 40), [other], 8).x.at, 250, "centre (248) on the centre (250)");
  assert.equal(g.snapToNodes(rect(306, 0, 40), [other], 8).x.at, 300, "left edge (306) on the right edge (300)");
  assert.deepEqual(g.snapToNodes(rect(105, 0, 90), [other], 8).x.delta, 5, "its right edge (195) on the left edge (200)");
  assert.equal(g.snapToNodes(rect(209, 0, 10), [other], 8).x, null, "outside the threshold");
});

test("snapToNodes: top, middle and bottom settle the vertical position, with a horizontal guide", () => {
  const other = rect(200, 300); // lines 300, 330, 360
  assert.deepEqual(g.snapToNodes(rect(0, 296, 100, 20), [other], 8).y, { delta: 4, at: 300, from: 0, to: 300 });
  assert.equal(g.snapToNodes(rect(0, 303, 100, 20), [other], 8).y.at, 300, "top on top");
  assert.equal(g.snapToNodes(rect(0, 322, 100, 20), [other], 8).y.at, 330, "top (322) on the middle (330); its middle (332) is 2 from it");
  assert.equal(g.snapToNodes(rect(0, 366, 100, 20), [other], 8).y.at, 360, "top (366) on the bottom (360)");
  assert.equal(g.snapToNodes(rect(0, 0), [other], 8).y, null);
});

test("snapToNodes: the nearest line wins, the first candidate when equally near", () => {
  assert.equal(g.snapToNodes(rect(200, 0), [rect(206, 700), rect(203, 500)], 8).x.at, 203);
  assert.equal(g.snapToNodes(rect(200, 0), [rect(196, 500), rect(204, 700)], 8).x.at, 196, "the first of two equally near");
});

test("snapToNodes: a connected port wins over an edge when equally near, an edge only when strictly nearer", () => {
  const other = rect(0, 304);
  assert.equal(g.snapToNodes(rect(500, 300), [other], 8, 4).y, null, "equal: the port keeps it");
  assert.equal(g.snapToNodes(rect(500, 300), [other], 8, -4).y, null, "equally near on the other side");
  assert.equal(g.snapToNodes(rect(500, 300), [other], 8, 6).y.delta, 4, "the edge is nearer than the port");
  assert.equal(g.snapToNodes(rect(500, 300), [other], 8, null).y.delta, 4, "no port");
  assert.equal(g.snapToNodes(rect(200, 300), [rect(204, 0)], 8, 2).x.delta, 4, "the port only concerns the vertical position");
});

test("snapToNodes: nothing near, or no candidates, gives null in both directions", () => {
  assert.deepEqual(g.snapToNodes(rect(0, 0), [rect(500, 500)], 8), { x: null, y: null });
  assert.deepEqual(g.snapToNodes(rect(0, 0), [], 8), { x: null, y: null });
});

test("snapToNodes: the threshold in world units is 8 screen pixels divided by the zoom", () => {
  const other = rect(0, 0);
  assert.equal(g.snapToNodes(rect(12, 500), [other], 8 / 1).x, null, "zoom 1: 12 > 8");
  assert.equal(g.snapToNodes(rect(12, 500), [other], 8 / 0.5).x.delta, -12, "zoom 0.5: 16 world units");
  assert.equal(g.snapToNodes(rect(6, 500), [other], 8 / 2).x, null, "zoom 2: 4 world units");
  assert.equal(g.snapToNodes(rect(4, 500), [other], 8 / 2).x.delta, -4);
});

test("snapToNodes: the guide spans every node that shares the line", () => {
  assert.deepEqual(g.snapToNodes(rect(197, 600), [rect(200, 100), rect(200, 400)], 8).x, { delta: 3, at: 200, from: 100, to: 660 });
});

test("snapToNodes: nodes of a stage are compared on the canvas, not by their stage-relative position", () => {
  const a = action("a", 24);
  const b = action("b", 300, { y: 100 });
  const nodes = nodesOf(stage, a, b); // the stage is at x 100: b is at 400 on the canvas, a at 124
  const dragged = { ...g.boxOf(a, nodes), x: g.boxOf(b, nodes).x - 5 };
  assert.equal(g.snapToNodes(dragged, [g.boxOf(b, nodes)], 8).x.delta, 5);
  assert.equal(g.snapToNodes({ ...dragged, x: 295 }, [g.boxOf(b, nodes)], 8).x, null, "295 is near b's relative 300 but 105 from its place on the canvas");
});

// ── snapSpacing: equal gaps (card #248, stage 2) ──

test("snapSpacing: between two neighbours it settles where both gaps are equal, and marks both gaps", () => {
  const set = [rect(0, 0), rect(300, 0)]; // room 200 for a node 100 wide: 50 each side, so x 150
  const hit = g.snapSpacing(rect(146, 0), set, 8);
  assert.deepEqual(hit.x, { delta: 4, rule: "between", gaps: [{ from: 100, to: 150, at: 45 }, { from: 250, to: 300, at: 45 }] });
  assert.equal(hit.y, null, "no neighbour above or below");
  assert.equal(g.snapSpacing(rect(140, 0), set, 8).x, null, "10 away is outside the threshold");
});

test("snapSpacing: equal gaps in a column are the vertical direction", () => {
  const hit = g.snapSpacing(rect(0, 156), [rect(0, 0), rect(0, 300)], 8); // room 240 for 60: 90 each, so y 150
  assert.deepEqual(hit.y, { delta: -6, rule: "between", gaps: [{ from: 60, to: 150, at: 75 }, { from: 210, to: 300, at: 75 }] });
  assert.equal(hit.x, null);
});

test("snapSpacing: the gap to a neighbour becomes the gap of an existing pair, in a row", () => {
  const pair = [rect(0, 0), rect(160, 0)]; // gap 60
  const right = g.snapSpacing(rect(325, 0), pair, 8).x;
  assert.deepEqual(right, { delta: -5, rule: "pair", gaps: [{ from: 260, to: 320, at: 45 }, { from: 100, to: 160, at: 45 }] }, "the new gap and the one it copies");
  const left = g.snapSpacing(rect(-165, 0), pair, 8).x;
  assert.deepEqual([left.delta, left.rule, left.gaps[0]], [5, "pair", { from: -60, to: 0, at: 45 }], "left of the pair: x -160");
});

test("snapSpacing: the same gap as a pair, in a column", () => {
  const hit = g.snapSpacing(rect(0, 207), [rect(0, 0), rect(0, 100)], 8).y; // gap 40, so y 200
  assert.deepEqual([hit.delta, hit.rule], [-7, "pair"]);
});

test("snapSpacing: the nearest wins, and 'between' before 'pair' when equally near", () => {
  const row = [rect(0, 0), rect(160, 0), rect(600, 0)]; // pair gap 60 (x 320); between the 2nd and 3rd: x 380
  assert.deepEqual([g.snapSpacing(rect(382, 0), row, 8).x.rule, g.snapSpacing(rect(382, 0), row, 8).x.delta], ["between", -2]);
  assert.equal(g.snapSpacing(rect(322, 0), row, 8).x.rule, "pair");
  // both give x 400: the gap of the first two (100) is also the gap each side of a node of 50 between the others
  const tie = [rect(0, 0), rect(200, 0), rect(550, 0)];
  const hit = g.snapSpacing(rect(397, 0, 50), tie, 8).x;
  assert.deepEqual([hit.rule, hit.delta], ["between", 3]);
});

test("snapSpacing: an existing snap is beaten only when spacing is strictly nearer", () => {
  const set = [rect(0, 0), rect(300, 0)]; // spacing is 4 away
  assert.equal(g.snapSpacing(rect(146, 0), set, 8, { x: 4, y: null }).x, null, "as near: the older snap keeps the direction");
  assert.equal(g.snapSpacing(rect(146, 0), set, 8, { x: 3, y: null }).x, null, "the older is nearer");
  assert.equal(g.snapSpacing(rect(146, 0), set, 8, { x: 5, y: null }).x.delta, 4, "strictly nearer wins");
  assert.equal(g.snapSpacing(rect(146, 0), set, 8, { x: null, y: 0 }).x.delta, 4, "the other direction does not matter");
});

test("snapSpacing: neighbours must overlap the node in the other direction", () => {
  const set = [rect(0, 0), rect(300, 0)];
  assert.deepEqual(g.snapSpacing(rect(146, 0), [], 8), { x: null, y: null }, "no candidates");
  assert.equal(g.snapSpacing(rect(146, 500), set, 8).x, null, "the neighbours are in another row");
  assert.equal(g.snapSpacing(rect(146, 60), set, 8).x, null, "touching is no overlap");
  assert.equal(g.snapSpacing(rect(146, 40), set, 8).x.delta, 4, "an overlap of 20 is enough");
  assert.equal(g.snapSpacing(rect(146, 0), [rect(0, 0), rect(300, 500)], 8).x, null, "one of the two is in another row");
});

test("snapSpacing: a node in the gap spoils the pair and a place on a node is never offered", () => {
  const crowded = [rect(0, 0), rect(300, 0), rect(150, 0, 50)]; // the gap of the outer two (200) holds the third
  assert.equal(g.snapSpacing(rect(604, 0), crowded, 8).x, null, "x 600 would copy a gap that is not one");
  assert.equal(g.snapSpacing(rect(46, 0), [rect(0, 0), rect(160, 0)], 8).x, null, "no room between: it would lie on a node");
});

test("snapSpacing: the threshold in world units is 8 screen pixels divided by the zoom", () => {
  const set = [rect(0, 0), rect(300, 0)]; // x 150
  assert.equal(g.snapSpacing(rect(134, 0), set, 8 / 0.5).x.delta, 16, "zoom 0.5: 16 world units");
  assert.equal(g.snapSpacing(rect(144, 0), set, 8 / 2).x, null, "zoom 2: 4 world units, 6 away");
  assert.equal(g.snapSpacing(rect(147, 0), set, 8 / 2).x.delta, 3);
});

test("snapSpacing: boxes of different stages' frames are compared on the canvas", () => {
  const a = action("a", 24); // on the canvas at x 124 (the stage is at 100)
  const b = { id: "b", kind: "action", name: "Action", x: 600, y: 132 }; // free: its x is its place on the canvas
  const nodes = nodesOf(stage, a, b);
  const [boxA, boxB] = [g.boxOf(a, nodes), g.boxOf(b, nodes)];
  assert.deepEqual([boxA.x, boxB.x], [124, 600]);
  const width = boxA.width;
  const target = (boxA.x + width + boxB.x - width) / 2; // 362 on the canvas; with a at its relative 24 it would be 312
  assert.ok(boxB.x - (boxA.x + width) >= width, "room for the node");
  const dragged = { ...boxA, x: target - 3 };
  assert.equal(g.snapSpacing(dragged, [boxA, boxB], 8).x.delta, 3);
  assert.equal(g.snapSpacing(dragged, [{ ...boxA, x: a.x }, boxB], 8).x, null, "the relative position would put it 50 away");
});

// ── tools take part in the settling (card #297) ──

const tool = (id, x, y) => ({ id, kind: "http_tool", name: "Fetch", x, y });
const loose = (id, x, y) => ({ id, kind: "agent", name: "Agent", x, y });

test("snapCandidates: tools hanging below an agent are candidates, like any node of their level", () => {
  const nodes = nodesOf(loose("agent", 0, 0), tool("t1", 0, 200), tool("t2", 300, 200), tool("t3", 600, 200));
  const found = g.snapCandidates(nodes.get("t3"), nodes, new Set(["t3"]));
  assert.deepEqual(found, ["agent", "t1", "t2"].map((id) => g.boxOf(nodes.get(id), nodes)));
});

test("snapCandidates: a node moved with the dragged one and a node of another stage are no candidates", () => {
  const a = action("a", 24);
  const nodes = nodesOf(stage, a, tool("t1", 0, 0), tool("t2", 0, 300), loose("f", 400, 0));
  assert.deepEqual(g.snapCandidates(nodes.get("f"), nodes, new Set(["f", "t2"])), [stage, nodes.get("t1")].map((n) => g.boxOf(n, nodes)), "the stage is free like f, its action is not");
  assert.deepEqual(g.snapCandidates(a, nodes, new Set(["a"])), [], "an action of the stage compares only with the stage's own actions");
});

test("a tool settles level with another tool and with a function node, and at equal gaps, on the same rules", () => {
  const { width: w } = g.sizeOf(tool("t", 0, 0));
  const nodes = nodesOf(loose("f", -1000, -1000), tool("t1", 0, 200), tool("t2", 4 * w, 200), tool("t3", 2 * w + 4, 203));
  const candidates = g.snapCandidates(nodes.get("t3"), nodes, new Set(["t3"]));
  const dragged = g.boxOf(nodes.get("t3"), nodes);
  assert.equal(g.snapToNodes(dragged, candidates, 8).y.delta, -3, "level with the top edge of the other tools");
  assert.equal(g.snapSpacing(dragged, candidates, 8).x.delta, -4, "between the two tools: room 3w for w, so both gaps are w");
  assert.equal(g.snapToNodes({ ...dragged, x: -1000 + 3 }, candidates, 8).x.delta, -3, "level with the left edge of the function node");
});
