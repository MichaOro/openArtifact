/* The conversation of the assistant panel (assistant/chat-model.js, card #275): the transcript as items, the confirmation of a start, the states. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/";
const model = await import(`${JS}assistant/chat-model.js`);
const { githubLimit, CONFIRM_TEXT, DECLINE_TEXT, SESSION_KEY, buildItems, canSend, describeFailure, tooLong, pollDelay, readSession, startOutcome, startTarget, statusNote, summarizeArguments, writeSession } = model;

const NEEDS = "Error: A start needs the user's confirmation: ask the user to confirm in the window";
const user = (seq, text) => ({ seq, role: "user", text, tool_calls: [] });
const assistant = (seq, text, calls = []) => ({ seq, role: "assistant", text, tool_calls: calls });
const tool = (seq, text) => ({ seq, role: "tool", text, tool_calls: [] });
const call = (name, args, ok = true) => ({ name, arguments: args, ok });

function memory(initial = {}) {
  const data = new Map(Object.entries(initial));
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)), removeItem: (k) => data.delete(k), data };
}

test("the conversation is held in the tab's storage under one key, which a reload and #274 read", () => {
  assert.equal(SESSION_KEY, "oa.assistant.session");
  const storage = memory();
  assert.equal(readSession(storage), null);
  writeSession(storage, "abc");
  assert.equal(readSession(storage), "abc");
  writeSession(storage, null);
  assert.equal(readSession(storage), null);
  assert.equal(readSession({ getItem: () => { throw new Error("denied"); } }), null);
  assert.doesNotThrow(() => writeSession({ setItem: () => { throw new Error("denied"); } }, "x"));
});

test("a transcript becomes user texts, answers and one line per tool call with its result", () => {
  const items = buildItems(
    [
      user(1, "What pipelines exist?"),
      assistant(2, "", [call("list_pipelines", "{}"), call("get_artifact", '{"artifact": "12"}', false)]),
      tool(3, "[]"),
      tool(4, "Error: no such card"),
      assistant(5, "There are none yet."),
    ],
    "done",
  );
  assert.deepEqual(items.map((i) => [i.type, i.name ?? i.text]), [
    ["user", "What pipelines exist?"],
    ["tool", "list_pipelines"],
    ["tool", "get_artifact"],
    ["assistant", "There are none yet."],
  ]);
  assert.deepEqual(items[1], { key: "t2-0", type: "tool", name: "list_pipelines", summary: "", arguments: "{}", result: "[]", ok: true });
  assert.equal(items[2].summary, "artifact: 12");
  assert.equal(items[2].ok, false);
  assert.equal(items[2].result, "Error: no such card");
  assert.deepEqual(new Set(items.map((i) => i.key)).size, items.length); // keys are unique and stable
});

test("an answer with text and a call shows the text first, then the call", () => {
  const items = buildItems([user(1, "x"), assistant(2, "Let me look.", [call("list_pipelines", "{}")]), tool(3, "[]")], "done");
  assert.deepEqual(items.map((i) => i.type), ["user", "assistant", "tool"]);
});

test("a transcript that is still being written reads as far as it goes: calls wait for their results, rounds come one by one", () => {
  const round = [user(1, "What is there?"), assistant(2, "Let me look.", [call("list_pipelines", "{}"), call("list_comments", '{"artifact": "7"}')])];
  const asked = buildItems(round, "running");
  assert.deepEqual(asked.map((i) => [i.type, i.name ?? i.text, i.result ?? null]), [
    ["user", "What is there?", null],
    ["assistant", "Let me look.", null],
    ["tool", "list_pipelines", null],
    ["tool", "list_comments", null],
  ]);
  const half = buildItems([...round, tool(3, "[]")], "running");
  assert.deepEqual(half.filter((i) => i.type === "tool").map((i) => i.result), ["[]", null]);
  const whole = buildItems([...round, tool(3, "[]"), tool(4, "no comments"), assistant(5, "Nothing yet.")], "done");
  assert.deepEqual(whole.filter((i) => i.type === "tool").map((i) => i.result), ["[]", "no comments"]);
  assert.deepEqual(new Set(whole.map((i) => i.key)).size, whole.length);
  // the keys of what was drawn stay the same when the next round arrives, so the panel adds only the rest
  assert.deepEqual(asked.map((i) => i.key), whole.slice(0, asked.length).map((i) => i.key));
});

test("a call whose result never came (the run was cut off) does not take the result of a later call", () => {
  const items = buildItems(
    [
      user(1, "First"),
      assistant(2, "", [call("list_pipelines", "{}", true), call("list_comments", "{}", false)]),
      tool(3, "[]"),
      user(4, "Second"),
      assistant(5, "", [call("get_artifact", '{"artifact": "12"}')]),
      tool(6, "the card"),
    ],
    "done",
  );
  const byName = Object.fromEntries(items.filter((i) => i.type === "tool").map((i) => [i.name, i.result]));
  assert.deepEqual(byName, { list_pipelines: "[]", list_comments: null, get_artifact: "the card" });
});

test("the arguments are summarised on one short line, cut JSON stays text", () => {
  assert.equal(summarizeArguments("{}"), "");
  assert.equal(summarizeArguments(""), "");
  assert.equal(summarizeArguments('{"artifact": "12", "pipeline": "Flow"}'), "artifact: 12, pipeline: Flow");
  assert.equal(summarizeArguments('{"n": 3, "list": [1,2]}'), "n: 3, list: [1,2]");
  assert.ok(summarizeArguments(`{"text": "${"x".repeat(500)}"}`).length <= 80);
  const cut = summarizeArguments('{"name": "A very long name that was cut by the stor…');
  assert.ok(cut.startsWith('{"name"') && cut.length <= 80);
  assert.equal(summarizeArguments("<img src=x onerror=alert(1)>"), "<img src=x onerror=alert(1)>"); // text, drawn as text
});

test("the target of a start comes from the cut arguments, also when the cut broke the JSON", () => {
  assert.deepEqual(startTarget('{"artifact": "12", "pipeline": "Flow"}'), { artifact: "12", pipeline: "Flow" });
  assert.deepEqual(startTarget('{"artifact": 7}'), { artifact: "7", pipeline: "" });
  assert.deepEqual(startTarget('{"artifact": "12", "pipeline": "Flo…'), { artifact: "12", pipeline: "Flo…" });
  assert.deepEqual(startTarget("not json"), { artifact: "", pipeline: "" });
});

const ASK = [user(1, "Start it on 12"), assistant(2, "", [call("start_pipeline", '{"artifact": "12", "pipeline": "Flow"}', false)]), tool(3, NEEDS), assistant(4, "Please confirm.")];

test("a start the model asked for waits for the user's click once the run has ended", () => {
  const ask = buildItems(ASK, "done").find((i) => i.ask).ask;
  assert.equal(ask.state, "pending");
  assert.deepEqual(ask.target, { artifact: "12", pipeline: "Flow" });
  assert.equal(buildItems(ASK, "running").find((i) => i.ask).ask.state, "waiting"); // no click while a run is on
});

test("Confirm shows its result in the block, the fixed message itself is not a bubble", () => {
  const confirmed = [...ASK, user(5, CONFIRM_TEXT)];
  let items = buildItems(confirmed, "running");
  assert.equal(items.find((i) => i.ask).ask.state, "confirmed");
  assert.equal(items.find((i) => i.ask).ask.outcome, null);
  assert.equal(items.filter((i) => i.type === "user").length, 1);
  const started = JSON.stringify({ started: true, artifact: 12, pipeline: "Flow", execution: 3 });
  items = buildItems([...confirmed, assistant(6, "", [call("start_pipeline", '{"artifact": "12"}')]), tool(7, started), assistant(8, "Started.")], "done");
  assert.deepEqual(items.find((i) => i.ask).ask.outcome, { ok: true, execution: 3, pipeline: "Flow" });
  // the start that fails shows its reason
  items = buildItems([...confirmed, assistant(6, "", [call("start_pipeline", '{"artifact": "12"}', false)]), tool(7, "Error: The card is running")], "done");
  assert.deepEqual(items.find((i) => i.ask).ask.outcome, { ok: false, reason: "The card is running" });
});

test("Decline is its own state and a different message ignores the question", () => {
  assert.equal(buildItems([...ASK, user(5, DECLINE_TEXT)], "done").find((i) => i.ask).ask.state, "declined");
  const other = buildItems([...ASK, user(5, "Actually, list the cards")], "done");
  assert.equal(other.find((i) => i.ask).ask.state, "ignored");
  assert.equal(other.filter((i) => i.type === "user").length, 2);
});

test("a result that merely mentions a confirmation, or another tool, is no question", () => {
  const items = buildItems([user(1, "x"), assistant(2, "", [call("get_artifact", "{}")]), tool(3, `a card says: ${NEEDS}`)], "done");
  assert.equal(items.some((i) => i.ask), false);
  const same = buildItems([user(1, "x"), assistant(2, "", [call("start_pipeline", "{}")]), tool(3, '{"started": true, "pipeline": "P", "execution": 1}')], "done");
  assert.equal(same.some((i) => i.ask), false);
});

test("the outcome of a start is read from the tool's answer", () => {
  assert.deepEqual(startOutcome('{"started": true, "pipeline": "P", "execution": 2}'), { ok: true, execution: 2, pipeline: "P" });
  assert.deepEqual(startOutcome("Error: never published"), { ok: false, reason: "never published" });
  assert.deepEqual(startOutcome('{"started": false}'), { ok: false, reason: '{"started": false}' });
});

test("polling is a second at first and then slower, never more than three seconds", () => {
  assert.deepEqual([0, 1, 4].map(pollDelay), [1000, 1000, 1000]);
  assert.deepEqual([5, 6, 7].map(pollDelay), [1500, 2000, 2500]);
  assert.equal(pollDelay(8), 3000);
  assert.equal(pollDelay(500), 3000);
});

test("Send is on for a text when nothing runs and nothing is being sent", () => {
  assert.equal(canSend({ text: "hi", running: false, sending: false }), true);
  assert.equal(canSend({ text: "  \n ", running: false, sending: false }), false);
  assert.equal(canSend({ text: "", running: false, sending: false }), false);
  assert.equal(canSend({ text: "hi", running: true, sending: false }), false);
  assert.equal(canSend({ text: "hi", running: false, sending: true }), false);
});

test("the end of a run says what happened, a normal end says nothing", () => {
  assert.equal(statusNote("done"), null);
  assert.equal(statusNote("running"), null);
  assert.deepEqual(statusNote("done", "The answer was cut at the model's token limit"), { key: "answer_cut", tone: "warn" });
  assert.deepEqual(statusNote("limit"), { key: "limit", tone: "warn" });
  assert.deepEqual(statusNote("stopped", null), { key: "stopped", tone: "quiet" });
  assert.equal(statusNote("stopped", "Emergency stop").key, "emergency_stopped");
  assert.deepEqual(statusNote("failed", "The provider answered 401"), { key: "failed", tone: "error", detail: "The provider answered 401" });
  assert.equal(statusNote("failed", null).key, "failed_plain");
});

test("a refused request is busy, emergency stop, rejected, gone or a plain failure", () => {
  assert.equal(describeFailure({ status: 409, detail: "A session of the assistant is running already" }).key, "busy");
  assert.equal(describeFailure({ status: 409, detail: "The session is still running" }).key, "busy");
  assert.equal(describeFailure({ status: 409, detail: "The emergency stop is on: pipeline processing is stopped." }).key, "emergency");
  assert.deepEqual(describeFailure({ status: 422, detail: "The assistant has no provider" }), { key: "rejected", detail: "The assistant has no provider" });
  assert.equal(describeFailure({ status: 404 }).key, "gone");
  assert.equal(describeFailure({ status: 0 }).key, "send_failed");
  assert.equal(describeFailure(null).key, "send_failed");
});

test("the fixed texts of the confirmation are the ones the server side and the docs name", () => {
  assert.equal(CONFIRM_TEXT, "Yes, start it.");
  assert.equal(DECLINE_TEXT, "No, do not start it.");
  const tools = readFileSync(new URL("../../openartifact/assistant/tools_start.py", import.meta.url), "utf8");
  assert.match(tools, /A start needs the user's confirmation/); // the marker buildItems looks for
});

test("every text key the model names is in the dictionary", () => {
  const en = JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/en.json", import.meta.url), "utf8"));
  const keys = [
    ...["limit", "stopped", "failed"].map((status) => statusNote(status, null).key),
    statusNote("stopped", "Emergency stop").key,
    statusNote("failed", "x").key,
    ...[{ status: 409, detail: "busy" }, { status: 409, detail: "The emergency stop is on" }, { status: 404 }, { status: 422, detail: "x" }, { status: 0 }].map((e) => describeFailure(e).key),
    "load_failed",
  ];
  for (const key of keys) assert.ok(`assistant.chat.${key}` in en, key);
});

test("the notice of GitHub's limit is the time it works again, unknown when GitHub did not say, and gone when the time has passed", () => {
  const now = Date.parse("2026-12-02T12:00:00Z");
  const notice = (resets_at) => [{ kind: "something_else", resets_at: null, token: false }, { kind: "github_rate_limit", resets_at, token: false }];
  const known = githubLimit(notice("2026-12-02T12:30:00Z"), now);
  assert.equal(known.at.toISOString(), "2026-12-02T12:30:00.000Z");
  assert.equal(known.token, false);
  assert.deepEqual(githubLimit(notice(null), now), { at: null, token: false });
  assert.equal(githubLimit(notice("2026-12-02T11:59:00Z"), now), null);
  assert.equal(githubLimit([{ kind: "something_else" }], now), null);
  assert.equal(githubLimit(undefined, now), null);
  assert.equal(githubLimit(notice("not a time"), now).at, null);
});

test("a text over the limit is too long, one at the limit is not, and without a known limit nothing is judged", () => {
  assert.equal(tooLong("x".repeat(100), 100), false);
  assert.equal(tooLong("x".repeat(101), 100), true);
  assert.equal(tooLong("x".repeat(1_000_000), undefined), false);
  assert.equal(tooLong("x".repeat(1_000_000), 0), false);
  assert.equal(tooLong("x".repeat(101), "100"), true, "the limit may come from a data attribute, as text");
});

test("Send is off for a text over the limit, and on again when it is back at the limit", () => {
  const base = { running: false, sending: false, max: 10 };
  assert.equal(canSend({ ...base, text: "x".repeat(10) }), true);
  assert.equal(canSend({ ...base, text: "x".repeat(11) }), false);
  assert.equal(canSend({ running: false, sending: false, text: "x".repeat(50_000) }), true, "no limit known: the server decides");
});

test("the input of the chat has no maxLength and takes its limit from the options, never a number of its own", () => {
  const source = readFileSync(new URL(`${JS}assistant/chat.js`, import.meta.url), "utf8");
  assert.doesNotMatch(source, /maxLength/);
  assert.doesNotMatch(source, /\b4000\b/);
  assert.match(source, /message_max|messageMax/);
});
