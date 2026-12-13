import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ROW_TOLERANCE, STUB_LENGTH, STUB_THRESHOLD, cardDetailsOf, countsOf, focusOf, stubsOf, stubsWanted, tabOrder } from "../../openartifact/static/js/editor/mapping-focus-model.js";
import { mappingOf } from "../../openartifact/static/js/editor/mapping-lines-model.js";
import { validityOf } from "../../openartifact/static/js/editor/mapping-validity-model.js";
import { detailsSpotOf, lineLabelWithState } from "../../openartifact/static/js/editor/mapping-details.js";

// What selecting a card does in the Mapping tab (editor/mapping-focus-model.js): the counters, the lines of a card, the two lists of its details, the order of the lines for the keyboard and the stubs.
const ID = (n) => `00000000-0000-4000-8000-0000000000${String(n).padStart(2, "0")}`;
const [PLAN, FETCH, ASK, STORE, LONE] = [ID(1), ID(2), ID(3), ID(4), ID(5)];
const ref = (id, path) => `\${node:${id}.${path}}`;
const words = { nameOf: (node) => node.name, settingOf: (node, key) => ({ url: "URL", body: "Body", prompt: "Prompt" })[key] ?? key };
const KINDS = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));

/** Plan feeds Fetch (url: two references, so one line), Fetch feeds Ask (body) and Ask feeds Fetch back (url), Plan feeds Ask too; Store reads Ask in the place of a guard; Lone has no line. */
function graph(extra = {}) {
  return new Map([
    [PLAN, { id: PLAN, kind: "http", name: "Plan", config: {} }],
    [FETCH, { id: FETCH, kind: "http", name: "Fetch", config: { url: `${ref(PLAN, "data.items")} ${ref(PLAN, "data.tag")}`, body: ref(ASK, "data.verdict"), ...extra } }],
    [ASK, { id: ASK, kind: "http", name: "Ask", config: { body: `${ref(FETCH, "output")}`, url: ref(PLAN, "output") } }],
    [STORE, { id: STORE, kind: "http", name: "Store", config: {} }],
    [LONE, { id: LONE, kind: "http", name: "Lone", config: {} }],
  ]);
}
const guards = [{ id: "att-1", reader: STORE, guard: "Health", input_values: { history: ref(ASK, "data.log") } }];

const lineBetween = (model, from, to) => model.lines.find((line) => line.from === from && line.to === to);

test("a card's counters are the lines that come to it and leave it, one for each other card and direction, however many references the line holds", () => {
  const nodes = graph();
  const { lines } = mappingOf(nodes, guards);
  assert.equal(lines.length, 5); // Plan>Fetch (two references), Ask>Fetch, Fetch>Ask, Plan>Ask, Ask>Store (the guard's place)
  const counts = countsOf(lines);
  assert.deepEqual(counts.get(PLAN), { gets: 0, gives: 2 });
  assert.deepEqual(counts.get(FETCH), { gets: 2, gives: 1 }); // from Plan and from Ask; to Ask. The two references from Plan are one line
  assert.deepEqual(counts.get(ASK), { gets: 2, gives: 2 }); // from Fetch and Plan; to Fetch and Store (a pair in both directions is two lines)
  assert.deepEqual(counts.get(STORE), { gets: 1, gives: 0 });
});

test("a card that is on no line has no counts at all, and the sum of what is got is the sum of what is given", () => {
  const counts = countsOf(mappingOf(graph(), guards).lines);
  assert.equal(counts.has(LONE), false);
  const total = (key) => [...counts.values()].reduce((sum, each) => sum + each[key], 0);
  assert.equal(total("gets"), total("gives"));
  assert.deepEqual([...countsOf([]).entries()], []);
  assert.deepEqual([...countsOf(undefined).entries()], []);
});

test("a line that is listed twice, and a line from a card to itself, are counted once and not at all", () => {
  const line = { id: "a>b", from: "a", to: "b" };
  assert.deepEqual(countsOf([line, { ...line }, { id: "c>c", from: "c", to: "c" }, null]).get("b"), { gets: 1, gives: 0 });
  assert.equal(countsOf([{ id: "c>c", from: "c", to: "c" }]).has("c"), false);
});

