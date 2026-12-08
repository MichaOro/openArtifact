import test from "node:test";
import assert from "node:assert/strict";
import { MappingHistory } from "../../openartifact/static/js/editor/mapping-history.js";

// The history of the mapping changes (editor/mapping-history.js): patches `{nodeId, key, before, after}` that are undone and done again, each one only when the setting still
// holds what the patch expects. It knows nothing of the page: the values live in a fake store with the two calls the editor gives it.
function store(values) {
  const state = new Map(Object.entries(values)); // "node/key" -> value
  const writes = [];
  const refuse = new Set();
  return {
    state,
    writes,
    refuse,
    io: {
      read: (nodeId, key) => (state.has(`${nodeId}/${key}`) ? { found: true, value: state.get(`${nodeId}/${key}`) } : { found: false }),
      write: async (nodeId, key, value) => {
        if (refuse.has(`${nodeId}/${key}`)) return "refused here";
        writes.push([nodeId, key, value]);
        state.set(`${nodeId}/${key}`, value);
        return null;
      },
    },
  };
}
const patch = (nodeId, key, before, after) => ({ nodeId, key, before, after });
const entry = (label, ...patches) => ({ label, patches });

test("an empty history has nothing to undo or redo and says so", async () => {
  const history = new MappingHistory();
  const { io } = store({});
  assert.deepEqual([history.canUndo, history.canRedo], [false, false]);
  assert.equal((await history.undo(io)).status, "empty");
  assert.equal((await history.redo(io)).status, "empty");
});

test("undo writes the value before, redo writes the value after, each through the one write of the editor", async () => {
  const history = new MappingHistory();
  const { io, state, writes } = store({ "n/body": "b" });
  history.record(entry("Removed x", patch("n", "body", "a", "b")));
  assert.deepEqual([history.canUndo, history.canRedo, history.undoLabel], [true, false, "Removed x"]);
  const undone = await history.undo(io);
  assert.deepEqual([undone.status, undone.entry.label], ["done", "Removed x"]);
  assert.equal(state.get("n/body"), "a");
  assert.deepEqual([history.canUndo, history.canRedo, history.redoLabel], [false, true, "Removed x"]);
  assert.equal((await history.redo(io)).status, "done");
  assert.equal(state.get("n/body"), "b");
  assert.deepEqual(writes, [["n", "body", "a"], ["n", "body", "b"]], "one write per patch");
});

test("a new change clears what could be done again", async () => {
  const history = new MappingHistory();
  const { io } = store({ "n/body": "b" });
  history.record(entry("one", patch("n", "body", "a", "b")));
  await history.undo(io);
  assert.equal(history.canRedo, true);
  history.record(entry("two", patch("n", "body", "a", "c")));
  assert.equal(history.canRedo, false);
});

test("undo takes the newest change first and goes back step by step", async () => {
  const history = new MappingHistory();
  const { io, state } = store({ "n/body": "c" });
  history.record(entry("one", patch("n", "body", "a", "b")));
  history.record(entry("two", patch("n", "body", "b", "c")));
  await history.undo(io);
  assert.equal(state.get("n/body"), "b");
  await history.undo(io);
  assert.equal(state.get("n/body"), "a");
  assert.equal((await history.undo(io)).status, "empty");
});

test("a setting that no longer holds the value the patch expects is not written: the user is told, and the entry and the older ones are dropped", async () => {
  const history = new MappingHistory();
  const { io, state, writes } = store({ "n/body": "changed by hand" });
  history.record(entry("old", patch("n", "body", "x", "y")));
  history.record(entry("new", patch("n", "body", "a", "b")));
  const result = await history.undo(io);
  assert.deepEqual([result.status, result.reason], ["conflict", "changed"]);
  assert.equal(state.get("n/body"), "changed by hand");
  assert.deepEqual(writes, []);
  assert.deepEqual([history.canUndo, history.undoLabel], [false, undefined], "nothing older is applied on top of a state nobody knows");
});

test("a conflict on undo keeps what could be done again", async () => {
  const history = new MappingHistory();
  const { io, state } = store({ "n/body": "c" });
  history.record(entry("one", patch("n", "body", "a", "b")));
  history.record(entry("two", patch("n", "body", "b", "c")));
  await history.undo(io); // two is undone: b
  state.set("n/body", "edited");
  assert.equal((await history.undo(io)).status, "conflict");
  assert.deepEqual([history.canUndo, history.canRedo, history.redoLabel], [false, true, "two"]);
});

