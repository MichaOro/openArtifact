/* The history of the assistant panel (assistant/history-model.js, card #274) and the id of the tab's conversation (chat-model.js). */
import assert from "node:assert/strict";
import { test } from "node:test";

const JS = "../../openartifact/static/js/";
const { PAGE_SIZE, anyRunning, canDelete, clearable, hasMore, mergePage, newestFirst, relativeTime, rowTitle, statusMark, toMillis } = await import(`${JS}assistant/history-model.js`);
const { SESSION_KEY, isGone, readSession, writeSession } = await import(`${JS}assistant/chat-model.js`);

const NOW = Date.parse("2026-12-01T12:00:00Z");
const row = (id, started, status = "done", title = `t-${id}`) => ({ id, title, status, started_at: started, ended_at: null, tokens_in: 0, tokens_out: 0 });
const ago = (seconds) => new Date(NOW - seconds * 1000).toISOString();

function memory(initial = {}) {
  const data = new Map(Object.entries(initial));
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)), removeItem: (k) => data.delete(k), data };
}

test("the conversations are newest first, equal times by id so the order does not flicker", () => {
  const items = [row("a", ago(300)), row("b", ago(10)), row("d", ago(60)), row("c", ago(60))];
  assert.deepEqual(newestFirst(items).map((i) => i.id), ["b", "d", "c", "a"]);
  assert.deepEqual(items.map((i) => i.id), ["a", "b", "d", "c"], "the input is not changed");
});

test("a further page is merged: nothing twice, a newer read of a row wins, the order stays newest first", () => {
  const first = [row("e", ago(10), "running"), row("d", ago(20))];
  const second = [row("d", ago(20), "done", "again"), row("c", ago(30)), row("b", ago(40))];
  const merged = mergePage(first, second);
  assert.deepEqual(merged.map((i) => i.id), ["e", "d", "c", "b"]);
  assert.equal(merged.find((i) => i.id === "d").title, "again");
  assert.deepEqual(mergePage([], []), []);
  assert.equal(mergePage(first, []).length, 2);
});

test("a full page may have a successor, a short one is the end", () => {
  assert.equal(PAGE_SIZE, 20);
  assert.equal(hasMore(new Array(20).fill(row("x", ago(1)))), true);
  assert.equal(hasMore(new Array(19).fill(row("x", ago(1)))), false);
  assert.equal(hasMore([], 5), false);
  assert.equal(hasMore(new Array(5).fill(1), 5), true);
});

test("the relative time at a fixed clock", () => {
  assert.deepEqual(relativeTime(ago(5), NOW), { unit: "now", count: 0 });
  assert.deepEqual(relativeTime(ago(59), NOW), { unit: "now", count: 0 });
  assert.deepEqual(relativeTime(ago(60), NOW), { unit: "minutes", count: 1 });
  assert.deepEqual(relativeTime(ago(59 * 60 + 59), NOW), { unit: "minutes", count: 59 });
  assert.deepEqual(relativeTime(ago(3600), NOW), { unit: "hours", count: 1 });
  assert.deepEqual(relativeTime(ago(23 * 3600), NOW), { unit: "hours", count: 23 });
  assert.deepEqual(relativeTime(ago(24 * 3600), NOW), { unit: "days", count: 1 });
  assert.deepEqual(relativeTime(ago(6 * 86400 + 3600), NOW), { unit: "days", count: 6 });
  assert.equal(relativeTime(ago(7 * 86400), NOW), null, "a week or more shows the date only");
  assert.deepEqual(relativeTime(ago(-3600), NOW), { unit: "now", count: 0 }, "a time ahead of this clock counts as now");
  assert.equal(relativeTime("not a date", NOW), null);
  assert.equal(relativeTime(null, NOW), null);
});

