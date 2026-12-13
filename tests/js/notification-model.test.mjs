/* The notifications of the page without the DOM: what an event becomes (its text in the page's language, its link), the numbers the
 * personal settings give, and the stack that decides what stands, for how long and what is only counted ("+N more"). Time is passed in
 * (milliseconds), so nothing here waits. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { loadI18n, plural, t } = await import("../../openartifact/static/js/i18n.js");
const model = await import("../../openartifact/static/js/components/notification-model.js");
const { DEFAULT_MAX_VISIBLE, DEFAULT_SECONDS, FADE_MS, MAX_HELD, MISSED_SHOWN, NotificationStack, fromEvent, historyLink, iconOf, leaveDelay, missedView, safeLink, settingsOf, textOf } = model;

const english = JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/en.json", import.meta.url), "utf8"));
const german = { ...english, ...JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/de.json", import.meta.url), "utf8")) };
const inEnglish = () => loadI18n({ lang: "en", messages: english });
const inGerman = () => loadI18n({ lang: "de", messages: german });

const note = (type, text = type, extra = {}) => ({ type, text, link: null, ...extra });
const stack = (settings = settingsOf(null)) => new NotificationStack(settings);

test("the defaults are 5 seconds for success and info, 8 for warning and error, and 4 boxes", () => {
  assert.deepEqual(DEFAULT_SECONDS, { success: 5, info: 5, warning: 8, error: 8 });
  assert.equal(DEFAULT_MAX_VISIBLE, 4);
  assert.deepEqual(settingsOf(null), { seconds: DEFAULT_SECONDS, maxVisible: 4 });
});

test("the personal settings give the numbers, an empty or impossible one gives the default", () => {
  const got = settingsOf({ notification_duration_success: 20, notification_duration_info: null, notification_duration_warning: 1, notification_duration_error: 61, notification_max_visible: 2 });
  assert.deepEqual(got, { seconds: { success: 20, info: 5, warning: 8, error: 8 }, maxVisible: 2 });
  assert.equal(settingsOf({ notification_max_visible: 11 }).maxVisible, 4);
  assert.equal(settingsOf({ notification_max_visible: "3" }).maxVisible, 4, "a number only");
  assert.equal(settingsOf({ notification_duration_error: 2.5 }).seconds.error, 8, "whole seconds only");
});

test("a link is a path of the application and nothing else", () => {
  for (const good of ["/executions", "/", "/pipelines/a-b?x=1#y"]) assert.equal(safeLink(good), good);
  for (const bad of ["//evil.example", "http://evil.example", "https://x", "javascript:alert(1)", "data:x", "executions", "/a b", "/\\evil", "", null, undefined, 3, "/a\nb"]) assert.equal(safeLink(bad), null, String(bad));
});

test("the text of an ending is built from kind and params in the page's language, the event's text is the fallback", () => {
  const event = { type: "error", kind: "execution.failed", params: { number: 55 }, text: "Execution #55 failed", link: "/executions" };
  inEnglish();
  assert.equal(textOf(event, t), "Execution #55 failed");
  assert.equal(textOf({ ...event, kind: "execution.done" }, t), "Execution #55 successful");
  assert.equal(textOf({ ...event, kind: "execution.stopped" }, t), "Execution #55 stopped");
  inGerman();
  assert.equal(textOf(event, t), "Ausführung #55 fehlgeschlagen");
  assert.equal(textOf({ ...event, kind: "execution.done" }, t), "Ausführung #55 erfolgreich");
  assert.equal(textOf({ ...event, kind: "execution.stopped" }, t), "Ausführung #55 gestoppt");
  // a kind this page does not know, a message sent freely and an event without a kind show the text of the event
  assert.equal(textOf({ ...event, kind: "something.new" }, t), "Execution #55 failed");
  assert.equal(textOf({ type: "info", kind: "message", params: {}, text: "Backup finished" }, t), "Backup finished");
  assert.equal(textOf({ type: "info", text: "No kind" }, t), "No kind");
  inEnglish();
});

test("an event becomes a box with a type, a text and a safe link, or nothing", () => {
  inEnglish();
  assert.deepEqual(fromEvent({ type: "success", kind: "message", params: {}, text: "Done", link: "/executions" }, t), { type: "success", text: "Done", link: "/executions" });
  assert.equal(fromEvent({ type: "success", text: "Done", link: "https://evil.example" }, t).link, null, "a link outside the application is dropped, the box stays");
  assert.equal(fromEvent({ type: "loud", text: "x" }, t), null, "a type that does not exist");
  assert.equal(fromEvent({ type: "info", text: "   " }, t), null, "no text");
  assert.equal(fromEvent({ type: "info" }, t), null);
  assert.equal(fromEvent(null, t), null);
  assert.equal(fromEvent({ type: "info", text: "x".repeat(500) }, t).text.length, 200, "cut as the server cuts");
  assert.equal(fromEvent({ type: "info", text: "<b>x</b>" }, t).text, "<b>x</b>", "text stays text; the page shows it with textContent");
});

test("every type has its own symbol", () => {
  const icons = ["error", "success", "warning", "info"].map(iconOf);
  assert.equal(new Set(icons).size, 4, "a colour is never the only sign");
});

test("a box stands for the time of its type and then goes", () => {
  const s = stack();
  for (const [type, seconds] of Object.entries(DEFAULT_SECONDS)) {
    const only = stack();
    only.add(note(type), 1000);
    assert.equal(only.visible().length, 1);
    assert.deepEqual(only.tick(1000 + seconds * 1000 - 1), []);
    assert.equal(only.visible().length, 1, `${type} is still there just before ${seconds} s`);
    assert.equal(only.tick(1000 + seconds * 1000).length, 1);
    assert.equal(only.visible().length, 0);
  }
  assert.equal(s.nextExpiry(), null, "nothing stands, nothing to wait for");
});

test("the next expiry is the earliest of the boxes that stand and are not paused", () => {
  const s = stack();
  const a = s.add(note("error"), 0);
  s.add(note("success"), 1000);
  assert.equal(s.nextExpiry(), 6000);
  s.pause(a, 2000);
  assert.equal(s.nextExpiry(), 6000, "a paused box has no expiry");
});

test("more boxes than the limit are counted as +N more, the oldest stand first, and the next one comes in as one leaves", () => {
  const s = stack({ seconds: DEFAULT_SECONDS, maxVisible: 4 });
  const ids = [1, 2, 3, 4, 5, 6].map((n) => s.add(note("info", `n${n}`), n * 100));
  assert.deepEqual(s.visible().map((box) => box.text), ["n1", "n2", "n3", "n4"]);
  assert.equal(s.more(), 2);
  s.close(ids[0], 700);
  assert.deepEqual(s.visible().map((box) => box.text), ["n2", "n3", "n4", "n5"], "the fifth comes in");
  assert.equal(s.more(), 1);
  s.tick(5200); // n2 has stood its 5 s; n6 comes in at this moment
  assert.deepEqual(s.visible().map((box) => box.text), ["n3", "n4", "n5", "n6"]);
  assert.equal(s.more(), 0);
});

test("a box that waited shows for its full time from the moment it appears", () => {
  const s = stack({ seconds: DEFAULT_SECONDS, maxVisible: 1 });
  s.add(note("info", "first"), 0);
  s.add(note("info", "second"), 100);
  assert.equal(s.more(), 1);
  s.tick(5000); // the first goes, the second appears at 5000
  assert.deepEqual(s.visible().map((box) => box.text), ["second"]);
  assert.equal(s.nextExpiry(), 10000);
  assert.equal(s.more(), 0);
});

test("the limit can be lowered and raised; boxes that already stand are not taken back", () => {
  const s = stack({ seconds: DEFAULT_SECONDS, maxVisible: 3 });
  for (const n of [1, 2, 3, 4]) s.add(note("info", `n${n}`), 0);
  assert.equal(s.more(), 1);
  s.setSettings({ seconds: DEFAULT_SECONDS, maxVisible: 1 }, 10);
  assert.equal(s.visible().length, 3, "the three that stand stay");
  assert.equal(s.more(), 1);
  s.setSettings({ seconds: DEFAULT_SECONDS, maxVisible: 4 }, 20);
  assert.equal(s.visible().length, 4, "room again: the waiting one appears");
  assert.equal(s.more(), 0);
});

test("new durations apply to the boxes that appear after the change", () => {
  const s = stack();
  s.add(note("success"), 0);
  s.setSettings({ seconds: { ...DEFAULT_SECONDS, success: 2 }, maxVisible: 4 }, 100);
  assert.equal(s.nextExpiry(), 5000, "the box that stands keeps its time");
  s.add(note("success"), 200);
  assert.equal(s.nextExpiry(), 2200, "the new box has the new time");
});

test("pausing keeps the time that is left and resuming goes on from there", () => {
  const s = stack();
  const id = s.add(note("success"), 0); // 5 s
  s.pause(id, 3000); // 2 s left
  assert.deepEqual(s.tick(60000), [], "a paused box does not expire");
  assert.equal(s.visible().length, 1);
  assert.equal(s.visible()[0].paused, true);
  s.resume(id, 60000);
  assert.equal(s.nextExpiry(), 62000);
  assert.equal(s.tick(61999).length, 0);
  assert.equal(s.tick(62000).length, 1);
});

test("pausing twice and resuming a box that is not paused change nothing", () => {
  const s = stack();
  const id = s.add(note("success"), 0);
  s.pause(id, 1000);
  s.pause(id, 4000);
  s.resume(id, 5000);
  s.resume(id, 5500);
  assert.equal(s.nextExpiry(), 9000, "4 s were left at the first pause");
  assert.equal(s.pause("unknown", 1), false);
});

test("closing removes a box that stands or waits and says whether there was one", () => {
  const s = stack({ seconds: DEFAULT_SECONDS, maxVisible: 1 });
  const first = s.add(note("info", "first"), 0);
  const second = s.add(note("info", "second"), 0);
  assert.equal(s.close(second), true, "one that waits can be closed too");
  assert.equal(s.more(), 0);
  assert.equal(s.close(second), false);
  assert.equal(s.close(first, 10), true);
  assert.deepEqual(s.visible(), []);
});

test("closing a box lets the next one in, with its own full time", () => {
  const s = stack({ seconds: DEFAULT_SECONDS, maxVisible: 1 });
  const first = s.add(note("error", "e"), 0);
  s.add(note("info", "i"), 0);
  s.close(first, 3000);
  assert.deepEqual(s.visible().map((box) => box.text), ["i"]);
  assert.equal(s.nextExpiry(), 8000);
});

test("the stack never holds more than a hundred; the oldest that wait are let go first", () => {
  assert.equal(MAX_HELD, 100);
  const s = stack({ seconds: DEFAULT_SECONDS, maxVisible: 2 });
  for (let n = 1; n <= 150; n += 1) s.add(note("info", `n${n}`), 0);
  assert.deepEqual(s.visible().map((box) => box.text), ["n1", "n2"], "what stands is never taken away");
  assert.equal(s.more(), 98);
  s.close(s.visible()[0].id, 1);
  assert.equal(s.visible()[1].text, "n53", "the oldest 50 that waited were let go");
});

test("a box has an id, its type, text and link, and whether it is paused", () => {
  const s = stack();
  const id = s.add(note("warning", "Look", { link: "/executions" }), 0);
  assert.deepEqual(s.visible()[0], { id, type: "warning", text: "Look", link: "/executions", paused: false });
});

test("with reduced motion a box leaves at once, otherwise it fades for a moment", () => {
  assert.equal(leaveDelay(true), 0);
  assert.equal(leaveDelay(false), FADE_MS);
  assert.ok(FADE_MS > 0 && FADE_MS <= 500);
});

// ── the notifications of a watched card and the overview of the missed ones (ADR-149) ──

const KINDS = ["lane", "lane_unnamed", "state", "state_unnamed", "title", "description", "labels", "parent", "comment", "field", "archived", "unarchived", "pinned", "unpinned", "guard"];

test("every kind of a watched card has its text in both languages, built from the number (and the lane or state)", () => {
  for (const kind of KINDS) {
    inEnglish();
    const english_text = textOf({ kind: `card.${kind}`, params: { number: 55, to: "Review" }, text: "fallback" }, t);
    assert.notEqual(english_text, "fallback", kind);
    assert.ok(english_text.includes("#55"), `${kind}: ${english_text}`);
    inGerman();
    const german_text = textOf({ kind: `card.${kind}`, params: { number: 55, to: "Review" }, text: "fallback" }, t);
    assert.ok(german_text.includes("#55") && german_text !== english_text, `${kind}: ${german_text}`);
  }
  inEnglish();
  assert.equal(textOf({ kind: "card.lane", params: { number: 55, to: "Review" }, text: "x" }, t), 'Card #55 moved to "Review"');
});

test("the link of a card's history is a path of the application and a notification may carry it", () => {
  assert.equal(historyLink(55), "/?artifact=55&tab=history");
  assert.equal(safeLink(historyLink(55)), "/?artifact=55&tab=history");
  assert.deepEqual(fromEvent({ type: "info", kind: "card.title", params: { number: 7 }, text: "x", link: historyLink(7) }, t), { type: "info", text: "Card #7: the title changed", link: "/?artifact=7&tab=history" });
});

test("the overview lists the cards as the server sends them, each with its link, its count and a sentence naming the types", () => {
  inEnglish();
  const view = missedView({ total: 4, cards: [{ number: 77, count: 1, types: ["run"], last_at: "x" }, { number: 55, count: 3, types: ["lane", "comment"], last_at: "x" }] }, { t, plural });
  assert.deepEqual(view.cards.map((c) => [c.number, c.count, c.href]), [[77, 1, "/?artifact=77&tab=history"], [55, 3, "/?artifact=55&tab=history"]]);
  assert.equal(view.cards[0].label, "Card #77: 1 notification (Run ended)");
  assert.equal(view.cards[1].label, "Card #55: 3 notifications (Lane changed, Comment added)");
  assert.deepEqual([view.rest, view.restText, view.numbers], [0, "", [77, 55]]);
  inGerman();
  assert.equal(missedView({ cards: [{ number: 55, count: 3, types: ["lane"] }] }, { t, plural }).cards[0].label, "Karte #55: 3 Benachrichtigungen (Lane gewechselt)");
  inEnglish();
});

test("the overview shows at most a set number of cards and counts the others; a bad entry is left out", () => {
  const cards = Array.from({ length: MISSED_SHOWN + 5 }, (_, i) => ({ number: i + 1, count: 1, types: ["run"] }));
  const view = missedView({ cards: [...cards, { number: "x", count: 1 }, { number: 99, count: 0 }, null] }, { t, plural });
  assert.equal(view.cards.length, MISSED_SHOWN);
  assert.deepEqual([view.rest, view.restText], [5, "+5 more cards"]);
  assert.equal(view.numbers.length, MISSED_SHOWN + 5); // closing acknowledges every card of the answer, also those the list left out
  assert.deepEqual(missedView(null, { t, plural }).cards, []);
  assert.deepEqual(missedView({ cards: [] }, { t, plural }).cards, []);
});