test("a conflict on redo keeps what could be undone", async () => {
  const history = new MappingHistory();
  const { io, state } = store({ "n/body": "b" });
  history.record(entry("one", patch("n", "body", "a", "b")));
  history.record(entry("two", patch("n", "body", "b", "c")));
  state.set("n/body", "c");
  await history.undo(io); // two is undone: b
  await history.undo(io); // one is undone: a
  await history.redo(io); // one is done again: b
  state.set("n/body", "edited");
  const redo = await history.redo(io);
  assert.deepEqual([redo.status, redo.reason], ["conflict", "changed"]);
  assert.deepEqual([history.canRedo, history.canUndo, history.undoLabel], [false, true, "one"]);
  assert.equal(state.get("n/body"), "edited");
});

test("a node that is gone is a conflict of its own kind and nothing is written", async () => {
  const history = new MappingHistory();
  const { io, writes } = store({});
  history.record(entry("gone", patch("n", "body", "a", "b")));
  const result = await history.undo(io);
  assert.deepEqual([result.status, result.reason], ["conflict", "gone"]);
  assert.deepEqual(writes, []);
});

test("values are compared by what they hold, not by the object: a list or an object of the same content is the same", async () => {
  const history = new MappingHistory();
  const { io, state } = store({ "n/outputs": [{ name: "a", value: "x", type: "text" }] });
  history.record(entry("out", patch("n", "outputs", [{ name: "a", value: "", type: "text" }], [{ type: "text", value: "x", name: "a" }])));
  assert.equal((await history.undo(io)).status, "done");
  assert.deepEqual(state.get("n/outputs"), [{ name: "a", value: "", type: "text" }]);
});

test("a refusal of the write leaves the entry where it was and tells why", async () => {
  const history = new MappingHistory();
  const { io, refuse, state } = store({ "n/body": "b" });
  history.record(entry("one", patch("n", "body", "a", "b")));
  refuse.add("n/body");
  const result = await history.undo(io);
  assert.deepEqual([result.status, result.message], ["refused", "refused here"]);
  assert.equal(state.get("n/body"), "b");
  assert.deepEqual([history.canUndo, history.canRedo], [true, false]);
  refuse.clear();
  assert.equal((await history.undo(io)).status, "done", "it can be tried again");
});

test("an entry of several patches is checked as a whole before anything is written, then written last patch first", async () => {
  const history = new MappingHistory();
  const { io, state, writes } = store({ "m/text": "after-m", "n/body": "after-n" });
  history.record(entry("move", patch("n", "body", "before-n", "after-n"), patch("m", "text", "before-m", "after-m")));
  state.set("n/body", "edited");
  assert.equal((await history.undo(io)).status, "conflict");
  assert.deepEqual(writes, [], "the second patch was fine, the first was not: nothing at all is written");
  const again = new MappingHistory();
  again.record(entry("move", patch("n", "body", "before-n", "after-n"), patch("m", "text", "before-m", "after-m")));
  state.set("n/body", "after-n");
  assert.equal((await again.undo(io)).status, "done");
  assert.deepEqual(writes, [["m", "text", "before-m"], ["n", "body", "before-n"]]);
  assert.equal((await again.redo(io)).status, "done");
  assert.deepEqual(writes.slice(2), [["n", "body", "after-n"], ["m", "text", "after-m"]], "redo goes first patch first");
});

test("when a later patch of an entry is refused, the patches that were written stay undone and can be done again, the rest can still be undone", async () => {
  const history = new MappingHistory();
  const { io, refuse, state } = store({ "m/text": "after-m", "n/body": "after-n" });
  history.record(entry("move", patch("n", "body", "before-n", "after-n"), patch("m", "text", "before-m", "after-m")));
  refuse.add("n/body");
  const result = await history.undo(io);
  assert.deepEqual([result.status, result.message], ["refused", "refused here"]);
  assert.equal(state.get("m/text"), "before-m");
  assert.equal(state.get("n/body"), "after-n");
  refuse.clear();
  assert.equal((await history.undo(io)).status, "done", "the rest of the entry is undone");
  assert.equal(state.get("n/body"), "before-n");
  assert.equal((await history.redo(io)).status, "done");
  assert.equal(state.get("n/body"), "after-n");
  assert.equal((await history.redo(io)).status, "done");
  assert.equal(state.get("m/text"), "after-m");
});