test("the lines of a card are those that end at it (it gets) and those that start at it (it gives), with the cards at their other ends", () => {
  const { lines } = mappingOf(graph(), guards);
  const focus = focusOf(lines, ASK);
  assert.deepEqual(focus.gets.map((line) => line.from).sort(), [FETCH, PLAN].sort());
  assert.deepEqual(focus.gives.map((line) => line.to).sort(), [FETCH, STORE].sort());
  assert.equal(focus.lineIds.size, 4);
  assert.equal(focus.lineIds.has(lineBetween({ lines }, PLAN, FETCH).id), false, "a line that does not touch the card is not its own");
  assert.deepEqual([...focus.ends].sort(), [FETCH, PLAN, STORE].sort()); // Fetch is at both a line that comes and one that leaves: once
  const none = focusOf(lines, LONE);
  assert.deepEqual([none.gets, none.gives, none.lineIds.size, none.ends.size], [[], [], 0, 0]);
});

test("the stubs are for a graph of more than eight lines, and only then", () => {
  assert.equal(STUB_THRESHOLD, 8);
  assert.equal(stubsWanted(8), false);
  assert.equal(stubsWanted(9), true);
  assert.equal(stubsWanted(0), false);
  assert.equal(stubsWanted(Number.NaN), false);
  assert.equal(stubsWanted(undefined), false);
});

test("a path reduced to its stubs keeps the first and the last 34 units of it and nothing between", () => {
  const points = Array.from({ length: 101 }, (_, i) => ({ x: i * 2, y: 10 })); // a straight path of 200 units, a point every 2 units
  const d = stubsOf(points);
  assert.equal(d, "M 0 10 L 2 10 L 4 10 L 6 10 L 8 10 L 10 10 L 12 10 L 14 10 L 16 10 L 18 10 L 20 10 L 22 10 L 24 10 L 26 10 L 28 10 L 30 10 L 32 10 L 34 10 M 166 10 L 168 10 L 170 10 L 172 10 L 174 10 L 176 10 L 178 10 L 180 10 L 182 10 L 184 10 L 186 10 L 188 10 L 190 10 L 192 10 L 194 10 L 196 10 L 198 10 L 200 10");
  assert.equal(STUB_LENGTH, 34);
  // an end that falls between two points is cut there
  const odd = stubsOf(Array.from({ length: 41 }, (_, i) => ({ x: i * 5, y: 0 })), 33).split(" M ");
  assert.match(odd[0], /L 33 0$/);
  assert.match(odd[1], /^167 0 /);
  assert.ok(!d.includes("NaN") && !odd.join().includes("NaN"));
});

test("a curve is reduced along its length, not by its points", () => {
  const points = [];
  for (let i = 0; i <= 150; i += 1) points.push({ x: i * 2, y: Math.sin(i / 20) * 30 });
  const pieces = stubsOf(points, 40).split(" M ").map((piece) => piece.replace(/^M /, "").split(" L ").map((p) => p.split(" ").map(Number)));
  const length = (piece) => piece.slice(1).reduce((sum, p, i) => sum + Math.hypot(p[0] - piece[i][0], p[1] - piece[i][1]), 0);
  assert.equal(pieces.length, 2);
  for (const piece of pieces) assert.ok(Math.abs(length(piece) - 40) < 0.5, `a stub of ${length(piece)}`);
});

test("a path that is not much longer than the two stubs, and a path that is not a path, are left as they are", () => {
  assert.equal(stubsOf(Array.from({ length: 41 }, (_, i) => ({ x: i * 2, y: 0 }))), null); // 80 units: the stubs of 34 would nearly meet
  assert.equal(stubsOf([{ x: 0, y: 0 }]), null);
  assert.equal(stubsOf([]), null);
  assert.equal(stubsOf(undefined), null);
  assert.equal(stubsOf([{ x: 0, y: 0 }, { x: Number.NaN, y: 1 }]), null);
});

