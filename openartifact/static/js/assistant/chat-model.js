/* The conversation of the assistant panel (card #275), pure: what the transcript of `GET /api/assistant/sessions/{id}` becomes on screen, when
 * the page reads it again, which states the answers of the server mean. No DOM and no request here; `chat.js` draws and sends, a test calls
 * these with plain data.
 *
 * Every text in the transcript is the text of someone: the user, the model, a tool result (a card, a file, a comment, a run output). Nothing
 * here makes markup of it; `chat.js` shows it as text, and the answer of the assistant through the Markdown of `components/markdown.js`
 * (elements and text nodes only, never HTML). */

/** The tab's conversation (sessionStorage): the id of the active session. #274 extends the lifecycle around it (history, a deleted id). */
export const SESSION_KEY = "oa.assistant.session";

/** The two fixed messages of the confirmation. The model reads them; the panel shows the decision as the block, not as these words. */
export const CONFIRM_TEXT = "Yes, start it.";
export const DECLINE_TEXT = "No, do not start it.";

/** What `start_pipeline` answers without a confirmation (assistant/tools_start.py). */
const NEEDS_CONFIRMATION = "A start needs the user's confirmation";
const START_TOOL = "start_pipeline";
const SUMMARY_MAX = 80;
const VALUE_MAX = 28;

/** The notice of GitHub's limit among the notices of a session (assistant/notices.py), or null: `{ at, token }` where `at` is a Date, or null when GitHub did not say when. A notice whose time has passed is no notice any more. The window only shows it; a later notification can read the same field. */
export function githubLimit(notices, now = Date.now()) {
  const found = (notices ?? []).find((n) => n?.kind === "github_rate_limit");
  if (!found) return null;
  const at = found.resets_at ? new Date(found.resets_at) : null;
  if (at && !Number.isNaN(at.getTime())) return at.getTime() > now ? { at, token: Boolean(found.token) } : null;
  return { at: null, token: Boolean(found.token) };
}

export function readSession(storage) {
  try {
    return storage?.getItem(SESSION_KEY) || null;
  } catch {
    return null;
  }
}

export function writeSession(storage, id) {
  try {
    if (id) storage?.setItem(SESSION_KEY, id);
    else storage?.removeItem(SESSION_KEY);
  } catch {
    /* storage unavailable: the conversation just is not remembered */
  }
}

/** Whether a failed read means the conversation is gone (deleted, or never here): the tab then begins a new one without an error. */
export function isGone(error) {
  return error?.status === 404;
}

const clip = (text, max) => (text.length <= max ? text : `${text.slice(0, max - 1)}…`);

/** The cut arguments of a call as `key: value, key: value` in one short line; "" for none. Cut JSON that does not parse is shown as it is, shortened. */
export function summarizeArguments(args) {
  const text = String(args ?? "").trim();
  if (!text || text === "{}") return "";
  let parsed = null;
  try {
    parsed = JSON.parse(text);
  } catch {
    parsed = null;
  }
  if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
    const parts = Object.entries(parsed).map(([key, value]) => {
      const shown = typeof value === "string" ? value : JSON.stringify(value);
      return `${key}: ${clip(String(shown ?? ""), VALUE_MAX)}`;
    });
    return clip(parts.join(", "), SUMMARY_MAX);
  }
  return clip(text.replace(/\s+/g, " "), SUMMARY_MAX);
}

/** One value of cut arguments: from the JSON when it parses, else from the text up to the cut. */
function argument(args, key) {
  const text = String(args ?? "");
  try {
    const parsed = JSON.parse(text);
    const value = parsed?.[key];
    return value === undefined || value === null ? "" : String(value);
  } catch {
    const found = new RegExp(`"${key}"\\s*:\\s*"?([^",}]*)`).exec(text);
    return found ? found[1].trim() : "";
  }
}

/** What a confirmation block names: the card and (when the call names one) the pipeline. */
export function startTarget(args) {
  return { artifact: argument(args, "artifact"), pipeline: argument(args, "pipeline") };
}

/** The outcome of a start call: `{ ok: true, execution, pipeline }` or `{ ok: false, reason }` from the text the tool answered. */
export function startOutcome(result) {
  const text = String(result ?? "");
  try {
    const parsed = JSON.parse(text);
    if (parsed?.started === true) return { ok: true, execution: parsed.execution ?? "", pipeline: String(parsed.pipeline ?? "") };
  } catch {
    /* an error text */
  }
  return { ok: false, reason: text.replace(/^Error:\s*/, "") };
}