test("the depth is limited: the oldest change goes first", async () => {
  const history = new MappingHistory({ limit: 3 });
  const { io } = store({ "n/body": "4" });
  for (let at = 1; at <= 4; at += 1) history.record(entry(`step ${at}`, patch("n", "body", String(at - 1), String(at))));
  assert.equal(history.size, 3);
  const labels = [];
  for (let at = 0; at < 3; at += 1) labels.push((await history.undo(io)).entry.label);
  assert.deepEqual(labels, ["step 4", "step 3", "step 2"]);
  assert.equal(history.canUndo, false);
});

test("the default depth is fifty changes", () => {
  const history = new MappingHistory();
  for (let at = 0; at < 60; at += 1) history.record(entry(`step ${at}`, patch("n", "body", String(at), String(at + 1))));
  assert.equal(history.size, 50);
});

test("clear forgets everything", async () => {
  const history = new MappingHistory();
  const { io } = store({ "n/body": "b" });
  history.record(entry("one", patch("n", "body", "a", "b")));
  await history.undo(io);
  history.clear();
  assert.deepEqual([history.canUndo, history.canRedo, history.size], [false, false, 0]);
});

test("while one undo is being written a second is not started", async () => {
  const history = new MappingHistory();
  const { io, writes } = store({ "n/body": "b" });
  history.record(entry("one", patch("n", "body", "a", "b")));
  const slow = { ...io, write: async (...args) => (await Promise.resolve(), io.write(...args)) };
  const [first, second] = await Promise.all([history.undo(slow), history.undo(slow)]);
  assert.deepEqual([first.status, second.status].sort(), ["busy", "done"]);
  assert.equal(writes.length, 1);
});

test("what the editor stored after a write (a normal form) is what the next undo or redo expects", async () => {
  const history = new MappingHistory();
  const { state, writes } = store({ "n/body": "b" });
  const io = {
    read: (nodeId, key) => ({ found: true, value: state.get(`${nodeId}/${key}`) }),
    write: async (nodeId, key, value) => {
      writes.push(value);
      state.set(`${nodeId}/${key}`, `${value}!`); // the server answers with a normal form of its own
      return null;
    },
  };
  history.record(entry("one", patch("n", "body", "a", "b")));
  assert.equal((await history.undo(io)).status, "done");
  assert.equal(state.get("n/body"), "a!");
  assert.equal((await history.redo(io)).status, "done", "redo expects what the setting holds now, not what was sent");
  assert.equal(state.get("n/body"), "b!");
  assert.equal((await history.undo(io)).status, "done", "undo expects what the redo left");
});

// A move of a reference to another node is two patches, the new place first (ADR-163): redo writes them in that order, undo in the reverse, so that the reference is in at least one place
// at every moment, and when the second write of an undo is refused the reference stands at the old place again and at the new one still.
test("a move to another node: undo restores the old place first and then clears the new one, redo writes the new one first", async () => {
  const history = new MappingHistory();
  const { io, state, writes } = store({ "b/url": "u+ref", "a/body": "Say now" });
  history.record(entry("Moved", patch("b", "url", "u", "u+ref"), patch("a", "body", "Say ref now", "Say now")));
  assert.equal((await history.undo(io)).status, "done");
  assert.deepEqual(writes, [["a", "body", "Say ref now"], ["b", "url", "u"]]);
  writes.length = 0;
  assert.equal((await history.redo(io)).status, "done");
  assert.deepEqual(writes, [["b", "url", "u+ref"], ["a", "body", "Say now"]]);
  assert.deepEqual([state.get("b/url"), state.get("a/body")], ["u+ref", "Say now"]);
});

test("a move whose undo is refused at the second write keeps the reference at the old place and the new one, and what was written can be done again", async () => {
  const history = new MappingHistory();
  const { io, state, refuse } = store({ "b/url": "u+ref", "a/body": "Say now" });
  history.record(entry("Moved", patch("b", "url", "u", "u+ref"), patch("a", "body", "Say ref now", "Say now")));
  refuse.add("b/url");
  const undone = await history.undo(io);
  assert.deepEqual([undone.status, undone.message], ["refused", "refused here"]);
  assert.deepEqual([state.get("a/body"), state.get("b/url")], ["Say ref now", "u+ref"]);
  assert.deepEqual([history.canUndo, history.canRedo], [true, true], "the patch that is left can be undone, the one that was written can be done again");
});
