/* The Execution Trace of an agent step, drawn: a header with the numbers and the "Live" pill, a search and a filter, then the rounds,
 * the NEWEST FIRST: the latest three, "Show N more rounds", and the first round at the bottom as an anchor. A round is an accordion
 * row (open: the one that works and one that failed) with the events it held: the model request, each tool call and what came back
 * (name, arguments and result, the last two cut and folded, shown as DATA in a <pre>, never rendered), the text of the model and the answer.
 * Everything is text (textContent). The rules (order, slicing, grouping, filtering) are in `trace-model.js`; this file only draws.
 *
 *   traceView({ rounds, summary, state, live, pill, handlers: {onChange, onToggleLive} })
 *   `state` is kept by the caller between draws: {extra, query, kind, open: Map(turn -> boolean), paused}. A paused Trace is not drawn again
 *   by the caller (card #574); only its pill changes (`fillPill`). */
import { icon } from "../components/icons.js";
import { formatDuration } from "../tasks/history-format.js";
import { arrange, cachedSummary, groupCalls, matches, pillState, splitParts, startsOpen, summarize } from "./trace-model.js";
import { plural, t } from "../i18n.js";

const el = (tag, className = "", text = null) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== null) node.textContent = text;
  return node;
};

const clock = (value) => (value == null ? "" : new Date(value).toLocaleTimeString(undefined, { hour12: false }));
const number = (value) => Number(value).toLocaleString();
const seconds = (ms) => (ms == null ? "" : formatDuration(ms / 1000));
const GLYPH = { ok: "check", failed: "x" };

function mark(state) {
  const node = el("span", "live-rounds__mark");
  node.setAttribute("aria-hidden", "true");
  if (GLYPH[state]) node.append(icon(GLYPH[state]));
  return node;
}

/** One event row: a title line (what happened, the time at the far right of the SAME line), then detail lines under it, all left-aligned. */
function event(kind, state, time) {
  const item = el("li", "trace__event");
  item.dataset.kind = kind;
  if (state) item.dataset.state = state;
  const line = el("div", "trace__line");
  const title = el("span", "trace__what");
  line.append(title);
  if (time) line.append(el("span", "trace__time", time));
  item.append(line);
  return { item, title, line };
}

/** A detail line under a title (muted; red for an error). */
function detail(item, text, className = "trace__meta") {
  const node = el("div", `trace__detail ${className}`, text);
  item.append(node);
  return node;
}

/** A duration is shown when it means something: under a second (it would read "0 s") it is left out. */
const meaningful = (ms) => (ms != null && ms >= 1000 ? seconds(ms) : "");

/** A folded block of data (the arguments or the result of a call): shown as text in a <pre>, never rendered, closed until the user opens it. */
function dataBlock(kind, label, value, cut, state = "") {
  const item = el("li", "trace__event trace__data");
  item.dataset.kind = kind;
  if (state) item.dataset.state = state;
  const block = el("details", "trace__datablock");
  const head = el("summary", "trace__datahead", label);
  if (cut) head.append(el("span", "trace__cutmark", ` · ${t("execution.trace.result_cut")}`));
  block.append(head, el("pre", "trace__pre", String(value)));
  item.append(block);
  return item;
}

/** The two prompts, once, at the top: folded. */
function promptsBlock(prompts) {
  const block = el("details", "trace__prompts");
  block.dataset.tracePrompts = "";
  block.append(el("summary", "trace__datahead", t("execution.trace.prompts")));
  for (const [key, value] of [["system", prompts.system], ["user", prompts.user]]) {
    if (!value) continue;
    const inner = el("details", "trace__datablock");
    inner.dataset.prompt = key;
    inner.append(el("summary", "trace__datahead", t(`execution.trace.prompt_${key}`)), el("pre", "trace__pre", value));
    block.append(inner);
  }
  return block;
}

