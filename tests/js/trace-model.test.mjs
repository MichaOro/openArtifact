/* The Execution Trace as pure logic (execution/trace-model.js): which rounds are drawn and in which order, how identical calls are grouped,
 * what a search and a filter leave, the numbers over the rounds. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { CHUNK, SHOWN, arrange, cachedSummary, groupCalls, matches, mergeRounds, newRounds, pillState, promptsOf, requestFacts, roundsFromDetail, roundsFromLive, splitParts, startsOpen, storedTurns, summarize } = await import("../../openartifact/static/js/execution/trace-model.js");

const round = (turn, extra = {}) => ({ turn, state: "done", tokens: 100 * turn, ms: 1000, startedAt: null, error: null, wrapUp: null, finishReason: null, text: "", calls: [], ...extra });
const rounds = (n) => Array.from({ length: n }, (_, i) => round(i + 1));

test("the newest rounds come first: three of them, then the number left out, then the first round as an anchor", () => {
  const view = arrange(rounds(8));
  assert.deepEqual(view.shown.map((r) => r.turn), [8, 7, 6]);
  assert.equal(view.first.turn, 1);
  assert.equal(view.hidden, 4, "rounds 5 to 2 stay hidden");
  assert.equal(view.more, 4);
  assert.equal(SHOWN, 3);
});

test("with few rounds nothing is hidden and the first round is still the last row", () => {
  const view = arrange(rounds(4));
  assert.deepEqual(view.shown.map((r) => r.turn), [4, 3, 2]);
  assert.equal(view.first.turn, 1);
  assert.equal(view.hidden, 0);
  const one = arrange(rounds(1));
  assert.deepEqual(one.shown.map((r) => r.turn), [1]);
  assert.equal(one.first, null, "a single round is just the round");
  assert.deepEqual(arrange([]).shown, []);
});

test("Show more reveals one chunk of rounds at a time, however long the run is", () => {
  const long = rounds(100);
  const first = arrange(long);
  assert.equal(first.hidden, 100 - 1 - SHOWN);
  assert.equal(first.more, CHUNK, "one click reveals a chunk of twenty");
  const next = arrange(long, first.more);
  assert.deepEqual(next.shown.map((r) => r.turn).slice(0, 3), [100, 99, 98]);
  assert.equal(next.shown.length, SHOWN + CHUNK);
  assert.equal(next.hidden, first.hidden - CHUNK);
  const last = arrange(long, 96);
  assert.equal(last.hidden, 0);
  assert.equal(last.first.turn, 1);
});

test("the newest round is on top even when the rounds arrive in another order", () => {
  const view = arrange([round(2), round(5), round(1), round(4), round(3)]);
  assert.deepEqual(view.shown.map((r) => r.turn), [5, 4, 3]);
  assert.equal(view.hidden, 1, "round 2 is left out, round 1 stays as the anchor");
});

test("identical consecutive calls are one row with a count, the times added, failed and running winning", () => {
  const groups = groupCalls([
    { tool: "get_artifacts", node: "MCP", state: "ok", ms: 100 },
    { tool: "get_artifacts", node: "MCP", state: "ok", ms: 250 },
    { tool: "get_artifacts", node: "MCP", state: "failed", ms: 50, error: "boom" },
    { tool: "list_lanes", node: "MCP", state: "ok", ms: 10 },
    { tool: "get_artifacts", node: "MCP", state: "ok", ms: null },
  ]);
  assert.deepEqual(groups.map((g) => [g.tool, g.count]), [["get_artifacts", 3], ["list_lanes", 1], ["get_artifacts", 1]]);
  assert.equal(groups[0].ms, 400);
  assert.equal(groups[0].state, "failed");
  assert.equal(groups[0].error, "boom");
});

test("a search looks at tool names, node names and error texts; the filter keeps errors or rounds with calls", () => {
  const plain = round(1);
  const calling = round(2, { calls: [{ tool: "list_lanes", node: "OpenArtifact MCP", state: "ok", ms: 1 }] });
  const broken = round(3, { calls: [{ tool: "write", node: "", state: "failed", ms: 1, error: "permission denied" }] });
  const failedRequest = round(4, { state: "failed", error: "HTTP 500" });
  assert.equal(matches(calling, { query: "LANES" }), true, "case does not matter");
  assert.equal(matches(calling, { query: "openartifact" }), true);
  assert.equal(matches(plain, { query: "lanes" }), false);
  assert.equal(matches(broken, { query: "denied" }), true);
  assert.equal(matches(failedRequest, { query: "500" }), true);
  assert.deepEqual([plain, calling, broken, failedRequest].filter((r) => matches(r, { kind: "errors" })), [broken, failedRequest]);
  assert.deepEqual([plain, calling, broken, failedRequest].filter((r) => matches(r, { kind: "calls" })), [calling, broken]);
  assert.equal(matches(plain, {}), true);
});

test("a working round and a round with a failure start open, the others closed", () => {
  assert.equal(startsOpen(round(1, { state: "running" })), true);
  assert.equal(startsOpen(round(2, { state: "failed" })), true);
  assert.equal(startsOpen(round(3, { calls: [{ tool: "x", node: "", state: "failed", ms: 1 }] })), true);
  assert.equal(startsOpen(round(4)), false);
});

test("the summary counts rounds, calls and failures and prefers the known totals", () => {
  const list = [round(1, { calls: [{ tool: "a", node: "", state: "ok", ms: 1 }] }), round(2, { calls: [{ tool: "a", node: "", state: "failed", ms: 1 }] })];
  assert.deepEqual(summarize(list), { rounds: 2, calls: 2, failed: 1, tokens: 300, ms: 2000 });
  assert.deepEqual(summarize(list, { totalTokens: 999, durationMs: 5000 }), { rounds: 2, calls: 2, failed: 1, tokens: 999, ms: 5000 });
  assert.equal(summarize([round(1, { tokens: null, ms: null })]).tokens, null, "unknown stays unknown");
  assert.equal(summarize([]).ms, null);
});

test("the rounds of a finished step come from its turns: the request time, the tokens, the calls with their errors, the message text and the data of the calls (card #430)", () => {
  const list = roundsFromDetail({
    turns: [
      { attempts: [{ started_at: "2026-11-27T10:00:00Z", duration_ms: 400 }, { started_at: "2026-11-27T10:00:01Z", duration_ms: 600 }], text: "I will look.", tokens: 90, finish_reason: "tool_calls", tool_calls: [{ tool: "ping", node_name: "Pinger", error: false, result: "pong", duration_ms: 12 }, { tool: "bad", node_name: "Breaker", error: true, result: "  it   broke\nbadly ", duration_ms: 7 }] },
      { attempts: [], text: "Done.", finish_reason: "stop", tool_calls: [], wrap_up: "the limit of 2 iterations" },
      { attempts: [{ started_at: "2026-11-27T10:00:05Z", duration_ms: 50 }], error: "HTTP 500", tool_calls: [] },
    ],
  });
  assert.equal(list.length, 3);
  assert.deepEqual([list[0].turn, list[0].state, list[0].tokens, list[0].ms, list[0].startedAt], [1, "done", 90, 1000, "2026-11-27T10:00:00Z"]);
  assert.deepEqual(list[0].calls.map((c) => [c.tool, c.node, c.state, c.error]), [["ping", "Pinger", "ok", null], ["bad", "Breaker", "failed", "it broke badly"]]);
  assert.equal(list[0].text, "I will look.", "the message of the model is kept whole");
  assert.deepEqual([list[0].calls[0].arguments, list[0].calls[0].result], [null, "pong"], "the result is data of the call, shown folded");
  assert.equal(list[1].wrapUp, "the limit of 2 iterations");
  assert.equal(list[1].ms, null);
  assert.deepEqual([list[2].state, list[2].error], ["failed", "HTTP 500"]);
  assert.deepEqual(roundsFromDetail(null), []);
});

test("the rounds of a working agent come from the events and keep the clipped words that were heard", () => {
  const live = {
    tokens: 250,
    rounds: [
      { turn: 1, state: "done", text: "Looking.", tokens: 90, ms: 1500, startedAt: 1000, error: null, wrapUp: null, calls: [{ tool: "ping", node: "Pinger", state: "ok", ms: 12 }] },
      { turn: 2, state: "running", text: "", tokens: null, ms: null, startedAt: 2500, error: null, wrapUp: null, calls: [{ tool: "ping", node: "Pinger", state: "running", ms: null }] },
    ],
  };
  const list = roundsFromLive(live);
  assert.deepEqual(list.map((r) => [r.turn, r.state]), [[1, "done"], [2, "running"]]);
  assert.equal(list[0].text, "Looking.");
  assert.equal(list[1].calls[0].state, "running");
  assert.deepEqual(roundsFromLive(undefined), []);
});

const SPLIT = { fixed: { chars: 8400, tokens: 2100 }, tools: { chars: 3600, tokens: 900 }, history: { chars: 6000, tokens: 1500 }, results: { chars: 55600, tokens: 13900, cut: 2 } };

test("a finished round carries what the provider said and the estimated split, and a missing number is null, never 0", () => {
  const [told, silent] = roundsFromDetail({
    turns: [
      { attempts: [], tokens: 18400, prompt_tokens: 18000, completion_tokens: 400, cached_tokens: 14200, split: SPLIT, tool_calls: [] },
      { attempts: [], tokens: 100, split: SPLIT, tool_calls: [] },
    ],
  });
  assert.deepEqual([told.promptTokens, told.completionTokens, told.cachedTokens], [18000, 400, 14200]);
  assert.deepEqual([silent.promptTokens, silent.completionTokens, silent.cachedTokens], [null, null, null], "not reported is not 0");
  assert.equal(roundsFromDetail({ turns: [{ attempts: [], tool_calls: [] }] })[0].split, null, "a step from before has no split");
  assert.equal(requestFacts({ cached_tokens: 0 }).cachedTokens, 0, "a reported 0 stays a 0");
});

test("the split is listed in the fixed order with the number of cut results, and a round without one lists nothing", () => {
  const parts = splitParts({ split: SPLIT });
  assert.deepEqual(parts.map((p) => [p.part, p.tokens, p.cut]), [["fixed", 2100, 0], ["tools", 900, 0], ["history", 1500, 0], ["results", 13900, 2]]);
  assert.deepEqual(splitParts({ split: null }), []);
});

test("the cached share counts only the rounds in which the provider said it, against the prompt of those rounds", () => {
  const told = (turn, prompt, cached) => round(turn, { promptTokens: prompt, cachedTokens: cached });
  const sum = cachedSummary([told(1, 1000, 0), told(2, 1000, 500), round(3, { promptTokens: 5000, cachedTokens: null })]);
  assert.equal(sum.cached, 500);
  assert.equal(sum.share, 25, "500 of the 2000 prompt tokens of the two rounds that told; the silent round is not in it");
  assert.deepEqual(cachedSummary([round(1), round(2)]), { cached: null, share: null }, "nothing reported: nothing shown");
});


test("a round that asked for calls and has no result yet shows them as running; the attempts keep their status and error", () => {
  const [one] = roundsFromDetail({
    turns: [{ turn: 4, text: "Looking.", attempts: [{ number: 1, http_status: 429, error: "HTTP 429", duration_ms: 10 }, { number: 2, http_status: 200, duration_ms: 30 }], asked: [{ tool: "search" }, { tool: "read" }], tool_calls: [{ tool: "search", arguments: "{\"q\":1}", result: "found", error: false }] }],
  });
  assert.deepEqual([one.turn, one.state], [4, "running"]);
  assert.deepEqual(one.calls.map((c) => [c.tool, c.state]), [["search", "ok"], ["read", "running"]]);
  assert.deepEqual(one.attempts.map((a) => [a.number, a.status, a.error]), [[1, 429, "HTTP 429"], [2, 200, null]]);
});

test("stored rounds win over what the events told, a round only the events know stays, and the round that asks right now stays running", () => {
  const live = [round(1, { text: "", calls: [] }), round(2, { state: "running", startedAt: 5 })];
  const stored = [round(1, { text: "Hello" }), round(2, { text: "Now", state: "done" }), round(3, { text: "Later" })];
  const merged = mergeRounds(live, stored);
  assert.deepEqual(merged.map((r) => [r.turn, r.text, r.state]), [[1, "Hello", "done"], [2, "Now", "running"], [3, "Later", "done"]]);
  assert.deepEqual(mergeRounds([round(1)], []).map((r) => r.turn), [1]);
});

test("the prompts come from a finished step or from the first stored round, once", () => {
  assert.deepEqual(promptsOf({ system_prompt: "S", user_prompt: "U" }), { system: "S", user: "U" });
  assert.deepEqual(promptsOf({ turns: [{ prompts: { system: null, user: "U2" } }] }), { system: null, user: "U2" });
  assert.equal(promptsOf({ turns: [{}] }), null);
  assert.equal(promptsOf(null), null);
});

test("the search reads the text of the model and the data of the calls too", () => {
  const r = round(1, { text: "the Needle is here", calls: [{ tool: "x", node: "", state: "ok", ms: 1, arguments: "{}", result: "hay" }] });
  assert.equal(matches(r, { query: "needle" }), true);
  assert.equal(matches(r, { query: "hay" }), true);
  assert.equal(matches(r, { query: "absent" }), false);
});

test("a call that got the note of a repeated call carries its count to the trace, and one that did not carries none (card #436)", () => {
  const list = roundsFromDetail({
    turns: [{ tool_calls: [
      { tool: "get", node_name: "Files", result: "x", hint: "You have made exactly this call 3 times in this run; the result has not changed.", repeats: 3 },
      { tool: "get", node_name: "Files", result: "x" },
    ] }],
  });
  assert.deepEqual(list[0].calls.map((c) => c.repeats), [3, null]);
  assert.equal(list[0].calls[0].result, "x", "the result is the tool's own, the note is beside it");
});

test("the notice about the iteration limit comes to the round that carries it and a round without one has none", () => {
  const list = roundsFromDetail({
    turns: [
      { tool_calls: [{ tool: "get", node_name: "Files", result: "x" }] },
      { progress: { round: 50, of: 100, last: false }, tool_calls: [{ tool: "get", node_name: "Files", result: "x" }] },
      { progress: { round: 99, of: 100, last: true }, tool_calls: [{ tool: "get", node_name: "Files", result: "x" }] },
    ],
  });
  assert.deepEqual(list.map((r) => r.progress), [null, { round: 50, of: 100, last: false }, { round: 99, of: 100, last: true }]);
  assert.equal(list[1].calls[0].result, "x", "the result is the tool's own, the notice is beside it");
});

test("the tries again of a call that failed for now come to the trace, in the order they happened, also for a group of calls", () => {
  const retries = [
    { attempt: 1, of: 4, pause: 3, reason: "the connection failed" },
    { attempt: 2, of: 4, pause: 5, reason: "the connection failed" },
  ];
  const list = roundsFromDetail({
    turns: [{ tool_calls: [
      { tool: "get", node_name: "Files", result: "x", retries },
      { tool: "get", node_name: "Files", result: "y" },
      { tool: "put", node_name: "Files", result: "z" },
    ] }],
  });
  assert.deepEqual(list[0].calls.map((c) => c.retries.length), [2, 0, 0], "a call without tries has an empty list");
  const groups = groupCalls(list[0].calls);
  assert.deepEqual(groups.map((g) => g.retries), [retries, []]);
});

test("paused, the pill counts only the rounds above the highest frozen turn (card #574)", () => {
  const frozen = rounds(3);
  assert.equal(newRounds(frozen, rounds(3)), 0, "nothing new yet");
  assert.equal(newRounds(frozen, rounds(6)), 3, "rounds 4, 5 and 6 came since");
  // a frozen round that changed since (it was asking, now it is done) is not a new round
  assert.equal(newRounds(frozen, [...rounds(2), round(3, { state: "running" })]), 0);
  assert.equal(newRounds([], rounds(2)), 2, "paused before the first round: every round is new");
});

test("the pill: Live is pressed, Paused counts what came, Finished when the agent ended during the pause (card #574)", () => {
  assert.deepEqual(pillState({ paused: false, frozen: rounds(2), now: rounds(5) }), { state: "live", fresh: 0, pressed: true }, "live: nothing is counted");
  assert.deepEqual(pillState({ paused: true, frozen: rounds(2), now: rounds(5) }), { state: "paused", fresh: 3, pressed: false });
  assert.deepEqual(pillState({ paused: true }), { state: "paused", fresh: 0, pressed: false }, "just paused: no count");
  assert.deepEqual(pillState({ paused: true, ended: true, frozen: rounds(2), now: null }), { state: "finished", fresh: 0, pressed: false });
  assert.equal(pillState({ paused: false, ended: true }).state, "live", "not paused: the pill is never Finished (a finished agent has no pill)");
});

test("a step that stored `turns` as something other than a list has no rounds and no prompts from them: nothing throws (an external agent stored its turn count there)", () => {
  for (const turns of [3, 0, "3", { count: 3 }, true, null]) {
    const detail = { turns, system_prompt: "S", user_prompt: "U" };
    assert.deepEqual(storedTurns(detail), []);
    assert.deepEqual(roundsFromDetail(detail), []);
    assert.deepEqual(promptsOf(detail), { system: "S", user: "U" }, "the prompts of the step itself are still shown");
  }
  assert.deepEqual(roundsFromDetail({ turns: [{ turn: 1, text: "x" }] }).map((r) => r.turn), [1], "a list is read as before");
});