const box = (x, y) => ({ x, y, width: 250, height: 84 });

test("the keyboard reaches the lines by where the card each comes from lies: a row from the left, the rows from the top down, and within a card by where the line starts", () => {
  const boxes = { a: box(24, 96), b: box(416, 100), c: box(800, 96), d: box(24, 250), e: box(416, 250) };
  const lines = [
    { id: "e>a", from: "e" },
    { id: "d>b", from: "d" },
    { id: "c>a", from: "c" },
    { id: "b>c.2", from: "b" },
    { id: "a>b", from: "a" },
    { id: "b>c.1", from: "b" },
  ];
  const start = { "b>c.1": { x: 666, y: 120 }, "b>c.2": { x: 666, y: 150 } };
  const order = tabOrder(lines, { boxOf: (id) => boxes[id], startOf: (line) => start[line.id] }).map((line) => line.id);
  // the top row: a (x 24), b (its top 4 units lower is the same row), c; then the second row: d, e. The two lines of b by their starts.
  assert.deepEqual(order, ["a>b", "b>c.1", "b>c.2", "c>a", "d>b", "e>a"]);
});

test("the order does not depend on the order the lines come in, nor on the order of the settings they were made in", () => {
  const boxes = { a: box(24, 96), b: box(416, 96), c: box(800, 96), d: box(24, 250) };
  const lines = [{ id: "d>a", from: "d" }, { id: "c>a", from: "c" }, { id: "a>b", from: "a" }, { id: "b>c", from: "b" }];
  const first = tabOrder(lines, { boxOf: (id) => boxes[id] }).map((line) => line.id);
  const second = tabOrder([...lines].reverse(), { boxOf: (id) => boxes[id] }).map((line) => line.id);
  assert.deepEqual(first, ["a>b", "b>c", "c>a", "d>a"]);
  assert.deepEqual(second, first);
});

test("cards whose tops are further apart than the tolerance are in different rows, however far to the left they are", () => {
  const boxes = { left: box(0, 100 + ROW_TOLERANCE + 1), right: box(500, 100) };
  const lines = [{ id: "l", from: "left" }, { id: "r", from: "right" }];
  assert.deepEqual(tabOrder(lines, { boxOf: (id) => boxes[id] }).map((line) => line.id), ["r", "l"]);
  const level = { left: box(0, 100 + ROW_TOLERANCE), right: box(500, 100) };
  assert.deepEqual(tabOrder(lines, { boxOf: (id) => level[id] }).map((line) => line.id), ["l", "r"]);
});

test("a line whose card has no place comes last in the order it came, and nothing is lost", () => {
  const boxes = { a: box(24, 96) };
  const lines = [{ id: "x>1", from: "x" }, { id: "a>b", from: "a" }, { id: "y>1", from: "y" }];
  assert.deepEqual(tabOrder(lines, { boxOf: (id) => boxes[id] }).map((line) => line.id), ["a>b", "x>1", "y>1"]);
  assert.deepEqual(tabOrder([], { boxOf: () => null }), []);
  assert.deepEqual(tabOrder(undefined, { boxOf: () => null }), []);
  assert.deepEqual(tabOrder([{ id: "n", from: "n" }], { boxOf: () => ({ x: Number.NaN, y: 0 }) }).map((line) => line.id), ["n"]);
});

// ── the lists of the details ──

function validity(nodes, model, found = {}) {
  return validityOf(nodes, model, { kinds: (k) => KINDS.get(k), listed: () => false, valueType: () => undefined, ...found });
}