/** The events of one round: the model request, then the calls (identical ones grouped) with what came back. */
function events(round, model) {
  const rows = [];
  const request = event("model", round.state === "failed" && !round.calls.length ? "failed" : "", clock(round.startedAt));
  request.title.append(el("strong", "", t("execution.trace.model_request")));
  const meta = [
    round.model ?? model, // the model of this request when the agent has a fallback: the step's model would name the wrong one for the rounds before the switch
    round.tokens != null ? t("execution.live_rounds.tokens", { count: round.tokens }) : "",
    round.cachedTokens != null ? t("execution.trace.cached", { count: number(round.cachedTokens) }) : "", // only when the provider said so
  ].filter(Boolean).join(" · ");
  if (meta) detail(request.item, meta);
  const parts = splitParts(round);
  if (parts.length) {
    // what the prompt of this request consisted of: an ESTIMATE from the messages sent ("~"), next to the provider's own numbers above
    const text = parts.map((p) => {
      const cut = p.cut ? ` (${t("execution.trace.part_cut", { count: p.cut })})` : "";
      return `${t(`execution.trace.part_${p.part}`, { count: `~${number(p.tokens)}` })}${cut}`;
    });
    const line = detail(request.item, t("execution.trace.split", { parts: text.join(" · ") }));
    line.dataset.traceSplit = "";
  }
  if (round.attempts?.length > 1 || round.attempts?.some((a) => a.error)) {
    // the tries of the request: the status of each (429, 503, a timeout) and what was waited
    for (const a of round.attempts) {
      const bits = [t("execution.trace.try", { number: a.number }), a.model ?? "", a.status != null ? `HTTP ${a.status}` : "", a.error ?? "", meaningful(a.ms)].filter(Boolean);
      const line = detail(request.item, bits.join(" · "), a.error ? "trace__error" : "trace__meta");
      line.dataset.traceAttempt = "";
    }
  }
  if (round.omitted) detail(request.item, t("execution.trace.omitted"), "trace__meta");
  if (round.state === "running" && !round.calls.length) detail(request.item, t("execution.trace.waiting"), "trace__meta trace__waiting");
  rows.push(request.item);
  if (round.text) {
    const text = event("text", "", "");
    text.line.remove();
    detail(text.item, round.text, "live-rounds__text trace__said"); // the message of the model, as text
    text.item.dataset.traceText = "";
    rows.push(text.item);
  }
  if (round.error) {
    const failed = event("error", "failed", "");
    failed.line.remove();
    detail(failed.item, `${t("execution.live_rounds.request_failed")}: ${round.error}`, "trace__error");
    rows.push(failed.item);
  }
  for (const call of groupCalls(round.calls)) {
    const row = event("tool", call.state, "");
    row.item.classList.add("live-rounds__call");
    row.title.append(mark(call.state), el("code", "live-rounds__tool", call.count > 1 ? `${call.tool} ×${call.count}` : call.tool));
    const state = call.state === "running" ? t("execution.live_rounds.working") : call.state === "failed" ? t("execution.live_rounds.call_failed") : t("execution.live_rounds.call_ok");
    row.title.append(el("span", "visually-hidden", ` ${state}`));
    const where = [call.node, meaningful(call.ms)].filter(Boolean).join(" · ");
    if (where) detail(row.item, where);
    rows.push(row.item);
    if (call.arguments != null && call.count === 1) rows.push(dataBlock("arguments", t("execution.trace.arguments"), call.arguments, call.cut));
    if (call.result != null && call.count === 1) rows.push(dataBlock("result", t("execution.trace.result"), call.result, call.cut, call.state));
    if (call.repeats != null && call.count === 1) {
      const note = event("note", "", "");
      note.line.remove();
      detail(note.item, t("execution.trace.repeat_note", { count: call.repeats }), "trace__meta").dataset.traceRepeatNote = "";
      rows.push(note.item);
    }
    for (const retry of call.retries ?? []) {
      const note = event("note", "", "");
      note.line.remove();
      detail(note.item, t("execution.trace.retry_note", { reason: retry.reason, pause: retry.pause, attempt: retry.attempt, of: retry.of }), "trace__meta").dataset.traceRetryNote = "";
      rows.push(note.item);
    }
    if (call.state === "ok" && call.result == null) {
      const back = event("result", "ok", "");
      back.line.remove();
      detail(back.item, t("execution.trace.result_returned"));
      rows.push(back.item);
    } else if (call.state === "failed" && call.result == null) {
      const back = event("result", "failed", "");
      back.line.remove();
      detail(back.item, call.error || t("execution.live_rounds.call_failed"), "trace__error");
      rows.push(back.item);
    }
  }
  if (round.progress) {
    const note = event("note", "", "");
    note.line.remove();
    const words = { round: round.progress.round, limit: round.progress.of };
    detail(note.item, round.progress.last ? t("execution.trace.progress_note_last", words) : t("execution.trace.progress_note", words), "trace__meta").dataset.traceProgressNote = "";
    rows.push(note.item);
  }
  if (round.state === "done" && !round.calls.length && !round.wrapUp) {
    const answer = event("answer", "", "");
    answer.title.append(t("execution.trace.final_answer_marker"));
    rows.push(answer.item);
  }
  return rows;
}

