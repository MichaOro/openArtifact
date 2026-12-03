/* The conversation in the assistant panel (card #275, ADR-125 addendum): the list of messages in the body slot, the input in the footer slot.
 *
 * Transport is start and poll, no stream: the first message is `POST /api/assistant/sessions`, a later one `POST .../{id}/messages`; while the
 * session is `running` the page reads `GET .../{id}` (every second at first, then slower, `pollDelay`) and stops when the run is over or the
 * panel is closed. What the page shows is decided by `chat-model.js` (pure, tested); this file draws and sends.
 *
 * Every text is shown as TEXT: the user's and the tool lines' as text nodes, the assistant's answer through `renderMarkdown`
 * (components/markdown.js: elements and text nodes only, links to http(s) with `rel="noopener noreferrer nofollow"`). Nothing here sets
 * `innerHTML`.
 *
 * Extension points: `chat` (below) exposes `open(id)` (show a session of the history, card #274, `history.js`), `reset()` (a new conversation),
 * `release(id)` (that conversation was deleted), `focusInput()` and `sessionId()`; it tells `assistantsessionchange` on `document` when a conversation starts or
 * a run ends; the id of the tab's conversation is the `sessionStorage` key of `chat-model.js` `SESSION_KEY`. The phone layout (#276)
 * only changes the CSS of `.assistant-chat`. */
import { CopyButton } from "../components/copy-button.js";
import { renderMarkdown } from "../components/markdown.js";
import { icon } from "../components/icons.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { slots } from "./panel.js";
import {
  CONFIRM_TEXT,
  DECLINE_TEXT,
  buildItems,
  canSend,
  describeFailure,
  githubLimit,
  isGone,
  pollDelay,
  readSession,
  statusNote,
  tooLong,
  writeSession,
} from "./chat-model.js";

const API = "/api/assistant/sessions";
const root = document.documentElement;
const panel = document.querySelector("[data-assistant-panel]");