test("a time without a zone is UTC, as the server writes it (not the local time of the browser)", () => {
  assert.equal(toMillis("2026-12-01T11:00:00"), Date.parse("2026-12-01T11:00:00Z"));
  assert.equal(toMillis("2026-12-01 11:00:00.250000"), Date.parse("2026-12-01T11:00:00.250Z"));
  assert.equal(toMillis("2026-12-01T11:00:00+01:00"), Date.parse("2026-12-01T10:00:00Z"));
  assert.equal(toMillis("2026-12-01T11:00:00Z"), Date.parse("2026-12-01T11:00:00Z"));
  assert.deepEqual(relativeTime("2026-12-01T11:55:00", NOW), { unit: "minutes", count: 5 });
});

test("each of the five statuses has its mark; an unknown one is shown quietly", () => {
  const seen = new Set();
  for (const status of ["running", "done", "stopped", "failed", "limit"]) {
    const mark = statusMark(status);
    assert.equal(mark.key, status);
    assert.ok(mark.icon && mark.tone);
    seen.add(mark.icon);
  }
  assert.equal(seen.size, 5, "the icons differ, so the status is not told by colour alone");
  assert.equal(statusMark("future").key, "unknown");
  assert.equal(statusMark(undefined).key, "unknown");
});

test("only a finished conversation can be deleted", () => {
  assert.equal(canDelete(row("a", ago(1), "running")), false);
  for (const status of ["done", "stopped", "failed", "limit"]) assert.equal(canDelete(row("a", ago(1), status)), true);
  assert.equal(anyRunning([row("a", ago(1)), row("b", ago(2), "running")]), true);
  assert.equal(anyRunning([row("a", ago(1))]), false);
  assert.equal(anyRunning([]), false);
});

test("the title of a row is the server's cut message, a blank one the fallback", () => {
  assert.equal(rowTitle(row("a", ago(1), "done", "  Which pipelines?  "), "(no title)"), "Which pipelines?");
  assert.equal(rowTitle(row("a", ago(1), "done", "   "), "(no title)"), "(no title)");
  assert.equal(rowTitle({}, "(no title)"), "(no title)");
});

test("the tab's id: written, read back, removed; a duplicated tab starts from the same value", () => {
  assert.equal(SESSION_KEY, "oa.assistant.session");
  const storage = memory();
  assert.equal(readSession(storage), null);
  writeSession(storage, "abc");
  assert.equal(readSession(storage), "abc");
  // a duplicated tab gets a copy of the storage: it holds the same id (allowed, the conversation is continued there)
  const copy = memory(Object.fromEntries(storage.data));
  assert.equal(readSession(copy), "abc");
  writeSession(copy, null);
  assert.equal(readSession(copy), null);
  assert.equal(readSession(storage), "abc", "the other tab keeps its own");
  assert.equal(readSession(null), null);
  assert.equal(readSession({ getItem() { throw new Error("blocked"); } }), null);
  writeSession({ setItem() { throw new Error("full"); } }, "x"); // no error for a storage that refuses
});

test("only a 404 means the conversation is gone; a failing server or network does not drop the id", () => {
  assert.equal(isGone({ status: 404 }), true);
  assert.equal(isGone({ status: 500 }), false);
  assert.equal(isGone({ status: 409 }), false);
  assert.equal(isGone(new TypeError("network")), false);
  assert.equal(isGone(null), false);
});

test("the history leaves localStorage alone (it is for the dock position, card #277)", async () => {
  const { readFileSync } = await import("node:fs");
  for (const file of ["history.js", "history-model.js", "chat.js", "chat-model.js"]) {
    const source = readFileSync(new URL(`${JS}assistant/${file}`, import.meta.url), "utf8");
    assert.doesNotMatch(source, /localStorage/, file);
  }
});

test("clearing the history removes the finished conversations only: they are counted, a running one is not", () => {
  const items = [row("a", ago(1), "running"), row("b", ago(2)), row("c", ago(3), "failed"), row("d", ago(4), "stopped"), row("e", ago(5), "limit")];
  assert.deepEqual(clearable(items), { count: 4, keepsRunning: true });
  assert.deepEqual(clearable([row("a", ago(1))]), { count: 1, keepsRunning: false });
  assert.deepEqual(clearable([row("a", ago(1), "running")]), { count: 0, keepsRunning: true });
  assert.deepEqual(clearable([]), { count: 0, keepsRunning: false });
});
