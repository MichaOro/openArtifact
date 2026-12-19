/* The Execution Trace of an agent step, as questions the panel asks: which rounds there are (heard while the agent runs, or kept in the
 * finished step), in which order and how many of them are drawn, what a round did, how identical calls are grouped, what a search and a
 * filter leave. Pure logic over plain data (no DOM), so the view only draws and the rules are tested on their own.
 *
 * A normalised round: {turn, state: "running"|"done"|"failed", tokens, ms, startedAt, error, wrapUp, finishReason, text, calls}, a call:
 * {tool, node, state: "running"|"ok"|"failed", ms, error, arguments, result, cut}. The events carry names, counts, states and times; the texts
 * (the model's message, the arguments and results of the calls) come from the rounds the server keeps (card #430) and are shown as data. */

import { roundModel } from "../agents/fallback-model.js";

/** How many of the newest rounds are drawn before "Show more", and how many more one click adds. */
export const SHOWN = 3;
export const CHUNK = 20;

const CALL_STATE = (call) => (call.state === "running" ? "running" : call.state === "failed" || call.error ? "failed" : "ok");

/** The parts a request consists of, in the order they are shown (the keys of `split`, agents/context_window.py `request_split`). */
export const SPLIT_PARTS = ["fixed", "tools", "history", "results"];

/**
 * What a round says of its request: the numbers the provider reported (`promptTokens`, `completionTokens`, `cachedTokens`: each `null` when it
 * did not say: a missing number is never drawn as 0) and the estimated split by part (`split`: part -> {chars, tokens, cut?}, or `null`).
 * `source` is a finished turn (`detail.turns[]`) or what a live event told: both use the same names.
 */
export function requestFacts(source) {
  const number = (value) => (Number.isFinite(value) ? value : null);
  const split = source?.split && typeof source.split === "object" ? source.split : null;
  return {
    promptTokens: number(source?.prompt_tokens),
    completionTokens: number(source?.completion_tokens),
    cachedTokens: number(source?.cached_tokens),
    split,
  };
}

/** The parts of a round's split to draw: `[{part, tokens, chars, cut}]` in the fixed order; an empty list when the round has no split. */
export function splitParts(round) {
  if (!round.split) return [];
  return SPLIT_PARTS.filter((part) => round.split[part]).map((part) => ({
    part,
    tokens: round.split[part].tokens ?? 0,
    chars: round.split[part].chars ?? 0,
    cut: part === "results" ? (round.split.results.cut ?? 0) : 0,
  }));
}

/**
 * The cached prompt tokens over the rounds: `{cached, share}`, both `null` when the provider never said. The share (percent) counts only the
 * rounds in which it said how much it cached, against the prompt of those same rounds: a silent round is not counted as "nothing cached".
 */
export function cachedSummary(rounds) {
  if (!rounds.some((r) => r.cachedTokens != null)) return { cached: null, share: null };
  const told = rounds.filter((r) => r.cachedTokens != null && r.promptTokens != null);
  const prompt = told.reduce((sum, r) => sum + r.promptTokens, 0);
  const cached = told.reduce((sum, r) => sum + r.cachedTokens, 0);
  return {
    cached: rounds.reduce((sum, r) => sum + (r.cachedTokens ?? 0), 0),
    share: prompt > 0 ? Math.round((cached / prompt) * 100) : null,
  };
}

/**
 * The rounds of an agent that is working, from what the events told (`visit-model.js` `noteAgentTurn`, `noteAgentCall`).
 * @param {{rounds: object[], tokens: number|null}|undefined} agent
 */
export function roundsFromLive(agent) {
  return (agent?.rounds ?? []).map((round) => ({
    turn: round.turn,
    state: round.state === "failed" ? "failed" : round.state === "done" ? "done" : "running",
    tokens: round.tokens ?? null,
    ...requestFacts(round),
    ms: round.ms ?? null,
    startedAt: round.startedAt ?? null,
    error: round.error ?? null,
    wrapUp: round.wrapUp ?? null,
    finishReason: round.finishReason ?? null,
    text: round.text ?? "",
    calls: (round.calls ?? []).map((call) => ({ tool: call.tool, node: call.node ?? "", state: CALL_STATE(call), ms: call.ms ?? null, error: null })),
  }));
}

/**
 * The stored rounds of a step: `detail.turns` when it is a list, else none. Steps of an external agent stored the number of turns of the CLI
 * under that name (an integer) before it was renamed `num_turns`: such a step has no rounds to draw, it must not throw.
 * @param {{turns?: unknown}|null|undefined} detail
 * @returns {object[]}
 */