/**
 * Write what the pill says into it (`pillState`): its state, the words ("Live", "Paused", "Paused · 3 new rounds", "Finished · ..."), the hover
 * text and `aria-pressed`. The panel calls it on the pill of a paused Trace, which is not drawn again.
 * @param {HTMLButtonElement} button the pill (`[data-trace-live]`)
 * @param {{state: "live"|"paused"|"finished", fresh: number, pressed: boolean}} pill
 */
export function fillPill(button, { state, fresh, pressed }) {
  button.dataset.traceLive = state;
  button.setAttribute("aria-pressed", String(pressed));
  const words = state === "live" ? t("execution.trace.live") : state === "finished" ? t("execution.trace.paused_finished") : fresh > 0 ? plural("execution.trace.paused_new", fresh) : t("execution.trace.paused");
  button.lastElementChild.textContent = words;
  button.title = state === "live" ? t("execution.trace.live_help") : state === "finished" ? t("execution.trace.finished_help") : t("execution.trace.jump_live");
}

function roundRow(round, view, anchor) {
  const { state, model } = view;
  const item = el("li", "live-rounds__round trace__round");
  item.dataset.state = round.state;
  item.dataset.turn = String(round.turn);
  if (anchor) item.dataset.first = "";
  const body = el("details", "trace__details");
  body.open = state.open.has(round.turn) ? state.open.get(round.turn) : startsOpen(round);
  const head = el("summary", "trace__head-row");
  head.addEventListener("click", () => state.open.set(round.turn, !body.open)); // only what the user chose is kept: a round that was open while it worked closes when it is done
  const status = el("span", "trace__status");
  status.dataset.state = round.state;
  status.setAttribute("aria-hidden", "true");
  if (round.state === "done") status.append(icon("check"));
  else if (round.state === "failed") status.append(icon("x"));
  const title = round.wrapUp ? t("execution.live_rounds.final_answer", { reason: round.wrapUp }) : t("execution.live_rounds.round", { number: round.turn });
  const name = el("strong", "trace__roundname", title);
  if (anchor) name.append(el("span", "trace__anchor", ` · ${t("execution.trace.first_round")}`));
  head.append(status, name);
  const tools = [...new Set(round.calls.map((c) => c.tool))];
  if (tools.length) {
    const chips = el("span", "trace__chips");
    for (const tool of tools.slice(0, 3)) chips.append(el("span", "trace__chip", tool));
    if (tools.length > 3) chips.append(el("span", "trace__chip", `+${tools.length - 3}`));
    head.append(chips);
  }
  const right = el("span", "trace__numbers");
  if (round.state === "running") right.append(el("span", "live-rounds__status", t("execution.live_rounds.asking")));
  else if (round.state === "failed") right.append(el("span", "live-rounds__status", t("execution.live_rounds.request_failed")));
  else if (round.tokens != null) right.append(el("span", "live-rounds__status", t("execution.live_rounds.tokens", { count: round.tokens })));
  if (round.state !== "running" && meaningful(round.ms)) right.append(el("span", "live-rounds__status", meaningful(round.ms)));
  head.append(right);
  const list = el("ul", "trace__events");
  list.append(...events(round, model));
  body.append(head, list);
  item.append(body);
  return item;
}

/**
 * @param {object} view
 * @param {object[]} view.rounds normalised rounds (trace-model.js)
 * @param {{totalTokens?: number|null, durationMs?: number|null}} [view.totals]
 * @param {string} [view.model] the model of the step, when known
 * @param {string} [view.fallback] the line that says a fallback model answered (`fallbackLine`), shown above the rounds
 * @param {{system: string|null, user: string|null}|null} [view.prompts] the prompts, shown once above the rounds
 * @param {boolean} view.live the agent is working (or was, when the Trace was paused): the "Live" pill
 * @param {{state: string, fresh: number, pressed: boolean}} [view.pill] what the pill says (`pillState`); else Live or Paused by `state.paused`
 * @param {object} view.state {extra, query, kind, open: Map, paused}
 * @param {{onChange: () => void, onToggleLive: () => void}} view.handlers
 */