test("the details of a card are its name and two groups, the lines that come to it and those that leave it, a row for each line with the other card, what is on it and where it sits", () => {
  const nodes = graph();
  const model = mappingOf(nodes, guards);
  const details = cardDetailsOf(ASK, model.lines, nodes, words);
  assert.equal(details.id, `card:${ASK}`);
  assert.equal(details.title, "Ask");
  assert.deepEqual(details.counts, { gets: 2, gives: 2 });
  assert.deepEqual(details.groups.map((group) => group.key), ["gets", "gives"]);
  const [gets, gives] = details.groups.map((group) => group.rows.map((row) => [row.other, row.label, row.places.map((place) => place.label), row.references]));
  // it gets from Fetch (the output, read in Ask's Body) and from Plan (read in its URL); sorted by the name of the other card
  assert.deepEqual(gets, [["Fetch", "output", ["Body"], 1], ["Plan", "output", ["URL"], 1]]);
  // it gives to Fetch (the verdict, read in Fetch's Body) and to Store (a guard's place)
  assert.deepEqual(gives.map((row) => row.slice(0, 2)), [["Fetch", "verdict"], ["Store", "log"]]);
});

test("two references of one pair are one row, with where each of them sits, once for each place", () => {
  const nodes = graph();
  const model = mappingOf(nodes, guards);
  const details = cardDetailsOf(FETCH, model.lines, nodes, words);
  const row = details.groups.find((group) => group.key === "gets").rows.find((each) => each.other === "Plan");
  assert.equal(row.label, "items, tag");
  assert.equal(row.references, 2);
  assert.deepEqual(row.places, [{ label: "URL", guard: false }]); // both sit in the URL: said once
  assert.equal(details.groups.find((group) => group.key === "gets").rows.length, 2); // Plan and Ask: two lines, not three references
});

test("a reference in the place of a guard is named as the details of a line name it, and marked for its shield", () => {
  const nodes = graph();
  const model = mappingOf(nodes, guards);
  const details = cardDetailsOf(STORE, model.lines, nodes, words);
  assert.deepEqual(details.groups.map((group) => group.key), ["gets"]); // Store gives nothing: its group is not there
  const [row] = details.groups[0].rows;
  assert.equal(row.other, "Ask");
  assert.deepEqual(row.places, [{ label: "guard “Health”, input history", guard: true }]);
  // a line whose references sit in a setting and in a guard's place has both, in the order of the line's references
  const both = cardDetailsOf(STORE, mappingOf(new Map([...nodes, [STORE, { id: STORE, kind: "http", name: "Store", config: { body: ref(ASK, "output") } }]]), guards).lines, new Map([...nodes, [STORE, { id: STORE, kind: "http", name: "Store", config: { body: ref(ASK, "output") } }]]), words);
  assert.deepEqual(both.groups[0].rows[0].places, [{ label: "Body", guard: false }, { label: "guard “Health”, input history", guard: true }]);
});

test("a line that does not fit says so on its row, and the row's name for a screen reader is the line's own", () => {
  // Plan is an agent that has an answer format without the field the reference reads
  const nodes = new Map([
    [PLAN, { id: PLAN, kind: "agent", name: "Plan", config: { agent_id: "a1" } }],
    [FETCH, { id: FETCH, kind: "http", name: "Fetch", config: { url: ref(PLAN, "data.removed") } }],
  ]);
  const model = mappingOf(nodes);
  const judged = validity(nodes, model, { format: (n) => (n.id === PLAN ? [{ name: "verdict", type: "text" }] : null) });
  const details = cardDetailsOf(FETCH, model.lines, nodes, words, (id) => judged.lines.get(id));
  const [row] = details.groups[0].rows;
  assert.deepEqual([row.state, row.stateLabel], ["unfit", "Does not fit"]);
  assert.equal(row.name, lineLabelWithState(model.lines[0], nodes, words.nameOf, judged.lines.get(model.lines[0].id)));
  assert.match(row.name, /^Mapping from Plan to Fetch: removed, 1 reference\. Press Enter to show where it sits\. 1 reference does not fit\.$/);
  // the same card seen from the other side: the same row, the same state
  const other = cardDetailsOf(PLAN, model.lines, nodes, words, (id) => judged.lines.get(id));
  assert.deepEqual([other.groups[0].key, other.groups[0].rows[0].state, other.groups[0].rows[0].other], ["gives", "unfit", "Fetch"]);
  // without verdicts a row is fine
  assert.equal(cardDetailsOf(FETCH, model.lines, nodes, words).groups[0].rows[0].state, "ok");
});