function make(tag, className = "", text = "") {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

function mount() {
  const body = slots.body;
  const footer = slots.footer;
  if (!panel || !body || !footer) return null;
  const newButton = panel.querySelector("[data-assistant-new]");

  // ── the structure ────────────────────────────────────────────────────────────
  const view = make("div", "assistant-chat");
  const log = make("ol", "assistant-chat__log");
  log.setAttribute("role", "log");
  log.setAttribute("aria-live", "polite");
  log.setAttribute("aria-label", t("assistant.chat.log_label"));
  const working = make("p", "assistant-chat__working");
  working.setAttribute("role", "status");
  working.hidden = true;
  working.append(make("span", "", t("assistant.chat.working")), make("span", "assistant-chat__dots"));
  const note = make("p", "assistant-chat__note");
  note.setAttribute("role", "status");
  note.hidden = true;
  const limit = make("p", "assistant-chat__limit");
  limit.setAttribute("role", "status");
  limit.hidden = true;
  view.append(log, working, note, limit);
  body.append(view);

  const form = make("form", "assistant-chat__form");
  const input = make("textarea", "field__control assistant-chat__input");
  input.rows = 2;
  input.setAttribute("aria-label", t("assistant.chat.input_label"));
  input.placeholder = t("assistant.chat.placeholder");
  const over = make("p", "assistant-chat__over", t("assistant.chat.too_long")); // a text over the limit is not cut: this says so, Send is held
  over.setAttribute("role", "status");
  over.hidden = true;
  const send = make("button", "button button--primary button--sm", t("assistant.chat.send"));
  send.type = "submit";
  const stop = make("button", "button button--ghost button--sm", t("assistant.chat.stop"));
  stop.type = "button";
  stop.hidden = true;
  const actions = make("div", "assistant-chat__actions");
  actions.append(stop, send);
  form.append(input, over, actions);
  footer.append(form);

  // ── the state ───────────────────────────────────────────────────────────────
  const state = {
    id: readSession(window.sessionStorage),
    status: "",
    error: null,
    messages: [],
    notices: [], // the small facts of the server (GitHub's limit), shown beside the conversation
    sending: false,
    failure: null, // the note of a refused request
    configured: panel.dataset.configured === "yes", // unknown until the shell has read the options: the input stays hidden
    loaded: null, // the id whose transcript is on screen
    attempt: 0,
    timer: 0,
    generation: 0, // a new conversation ends the answers of the old one
  };
  const isOpen = () => root.dataset.assistant === "open";
  const running = () => state.status === "running";
  const messageMax = () => panel.dataset.messageMax; // the system's limit of a text, read from the assistant's options (card #429): the input itself never cuts
  const drawn = new Map(); // key -> { signature, element }

  function showNote(text, tone) {
    note.hidden = !text;
    note.textContent = text ?? "";
    note.dataset.tone = tone ?? "";
  }

  function sync() {
    const busy = running() || state.sending;
    over.hidden = !tooLong(input.value, messageMax());
    send.disabled = !canSend({ text: input.value, running: running(), sending: state.sending, max: messageMax() });
    stop.hidden = !running();
    working.hidden = !busy;
    footer.hidden = !state.configured;
    if (newButton) {
      newButton.hidden = !state.id && !state.messages.length;
      newButton.disabled = busy;
    }
    const github = githubLimit(state.notices);
    limit.hidden = !github;
    if (github) {
      const when = github.at ? github.at.toLocaleString([], { dateStyle: "short", timeStyle: "short" }) : "";
      limit.textContent = github.at ? t("assistant.chat.github_limit", { time: when }) : t("assistant.chat.github_limit_unknown");
    }
    if (state.failure) showNote(t(`assistant.chat.${state.failure.key}`, { detail: state.failure.detail ?? "" }), "error");
    else {
      const finished = running() ? null : statusNote(state.status, state.error);
      showNote(finished ? t(`assistant.chat.${finished.key}`, { error: finished.detail ?? "" }) : "", finished?.tone);
    }
  }

  // ── drawing ──────────────────────────────────────────────────────────────────
  function drawAsk(item) {
    const ask = item.ask;
    if (ask.state === "waiting" || ask.state === "ignored") return null;
    const block = make("div", "assistant-ask");
    block.dataset.state = ask.state;
    if (ask.state === "declined") {
      block.append(make("p", "assistant-ask__text", t("assistant.chat.start_declined")));
      return block;
    }
    block.append(make("p", "assistant-ask__title", t("assistant.chat.start_title")));
    const facts = make("p", "assistant-ask__facts");
    facts.append(make("span", "", t("assistant.chat.start_card", { card: ask.target.artifact || "?" })));
    if (ask.target.pipeline) facts.append(make("span", "", t("assistant.chat.start_pipeline", { pipeline: ask.target.pipeline })));
    block.append(facts);
    if (ask.state === "pending") {
      const buttons = make("div", "assistant-ask__buttons");
      const confirm = make("button", "button button--primary button--sm", t("assistant.chat.confirm"));
      const decline = make("button", "button button--ghost button--sm", t("assistant.chat.decline"));
      confirm.type = decline.type = "button";
      confirm.dataset.assistantConfirm = decline.dataset.assistantDecline = "";
      confirm.addEventListener("click", () => {
        confirm.disabled = decline.disabled = true;
        void submit(CONFIRM_TEXT, { confirm: true });
      });
      decline.addEventListener("click", () => {
        confirm.disabled = decline.disabled = true;
        void submit(DECLINE_TEXT);
      });
      buttons.append(confirm, decline);
      block.append(buttons);
    } else {
      const outcome = ask.outcome;
      const line = make("p", "assistant-ask__text");
      line.setAttribute("role", "status");
      if (!outcome) line.textContent = t("assistant.chat.start_working");
      else if (outcome.ok) line.textContent = t("assistant.chat.start_done", { execution: outcome.execution, pipeline: outcome.pipeline });
      else line.textContent = t("assistant.chat.start_failed", { reason: outcome.reason });
      block.append(line);
    }
    return block;
  }

  function drawTool(item) {
    const li = make("li", "assistant-tool");
    const details = make("details", "assistant-tool__details");
    const line = make("summary", "assistant-tool__line");
    line.append(icon("chevron-right", "assistant-tool__chevron"), make("span", "assistant-tool__name", item.name));
    if (item.summary) line.append(make("span", "assistant-tool__summary", item.summary));
    const failed = item.ok === false;
    const mark = make("span", "assistant-tool__mark");
    mark.dataset.ok = String(!failed);
    mark.append(icon(failed ? "x" : "check"), make("span", "visually-hidden", (failed ? t("assistant.chat.tool_failed") : t("assistant.chat.tool_ok"))));
    line.append(mark);
    details.append(line);
    const full = make("div", "assistant-tool__full");
    if (item.arguments) full.append(make("p", "assistant-tool__label", t("assistant.chat.tool_arguments")), make("pre", "assistant-tool__text", item.arguments));
    if (item.result) full.append(make("p", "assistant-tool__label", t("assistant.chat.tool_result")), make("pre", "assistant-tool__text", item.result));
    details.append(full);
    li.append(details);
    if (item.ask) {
      const block = drawAsk(item);
      if (block) li.append(block);
    }
    return li;
  }

  function drawMessage(item) {
    if (item.type === "tool") return drawTool(item);
    const li = make("li", `assistant-msg assistant-msg--${item.type}`);
    if (item.type === "user") {
      li.append(make("p", "assistant-msg__text", item.text));
      return li;
    }
    const text = make("div", "assistant-msg__body");
    text.append(renderMarkdown(item.text));
    const copy = new CopyButton({ getText: () => item.text, label: t("assistant.chat.copy"), always: true });
    const tools = make("div", "assistant-msg__tools");
    tools.append(copy.status, copy.element);
    li.append(text, tools);
    return li;
  }

  function draw() {
    const items = buildItems(state.messages, state.status);
    const stick = body.scrollHeight - body.scrollTop - body.clientHeight < 96;
    const keep = new Set(items.map((item) => item.key));
    for (const [key, entry] of drawn) {
      if (!keep.has(key)) {
        entry.element.remove();
        drawn.delete(key);
      }
    }
    items.forEach((item, index) => {
      const signature = JSON.stringify(item);
      let entry = drawn.get(item.key);
      if (!entry || entry.signature !== signature) {
        const element = drawMessage(item);
        if (entry) entry.element.replaceWith(element);
        entry = { signature, element };
        drawn.set(item.key, entry);
      }
      if (log.children[index] !== entry.element) log.insertBefore(entry.element, log.children[index] ?? null);
    });
    sync();
    if (stick) body.scrollTop = body.scrollHeight;
  }

  // ── reading ──────────────────────────────────────────────────────────────────
  function stopPolling() {
    window.clearTimeout(state.timer);
    state.timer = 0;
  }

  function schedule() {
    stopPolling();
    if (!running() || !isOpen()) return;
    state.timer = window.setTimeout(() => void read(), pollDelay(state.attempt));
    state.attempt += 1;
  }

  /** Tell the history that the list of conversations may differ now (a new one, a run that ended). */
  function changed() {
    document.dispatchEvent(new CustomEvent("assistantsessionchange", { detail: { id: state.id } }));
  }

  function forget() {
    state.id = null;
    state.status = "";
    state.error = null;
    state.messages = [];
    state.loaded = null;
    state.generation += 1;
    state.attempt = 0;
    writeSession(window.sessionStorage, null);
    stopPolling();
  }

  /** Read the transcript of the current session and draw it; a session that is gone becomes a new conversation without a word. */
  async function read() {
    const id = state.id;
    if (!id) return;
    const generation = state.generation;
    try {
      const transcript = await request(`${API}/${encodeURIComponent(id)}`);
      if (generation !== state.generation) return;
      const before = state.status;
      state.status = transcript.status;
      state.error = transcript.error;
      state.messages = transcript.messages ?? [];
      state.notices = transcript.notices ?? [];
      state.loaded = id;
      if (!running()) state.attempt = 0;
      if (before === "running" && !running()) changed(); // the list of the history reads again when a run ends
    } catch (error) {
      if (generation !== state.generation) return;
      if (isGone(error)) {
        forget();
        draw();
        return;
      }
      state.attempt += 1; // keep trying with longer waits while the run goes on; a first load that fails says so
      if (state.loaded !== id) state.failure = { key: "load_failed" };
    }
    draw();
    schedule();
  }

  // ── sending ──────────────────────────────────────────────────────────────────
  async function submit(text, { confirm = false } = {}) {
    if (state.sending || running()) return;
    state.sending = true;
    state.failure = null;
    sync();
    const generation = state.generation;
    try {
      if (!state.id) {
        const created = await request(API, { method: "POST", body: JSON.stringify({ message: text }) });
        if (generation !== state.generation) return;
        state.id = created.id;
        writeSession(window.sessionStorage, created.id);
        window.dispatchEvent(new Event("oa:assistant-session")); // a screen request that came before this answer waits for it (ui-context.js)
        changed();
      } else {
        const body = confirm ? { message: text, confirm_start: true } : { message: text };
        await request(`${API}/${encodeURIComponent(state.id)}/messages`, { method: "POST", body: JSON.stringify(body) });
      }
      state.status = "running";
      state.attempt = 0;
      if (text !== CONFIRM_TEXT && text !== DECLINE_TEXT) input.value = "";
      state.sending = false;
      await read();
      body.scrollTop = body.scrollHeight;
    } catch (error) {
      state.failure = describeFailure(error);
      draw();
    } finally {
      state.sending = false;
      sync();
    }
  }

  async function stopRun() {
    if (!state.id || !running()) return;
    stop.disabled = true;
    try {
      await request(`${API}/${encodeURIComponent(state.id)}/stop`, { method: "POST" });
    } catch {
      /* the run may have ended by itself: the read below says */
    }
    stop.disabled = false;
    await read();
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (canSend({ text: input.value, running: running(), sending: state.sending, max: messageMax() })) void submit(input.value.trim());
  });
  input.addEventListener("keydown", (event) => {
    // Enter sends, Shift+Enter is a new line (and a key of an input method that is composing is no Enter)
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener("input", sync);
  stop.addEventListener("click", () => void stopRun());

  function reset() {
    if (running() || state.sending) return;
    forget();
    state.failure = null;
    for (const entry of drawn.values()) entry.element.remove();
    drawn.clear();
    draw();
    input.focus();
  }
  newButton?.addEventListener("click", reset);

  /** The conversation `id` was deleted: when it is the one of this tab the chat is empty and new, without moving the focus. */
  function release(id) {
    if (state.id !== id) return;
    forget();
    state.failure = null;
    for (const entry of drawn.values()) entry.element.remove();
    drawn.clear();
    draw();
  }

  /** Show a session by its id (the history of card #274 calls this). */
  async function open(id) {
    forget();
    state.id = id;
    writeSession(window.sessionStorage, id);
    state.failure = null;
    await read();
  }

  function focusInput() {
    if (!footer.hidden && isOpen()) input.focus({ preventScroll: true });
  }

  function opened() {
    if (state.id && (state.loaded !== state.id || running())) void read();
    else schedule();
    focusInput();
  }

  document.addEventListener("assistantpanelchange", (event) => {
    if (event.detail.open) opened();
    else stopPolling(); // polling goes on only while the panel is open
  });
  document.addEventListener("assistantconfigured", (event) => {
    const was = state.configured;
    state.configured = event.detail.configured;
    sync();
    // the input takes the focus the panel was given on opening, not one the user has put somewhere else
    if (state.configured && !was && (document.activeElement === panel || document.activeElement === document.body)) focusInput();
  });

  draw();
  if (isOpen()) opened();
  panel.dataset.chat = "ready";
  return { open, reset, release, focusInput, sessionId: () => state.id, running };
}

/** The chat of the panel (null on a page without it). */
export const chat = mount();