export function traceView({ rounds, totals = {}, model = "", fallback = "", prompts = null, live, pill = null, state, handlers }) {
  const root = el("section", "live-rounds trace");
  root.dataset.liveRounds = "";
  root.dataset.trace = "";
  root.setAttribute("aria-label", t("execution.trace.title"));
  const head = el("header", "trace__head");
  head.append(el("h3", "trace__title", t("execution.trace.title")));
  if (live) {
    // the switch between Live and Paused: only its click goes back to Live (card #574)
    const button = el("button", "trace__live");
    button.type = "button";
    button.append(el("span", "trace__dot"), el("span"));
    fillPill(button, pill ?? pillState({ paused: state.paused }));
    button.addEventListener("click", () => handlers.onToggleLive());
    head.append(button);
  }
  root.append(head);
  const sum = summarize(rounds, totals);
  const facts = [t("execution.live_rounds.rounds", { count: sum.rounds }), t("execution.live_rounds.calls", { count: sum.calls })];
  if (sum.failed) facts.push(t("execution.live_rounds.failed_calls", { count: sum.failed }));
  if (sum.tokens != null) facts.push(t("execution.live_rounds.tokens", { count: sum.tokens }));
  const { cached, share } = cachedSummary(rounds);
  if (cached != null) {
    facts.push(share != null ? t("execution.trace.cached_total", { count: number(cached), percent: share }) : t("execution.trace.cached", { count: number(cached) }));
  }
  if (sum.ms != null) facts.push(seconds(sum.ms));
  root.append(el("p", "live-rounds__facts trace__facts", facts.join(" · ")));
  if (fallback) {
    const notice = el("p", "live-rounds__facts trace__facts trace__fallback", fallback);
    notice.dataset.traceFallback = "";
    root.append(notice);
  }
  if (prompts) root.append(promptsBlock(prompts));

  const tools = el("div", "trace__tools");
  const search = el("input", "field__control trace__search");
  search.type = "search";
  search.placeholder = t("execution.trace.search_placeholder");
  search.setAttribute("aria-label", t("execution.trace.search_label"));
  search.value = state.query;
  search.dataset.traceSearch = "";
  search.addEventListener("input", () => {
    state.query = search.value;
    state.extra = 0;
    handlers.onChange({ focus: "search" });
  });
  const filter = el("select", "field__control trace__filter");
  filter.setAttribute("aria-label", t("execution.trace.filter_label"));
  filter.dataset.traceFilter = "";
  filter.append(new Option(t("execution.trace.filter_all"), "all"), new Option(t("execution.trace.filter_errors"), "errors"), new Option(t("execution.trace.filter_calls"), "calls"));
  filter.value = state.kind;
  filter.addEventListener("change", () => {
    state.kind = filter.value;
    state.extra = 0;
    handlers.onChange({ focus: "filter" });
  });
  tools.append(search, filter);
  root.append(tools);

  const visible = rounds.filter((round) => matches(round, state));
  const list = el("ol", "live-rounds__list trace__list");
  if (!rounds.length) {
    const none = el("li", "ef-panel__note trace__empty", live ? t("execution.trace.no_rounds_yet") : t("execution.trace.no_rounds"));
    none.dataset.traceEmpty = "";
    list.append(none);
  }
  else if (!visible.length) list.append(el("li", "ef-panel__note", t("execution.trace.no_match")));
  const arranged = arrange(visible, state.extra);
  for (const round of arranged.shown) list.append(roundRow(round, { state, model }, false));
  if (arranged.hidden > 0) {
    const item = el("li", "trace__more");
    const more = el("button", "button button--ghost button--sm", t("execution.trace.show_more"));
    more.type = "button";
    more.dataset.traceMore = "";
    more.addEventListener("click", () => {
      state.extra += arranged.more;
      handlers.onChange({ focus: "more" });
    });
    item.append(more);
    list.append(item);
  }
  if (arranged.first) list.append(roundRow(arranged.first, { state, model }, true));
  root.append(list);
  return root;
}