test("a type conflict is a warning on its row, with the words of the details of a line", () => {
  const nodes = new Map([
    [PLAN, { id: PLAN, kind: "http", name: "Plan", config: {} }],
    [FETCH, { id: FETCH, kind: "http", name: "Fetch", config: { url: ref(PLAN, "data.n") } }],
  ]);
  const model = mappingOf(nodes);
  const judged = { lines: new Map([[model.lines[0].id, { state: "warning", verdicts: [{ state: "warning", code: "type_conflict", valueType: "list", placeType: "number" }] }]]) };
  const [row] = cardDetailsOf(FETCH, model.lines, nodes, words, (id) => judged.lines.get(id)).groups[0].rows;
  assert.deepEqual([row.state, row.stateLabel], ["warning", "Check the type"]);
});

test("a card with no line has no group, and no id is ever shown", () => {
  const nodes = graph();
  const model = mappingOf(nodes, guards);
  const lone = cardDetailsOf(LONE, model.lines, nodes, words);
  assert.deepEqual([lone.title, lone.groups, lone.counts], ["Lone", [], { gets: 0, gives: 0 }]);
  const text = JSON.stringify(cardDetailsOf(ASK, model.lines, nodes, words).groups.map((group) => group.rows.map(({ lineId, ...row }) => row)));
  assert.doesNotMatch(text, /00000000-0000-4000/);
  // a card the graph does not have: an empty name, no throw
  assert.deepEqual(cardDetailsOf("nobody", model.lines, nodes, words), { id: "card:nobody", title: "", counts: { gets: 0, gives: 0 }, groups: [] });
});

test("the rows of a group are in the order of the names of the other cards, whatever order the lines were made in", () => {
  const [z, m, a, r] = [ID(11), ID(12), ID(13), ID(14)];
  const nodes = new Map([
    [z, { id: z, name: "Zed", config: {} }],
    [m, { id: m, name: "Mid", config: {} }],
    [a, { id: a, name: "Abe", config: {} }],
    [r, { id: r, name: "Reader", config: { url: `${ref(z, "output")} ${ref(a, "output")} ${ref(m, "output")}` } }],
  ]);
  const { lines } = mappingOf(nodes);
  assert.equal(lines.length, 3);
  assert.deepEqual(cardDetailsOf(r, lines, nodes, words).groups[0].rows.map((row) => row.other), ["Abe", "Mid", "Zed"]);
  assert.deepEqual(cardDetailsOf(r, [...lines].reverse(), nodes, words).groups[0].rows.map((row) => row.other), ["Abe", "Mid", "Zed"]);
});

// ── where the details of a card stand (detailsSpotOf, mapping-details.js)

const rect = (left, top, width, height, weight) => ({ left, top, right: left + width, bottom: top + height, ...(weight ? { weight } : {}) });
const covers = (spot, panel, other) => Math.min(spot.x + panel.width, other.right) > Math.max(spot.x, other.left) && Math.min(spot.y + panel.height, other.bottom) > Math.max(spot.y, other.top);

test("the details stand to the right of the card, 12 pixels from it and level with its top, where nothing is in the way", () => {
  const card = rect(100, 200, 150, 60);
  assert.deepEqual(detailsSpotOf(card, [], { width: 240, height: 300 }, { width: 1200, height: 800 }), { x: 262, y: 200 });
});

test("with no room on the right they stand to its left", () => {
  const card = rect(900, 200, 150, 60);
  assert.deepEqual(detailsSpotOf(card, [], { width: 240, height: 300 }, { width: 1100, height: 800 }), { x: 648, y: 200 });
});