const isAsk = (item) => item.name === START_TOOL && typeof item.result === "string" && item.result.includes(NEEDS_CONFIRMATION);

/**
 * The transcript as the list the panel draws, in order. An item has a stable `key` (the panel keeps what it has drawn and adds the rest):
 *   `{ type: "user", text }`, `{ type: "assistant", text }`, `{ type: "tool", name, summary, arguments, result, ok }`.
 * A tool message belongs to the call it answers (the results come in the order of the calls). A tool call that asked for a start carries
 * `ask` = `{ target, state, outcome }`: `pending` (the run has ended and the user has not answered: Confirm and Decline show), `confirmed`
 * (with the `outcome` of the start the next run made, once there is one), `declined` or `ignored` (the user wrote something else). The two
 * fixed answers of the confirmation are not items: the block is their record.
 * @param {Array<{seq: number, role: string, text: string, tool_calls?: Array<{name: string, arguments: string, ok: boolean}>}>} messages
 * @param {string} status of the session
 */
export function buildItems(messages, status) {
  const items = [];
  const waiting = []; // the calls whose result has not come yet, in order (a transcript that is still being written ends with some)
  let open = null; // the ask that the next user message answers
  let answer = null; // the last answer of the question being read, the one that carries the number of the question
  let rounds = []; // the usage of the rounds of that question
  const close = () => {
    const sum = sumUsage(rounds);
    if (answer && sum.total > 0) answer.usage = sum;
    answer = null;
    rounds = [];
  };
  for (const message of messages ?? []) {
    if (message.role === "user") {
      close();
      waiting.length = 0; // a call that has no result by the time the user writes again never gets one (the run was cut off); it must not take a later result
      const answer = message.text === CONFIRM_TEXT ? "confirmed" : message.text === DECLINE_TEXT ? "declined" : null;
      if (open) {
        open.state = answer ?? "ignored";
        if (answer === "confirmed") open.awaiting = true;
        else open = null;
      }
      if (!answer) items.push({ key: `u${message.seq}`, type: "user", text: message.text });
    } else if (message.role === "assistant") {
      rounds.push(roundUsage(message));
      if (message.text.trim()) {
        answer = { key: `a${message.seq}`, type: "assistant", text: message.text };
        items.push(answer);
      }
      (message.tool_calls ?? []).forEach((call, index) => {
        const item = { key: `t${message.seq}-${index}`, type: "tool", name: call.name, summary: summarizeArguments(call.arguments), arguments: call.arguments, result: null, ok: call.ok };
        items.push(item);
        waiting.push(item);
      });
    } else if (message.role === "tool") {
      const item = waiting.shift();
      if (!item) continue;
      item.result = message.text;
      if (item.name !== START_TOOL) continue;
      if (open?.awaiting) {
        // the first start call of the run the confirmation began: its answer is the outcome the block shows
        open.outcome = startOutcome(message.text);
        open = null;
      }
      if (isAsk(item)) {
        item.ask = { target: startTarget(item.arguments), state: "pending", outcome: null, awaiting: false };
        open = item.ask;
      }
    }
  }
  if (status !== "running") close(); // a question that is worked on shows its number beside "Working", not under an answer that may not be the last
  for (const item of items) {
    if (!item.ask) continue;
    if (item.ask.state === "pending" && status === "running") item.ask.state = "waiting"; // not for a click while a run is on
    delete item.ask.awaiting;
  }
  return items;
}

/** What one message cost: `{ total, in, out, split }`. The sum of input and output where the provider gave the split, else the total of the round
 * (older rows, or a provider that gave only that) with `split` false; nothing (all 0) for a message that is no round or has no usage. */
export function roundUsage(message) {
  const num = (value) => (typeof value === "number" && Number.isFinite(value) && value > 0 ? value : 0);
  const known = typeof message?.prompt_tokens === "number" || typeof message?.completion_tokens === "number";
  if (known) {
    const inn = num(message.prompt_tokens);
    const out = num(message.completion_tokens);
    return { total: inn + out, in: inn, out, split: true };
  }
  return { total: num(message?.tokens), in: 0, out: 0, split: false };
}