export function storedTurns(detail) {
  return Array.isArray(detail?.turns) ? detail.turns : [];
}

/**
 * The rounds of an agent step, from its `detail.turns` (finished) or from the rounds the server keeps while it works (`agent-turns`): each
 * turn has attempts, text, finish_reason, tokens, tool_calls (name, arguments, result as the model read it, error), wrap_up, error. A tool
 * call that failed has `error: true` and the message in `result`: the first part of it is kept as the error text. Texts are data: they are
 * never rendered, only shown as text. `asked` (the calls of a round that has no result yet) become running calls.
 * @param {{turns?: object[]}|null|undefined} detail
 */
export function roundsFromDetail(detail) {
  return storedTurns(detail).map((turn, index) => {
    const attempts = turn.attempts ?? [];
    const calls = (turn.tool_calls ?? []).map((call) => ({
      tool: call.tool,
      node: call.node_name ?? "",
      state: call.error ? "failed" : "ok",
      ms: call.duration_ms ?? null,
      error: call.error ? clip(call.result) : null,
      arguments: call.arguments ?? null,
      result: call.result ?? null,
      cut: Boolean(call.cut || call.result_cut),
      resultChars: call.result_chars ?? null,
      repeats: call.repeats ?? null, // the note of the system the model read after the result (the n-th identical call in the run)
      retries: call.retries ?? [], // the tries again of a request of the call that failed for now: reason, pause, attempt
    }));
    const pending = (turn.asked ?? []).slice(calls.length).map((call) => ({ tool: call.tool, node: "", state: "running", ms: null, error: null, arguments: null, result: null, cut: false, resultChars: null }));
    return {
      turn: turn.turn ?? index + 1,
      state: turn.error ? "failed" : pending.length ? "running" : "done",
      tokens: turn.tokens ?? null,
      ...requestFacts(turn),
      ms: attempts.length ? attempts.reduce((sum, a) => sum + (a.duration_ms ?? 0), 0) : null,
      startedAt: turn.started_at ?? attempts[0]?.started_at ?? null,
      error: turn.error ?? null,
      wrapUp: turn.wrap_up ?? null,
      finishReason: turn.finish_reason ?? null,
      text: turn.text ?? "", // the whole message of the model (cut at the limit of the entry, which says so inside it)
      textCut: Boolean(turn.text_cut),
      omitted: turn.omitted ?? null,
      progress: turn.progress ? { round: turn.progress.round, of: turn.progress.of, last: Boolean(turn.progress.last) } : null, // the notice of the system about the iteration limit the model read after the results of this round
      model: roundModel(turn), // "provider/model" of the model that answered the request: only for an agent with a fallback (ADR-173)
      attempts: attempts.map((a) => ({ number: a.number, status: a.http_status ?? null, error: a.error ?? null, ms: a.duration_ms ?? null, wait: a.wait_seconds ?? null, model: a.model ?? null })),
      calls: [...calls, ...pending],
    };
  });
}

/** The system and the user prompt of a step or of the first stored round: `{system, user}` (each `null` when there is none), or `null`. */
export function promptsOf(detail) {
  const source = detail?.prompts ?? storedTurns(detail)[0]?.prompts ?? { system: detail?.system_prompt, user: detail?.user_prompt };
  const system = source?.system || null;
  const user = source?.user || null;
  return system || user ? { system, user } : null;
}

/**
 * The rounds of an agent that works: what the events say (which round asks right now) and what the server has kept of each round
 * (`stored`, from `roundsFromDetail`). A stored round wins for the content; a round only the events know is drawn as they told it.
 */
export function mergeRounds(live, stored) {
  const turns = new Map();
  for (const round of live) turns.set(round.turn, round);
  for (const round of stored) {
    const heard = turns.get(round.turn);
    turns.set(round.turn, heard ? { ...round, state: heard.state === "running" && round.state !== "failed" ? "running" : round.state, startedAt: heard.startedAt ?? round.startedAt } : round);
  }
  return [...turns.values()].sort((a, b) => a.turn - b.turn);
}

function clip(text, limit = 200) {
  const value = String(text ?? "").replace(/\s+/g, " ").trim();
  return value.length > limit ? `${value.slice(0, limit)}…` : value;
}

