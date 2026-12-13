import test from "node:test";
import assert from "node:assert/strict";
import { ATTACHMENT_SOURCE_PORT, ATTACHMENT_TARGET_PORT, EDGE_KINDS, LINE_STYLES, LOOP_TARGET_PORT, attachmentLink, isAttachmentTarget, kindOfEdge, kindOfPort } from "../../openartifact/static/js/editor/edge-kinds.js";
import { attachmentPath, backPath, edgePath } from "../../openartifact/static/js/editor/geometry.js";

// The kinds of connection are data (ADR-093): this checks the table itself and that the common builder serves every row.

const FIELDS = ["route", "arrow", "styles", "hangs", "levelsPorts", "flowDecoration", "cssName", "label"];

test("every kind of connection declares every field the common code reads", () => {
  assert.deepEqual(Object.keys(EDGE_KINDS).sort(), ["attachment", "flow", "loop", "mapping"]); // card #238 added the way back of a loop; the Mapping tab adds the line of a mapping (ADR-152)
  for (const [name, kind] of Object.entries(EDGE_KINDS)) {
    for (const field of FIELDS) assert.ok(field in kind, `${name} lacks ${field}`);
    assert.equal(typeof kind.cssName({ source_port: "pass", target_port: "in" }), "string");
    // a connection of the graph offers its line styles in the bar of the connection; a mapping is no connection (nothing selects or restyles it), so it offers none
    assert.ok((name === "mapping" ? kind.styles.length === 0 : kind.styles.length >= 1) && kind.styles.every((s) => LINE_STYLES.includes(s)), `${name} offers an unknown style`);
  }
});

test("the toolbar of a connection offers exactly the styles of its kind: the tool attachment offers the same three as a flow edge", () => {
  assert.deepEqual(EDGE_KINDS.attachment.styles, EDGE_KINDS.flow.styles);
  assert.deepEqual(EDGE_KINDS.flow.styles, ["curved", "straight", "elbow"]);
});

test("the kind of an edge, and of a connection being dragged, comes from its ports", () => {
  assert.equal(kindOfEdge({ source_port: "pass", target_port: "in" }), EDGE_KINDS.flow);
  assert.equal(kindOfEdge({ source_port: ATTACHMENT_SOURCE_PORT, target_port: ATTACHMENT_TARGET_PORT }), EDGE_KINDS.attachment);
  assert.equal(kindOfPort(ATTACHMENT_SOURCE_PORT), EDGE_KINDS.attachment);
  assert.equal(kindOfPort(ATTACHMENT_TARGET_PORT), EDGE_KINDS.attachment);
  assert.equal(kindOfPort("pass"), EDGE_KINDS.flow);
  assert.equal(isAttachmentTarget(ATTACHMENT_TARGET_PORT), true);
  assert.equal(isAttachmentTarget("in"), false);
});

test("the attachment is the kind that hangs on its target: no arrow, not levelled with the ports of a stage, decorated as a tool", () => {
  assert.equal(EDGE_KINDS.attachment.hangs, true);
  assert.equal(EDGE_KINDS.attachment.arrow, false);
  assert.equal(EDGE_KINDS.attachment.levelsPorts, false);
  assert.equal(EDGE_KINDS.attachment.flowDecoration, "tool");
  assert.equal(EDGE_KINDS.flow.hangs, false);
  assert.equal(EDGE_KINDS.flow.arrow, true);
  assert.equal(EDGE_KINDS.flow.levelsPorts, true);
});

test("a new attachment names its tool as the source and its agent as the target", () => {
  assert.deepEqual(attachmentLink("t1", "a1"), { source_id: "t1", source_port: "tool", target_id: "a1", target_port: "tools" });
});

test("the common builder serves every kind and style: the attachment's route is the attachment builder, a flow edge is not", () => {
  const agent = { x: 400, y: 300, width: 250, height: 84 };
  const tool = { x: 430, y: 504, width: 180, height: 52 };
  const from = { x: tool.x + tool.width / 2, y: tool.y };
  const to = { x: agent.x + agent.width / 2, y: agent.y + agent.height };
  for (const style of LINE_STYLES) {
    assert.equal(edgePath(from, to, tool, agent, { style, kind: EDGE_KINDS.attachment }), attachmentPath(from, to, tool, agent, { style }), style);
    assert.notEqual(edgePath(from, to, tool, agent, { style, kind: EDGE_KINDS.attachment }), edgePath(from, to, tool, agent, { style, kind: EDGE_KINDS.flow }), style);
  }
  // the three styles of a tool below its agent are three different lines that start and end at the same ports
  const lines = LINE_STYLES.map((style) => attachmentPath(from, to, tool, agent, { style }));
  assert.equal(new Set(lines).size, 3);
  for (const d of lines) {
    assert.ok(d.startsWith(`M ${from.x} ${from.y}`), d);
    assert.ok(d.endsWith(`${to.x} ${to.y}`), d);
  }
});