test("where every place covers something the cheaper cover wins: a card at an end of a line counts four times as much as another", () => {
  // the whole width of the view is cards, plain ones on one side of the selected card and framed ones on the other: beside the card, the panel covers a whole side of them
  const card = rect(440, 4, 120, 300);
  const panel = { width: 240, height: 300 };
  const view = { width: 1000, height: 308 };
  assert.deepEqual(detailsSpotOf(card, [rect(0, 4, 440, 300, 1), rect(560, 4, 440, 300, 4)], panel, view), { x: 188, y: 4 }); // on the plain ones, to the left
  assert.deepEqual(detailsSpotOf(card, [rect(0, 4, 440, 300, 4), rect(560, 4, 440, 300, 1)], panel, view), { x: 572, y: 4 }); // on the plain ones, to the right
});

test("with cards on both sides it goes to a free place of the view, the nearest one to the card, and never onto the selected card while another place exists", () => {
  const card = rect(500, 300, 150, 60);
  const panel = { width: 240, height: 200 };
  const view = { width: 1200, height: 800 };
  const avoid = [rect(662, 280, 200, 100, 4), rect(248, 280, 240, 100, 4)];
  const spot = detailsSpotOf(card, avoid, panel, view);
  for (const other of [card, ...avoid]) assert.equal(covers(spot, panel, other), false, JSON.stringify([spot, other]));
  const distance = (at) => Math.hypot(at.x + 120 - 575, at.y + 100 - 330);
  assert.ok(distance(spot) < distance({ x: 956, y: 4 }), "nearer than the corner of the view");
});

test("a free place that a grid of places would step over is found: just clear of another card, at the edge of the view", () => {
  // a band of cards along the top of the view, a card just to the right of the selected one: the only free places lie under the band, where the panel touches the bottom of the view
  const card = rect(40, 100, 100, 60);
  const panel = { width: 200, height: 330 };
  const view = { width: 1000, height: 400 };
  const avoid = [rect(0, 4, 1000, 58, 1), rect(152, 100, 60, 200, 1)];
  const spot = detailsSpotOf(card, avoid, panel, view);
  for (const other of [card, ...avoid]) assert.equal(covers(spot, panel, other), false, JSON.stringify([spot, other]));
  assert.equal(spot.y, 66);
  assert.equal(spot.x, 224); // the nearest of them: just right of the card that stands beside the selected one
});

test("the details keep clear of the lines of the card: a place that would hide a sample of one of them is given up for a free one", () => {
  const card = rect(400, 300, 100, 60);
  const panel = { width: 200, height: 200 };
  const view = { width: 1200, height: 800 };
  assert.deepEqual(detailsSpotOf(card, [], panel, view), { x: 512, y: 300 }); // nothing in the way: to the right
  assert.deepEqual(detailsSpotOf(card, [], panel, view, { marks: [{ x: 600, y: 350 }] }), { x: 188, y: 300 }); // a line runs there: to the left
  const both = [{ x: 600, y: 350 }, { x: 300, y: 350 }, { x: 450, y: 450 }, { x: 450, y: 220 }]; // a line on each side, under and over the card
  const spot = detailsSpotOf(card, [], panel, view, { marks: both });
  for (const mark of both) assert.equal(mark.x > spot.x && mark.x < spot.x + 200 && mark.y > spot.y && mark.y < spot.y + 200, false, JSON.stringify([spot, mark]));
});

test("the details stay inside the view, also for a card at its edge or a view smaller than the panel", () => {
  const panel = { width: 240, height: 300 };
  for (const card of [rect(0, 0, 100, 50), rect(1100, 750, 100, 50), rect(560, 770, 100, 50)]) {
    const spot = detailsSpotOf(card, [], panel, { width: 1200, height: 800 });
    assert.ok(spot.x >= 4 && spot.y >= 4 && spot.x + panel.width <= 1196 && spot.y + panel.height <= 796, JSON.stringify([card, spot]));
  }
  const tiny = detailsSpotOf(rect(10, 10, 50, 30), [], panel, { width: 200, height: 200 });
  assert.deepEqual(tiny, { x: 4, y: 4 });
});