/** The numbers over the rounds: how many, how many calls (and failed), the tokens (the total when it is known, else the sum) and the time. */
export function summarize(rounds, { totalTokens = null, durationMs = null } = {}) {
  const calls = rounds.flatMap((r) => r.calls);
  const summed = rounds.some((r) => r.tokens != null) ? rounds.reduce((sum, r) => sum + (r.tokens ?? 0), 0) : null;
  return {
    rounds: rounds.length,
    calls: calls.length,
    failed: calls.filter((c) => c.state === "failed").length,
    tokens: totalTokens ?? summed,
    ms: durationMs ?? (rounds.length && rounds.every((r) => r.ms != null) ? rounds.reduce((sum, r) => sum + r.ms, 0) : null),
  };
}

/**
 * What is drawn: the newest rounds first. Up to `SHOWN + extra` of the newest rounds, then the number of rounds left out, then the
 * FIRST round as an anchor (it holds the request), also when rounds in between are hidden. With few rounds nothing is hidden.
 * @returns {{shown: object[], hidden: number, first: object|null, more: number}} `more`: how many one "Show more" click reveals
 */
export function arrange(rounds, extra = 0) {
  const newest = [...rounds].sort((a, b) => b.turn - a.turn);
  if (newest.length <= SHOWN + extra + 1) {
    const first = newest.length > 1 ? newest[newest.length - 1] : null;
    return { shown: first ? newest.slice(0, -1) : newest, hidden: 0, first, more: 0 };
  }
  const first = newest[newest.length - 1];
  const middle = newest.slice(0, -1);
  const shown = middle.slice(0, SHOWN + extra);
  const hidden = middle.length - shown.length;
  return { shown, hidden, first, more: Math.min(CHUNK, hidden) };
}

/** Calls of one round, consecutive identical ones as one ("get_artifacts" ×3, the time added up, failed or running wins). */
export function groupCalls(calls) {
  const groups = [];
  for (const call of calls) {
    const last = groups[groups.length - 1];
    if (last && last.tool === call.tool && last.node === call.node) {
      last.count += 1;
      last.ms = last.ms == null && call.ms == null ? null : (last.ms ?? 0) + (call.ms ?? 0);
      if (call.state === "failed") last.state = "failed";
      else if (call.state === "running" && last.state !== "failed") last.state = "running";
      last.error = last.error ?? call.error;
      last.retries = [...(last.retries ?? []), ...(call.retries ?? [])];
    } else {
      groups.push({ ...call, count: 1 });
    }
  }
  return groups;
}

/** Whether a round passes the search (tool names, node names, the error texts) and the filter (`all`, `errors`, `calls`). */
export function matches(round, { query = "", kind = "all" } = {}) {
  const failed = round.state === "failed" || round.calls.some((c) => c.state === "failed");
  if (kind === "errors" && !failed) return false;
  if (kind === "calls" && !round.calls.length) return false;
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  const haystack = [round.error, round.wrapUp, round.text, ...round.calls.flatMap((c) => [c.tool, c.node, c.error, c.arguments, c.result])].filter(Boolean).join(" ").toLowerCase();
  return haystack.includes(needle);
}

/** Whether a round is drawn open by default: the one that works and one that failed. */
export const startsOpen = (round) => round.state === "running" || round.state === "failed" || round.calls.some((c) => c.state === "failed");

/** How many rounds came since the Trace was paused: the rounds now known whose turn is above the highest turn of the frozen ones. */
export function newRounds(frozen, now) {
  const last = frozen.reduce((high, round) => Math.max(high, round.turn), 0);
  return now.filter((round) => round.turn > last).length;
}

/**
 * What the pill of a working agent's Trace says (card #574). `live`: every round is drawn as it comes. `paused`: the Trace is drawn no more;
 * `fresh` counts the rounds that came since (`newRounds`). `finished`: paused, and the agent has stopped working since (its step ended, or the run did).
 * `pressed` is the pill's `aria-pressed`: the pill is the Live switch, pressed while the Trace is live.
 * @param {{paused: boolean, ended?: boolean, frozen?: object[], now?: object[]|null}} what
 * @returns {{state: "live"|"paused"|"finished", fresh: number, pressed: boolean}}
 */
export function pillState({ paused, ended = false, frozen = [], now = null }) {
  if (!paused) return { state: "live", fresh: 0, pressed: true };
  if (ended) return { state: "finished", fresh: 0, pressed: false };
  return { state: "paused", fresh: now ? newRounds(frozen, now) : 0, pressed: false };
}