/** The sum of usages: the split stays only when every round that counted has one (a mixed sum has no honest "in" and "out"). */
export function sumUsage(usages) {
  const counted = usages.filter((u) => u.total > 0);
  return {
    total: counted.reduce((sum, u) => sum + u.total, 0),
    in: counted.reduce((sum, u) => sum + u.in, 0),
    out: counted.reduce((sum, u) => sum + u.out, 0),
    split: counted.length > 0 && counted.every((u) => u.split),
  };
}

/** The usage of the question the transcript ends with: its rounds are the assistant messages after the last user message. */
export function questionUsage(messages) {
  const list = messages ?? [];
  let from = list.length;
  while (from > 0 && list[from - 1].role !== "user") from -= 1;
  return sumUsage(list.slice(from).filter((m) => m.role === "assistant").map(roundUsage));
}

/** What an `assistant.turn` event gives: `{ turn, usage }` for a finished round, null for the start of one, a failed one, or an event without a round number. */
export function eventUsage(data) {
  if (!data || data.state !== "finished" || data.error || typeof data.turn !== "number") return null;
  return { turn: data.turn, usage: roundUsage(data) };
}

/** Whether the rounds the events told are an unbroken run from round 1 (the numbers of a question count from 1): only then is their sum the sum of the rounds so far, and not a part of it. */
function unbroken(events) {
  for (let turn = 1; turn <= events.size; turn += 1) if (!events.has(turn)) return false;
  return true;
}

/** The number to show while a question is worked on: the rounds the events told (`Map` of round number to usage) or the transcript holds, whichever is more.
 * The events count only when they form an unbroken run from round 1; with a round missing (an event that was lost, a page opened mid-run) their sum would be a part of the real one that can beat the transcript, so the transcript is shown. */
export function liveUsage(events, messages) {
  const fromTranscript = questionUsage(messages);
  if (!unbroken(events)) return fromTranscript;
  const fromEvents = sumUsage([...events.values()]);
  return fromEvents.total >= fromTranscript.total ? fromEvents : fromTranscript;
}

/** A number with the thousands separator of the language (the default one for a code the browser does not know). */
export function formatCount(value, language) {
  try {
    return Number(value).toLocaleString(language);
  } catch {
    return Number(value).toLocaleString();
  }
}

/** The delay before the next read of a running session: a second at first, then slower (the run is long), at most three seconds. */
export function pollDelay(attempt) {
  return attempt < 5 ? 1000 : Math.min(3000, 1000 + (attempt - 4) * 500);
}

/** Whether a text is longer than the limit the options name (`message_max`, the system's own limit of a card body and a comment, card #429). The window never cuts a text to fit: it says so and holds Send. No known limit (the options are not read yet): nothing is judged here, the server decides. */
export function tooLong(text, max) {
  const limit = Number(max);
  return Number.isFinite(limit) && limit > 0 && String(text ?? "").trim().length > limit;
}

/** Whether Send is on: there is a text within the limit, no run is going and nothing is being sent. */
export function canSend({ text, running, sending, max }) {
  return Boolean(String(text ?? "").trim()) && !tooLong(text, max) && !running && !sending;
}

/** The line a finished session shows under its messages: `{ key, tone, detail }` (the `key` is the end of `assistant.chat.<key>`), or null when there is nothing to say. */
export function statusNote(status, error) {
  if (status === "done" && error) return { key: "answer_cut", tone: "warn" }; // the model stopped at its token limit: the answer is not whole
  if (status === "limit") return { key: "limit", tone: "warn" };
  if (status === "stopped") return error ? { key: "emergency_stopped", tone: "warn" } : { key: "stopped", tone: "quiet" };
  if (status === "failed") return error ? { key: "failed", tone: "error", detail: error } : { key: "failed_plain", tone: "error" };
  return null;
}

/**
 * What a refused request means: `{ key, detail }` with the end of the key `assistant.chat.<key>` of the text to show. 409 is "busy" unless the server names the emergency
 * stop; 422 is a message or a setup the server explains; a `404` is a conversation that is gone.
 * @param {{status?: number, detail?: string|null, message?: string}} error an ApiError
 */
export function describeFailure(error) {
  const status = error?.status ?? 0;
  const detail = typeof error?.detail === "string" ? error.detail : "";
  if (status === 409) return /emergency stop/i.test(detail) ? { key: "emergency" } : { key: "busy" };
  if (status === 404) return { key: "gone" };
  if (status === 422 && detail) return { key: "rejected", detail };
  return { key: "send_failed" };
}