// ── the way back of a loop (card #238): one kind for every loop node ──

test("a connection that arrives at the input a loop node is led back to is the kind loop, from whichever output it leaves", () => {
  for (const source_port of ["pass", "fail", "error", "each", "round"]) assert.equal(kindOfEdge({ source_port, target_port: LOOP_TARGET_PORT }), EDGE_KINDS.loop, source_port);
  assert.equal(kindOfEdge({ source_port: "each", target_port: "in" }), EDGE_KINDS.flow, "the way into the branch is an ordinary flow edge");
  assert.equal(kindOfPort(LOOP_TARGET_PORT), EDGE_KINDS.loop, "a line dragged from the input is already a way back");
  assert.equal(EDGE_KINDS.loop.hangs, false);
  assert.equal(EDGE_KINDS.loop.arrow, true, "the arrow of a flow edge");
  assert.deepEqual(EDGE_KINDS.loop.styles, EDGE_KINDS.flow.styles, "the three line styles of a flow edge");
  assert.equal(EDGE_KINDS.loop.levelsPorts, false);
  assert.equal(EDGE_KINDS.loop.flowDecoration, "count");
  assert.equal(EDGE_KINDS.loop.cssName({ source_port: "pass" }), "loop");
});

test("the way back is the only kind that is named on its line (the editor writes the label, the flow page its count in place of it)", () => {
  assert.ok(EDGE_KINDS.loop.label.length > 0);
  assert.equal(EDGE_KINDS.flow.label, null);
  assert.equal(EDGE_KINDS.attachment.label, null);
});

test("the way back leaves to the right, runs below both nodes and comes up into the bottom of the loop node, in every style", () => {
  const last = { x: 560, y: 100, width: 250, height: 84 }; // the last node of the branch, right of the loop node
  const loop = { x: 200, y: 100, width: 250, height: 84 };
  const from = { x: last.x + last.width, y: last.y + 42 };
  const to = { x: loop.x + loop.width / 2, y: loop.y + loop.height };
  const low = loop.y + loop.height + 28; // DETOUR below the lower of the two
  for (const style of LINE_STYLES) {
    const d = edgePath(from, to, last, loop, { style, kind: EDGE_KINDS.loop });
    assert.equal(d, backPath(from, to, last, loop, { style }), style);
    assert.notEqual(d, edgePath(from, to, last, loop, { style, kind: EDGE_KINDS.flow }), style);
    assert.ok(d.startsWith(`M ${from.x} ${from.y}`), style);
    assert.ok(d.endsWith(`L ${to.x} ${to.y}`), style);
    const ys = [...d.matchAll(/[LQ?]? ?(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)/g)].map((m) => Number(m[2]));
    assert.equal(Math.max(...ys), low, `${style}: the lowest point is DETOUR below the nodes`);
  }
  // the corners: sharp for straight (each corner's curve starts and ends on its own point), rounded for curved and elbow
  const corners = (style) => [...backPath(from, to, last, loop, { style }).matchAll(/L (\S+) (\S+) Q (\S+) (\S+) (\S+) (\S+)/g)].map((m) => m.slice(1).map(Number));
  assert.ok(corners("straight").every(([sx, sy, cx, cy, ex, ey]) => sx === cx && sy === cy && ex === cx && ey === cy), "straight has sharp corners");
  assert.ok(corners("curved").every(([sx, sy, cx, cy]) => sx !== cx || sy !== cy), "curved is rounded");
  assert.equal(corners("curved").length, 3, "out, down, along, up: three corners");
});

test("while the way back is dragged (no second box yet) it runs below the lower of its two points", () => {
  const from = { x: 700, y: 140 };
  const to = { x: 325, y: 184 };
  const d = backPath(from, to, null, null, { routed: false });
  assert.ok(d.includes(`${184 + 28}`), "DETOUR below the lower point");
});
