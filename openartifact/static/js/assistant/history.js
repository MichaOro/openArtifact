/* The history of the assistant panel (card #274, ADR-125 addendum): the old conversations as a list in the body of the panel.
 *
 * A button of the header (`data-assistant-history`) shows the list in place of the chat and, pressed again, the chat. A row is the cut first
 * message, a status mark, the date and how long ago; a click opens that conversation (`chat.open(id)`), the one of this tab is marked. A
 * finished conversation can be deleted, with a second step on the row (the button turns into "Delete" and "Cancel"); a running one has no button. The list is
 * read again when it is shown, when a conversation starts or a run ends (the event `assistantsessionchange` of chat.js) and, while it is
 * open and a conversation still runs (also one of another tab), every few seconds. "Load more" reads the next page by `offset`.
 *
 * "Clear history" (a trash button right of the heading, which grows to its words on hover) removes every finished conversation, also the
 * older ones that are not listed yet, after the app's confirmation window; a running one is kept. It is read first (all of them, the store keeps 50)
 * so the window can say how many go.
 *
 * Only the id of the tab's conversation is kept in the browser (`sessionStorage`, chat.js); nothing of the history is stored in
 * the browser (the persistent storage is reserved for the position of the docked window, card #277). Every text is shown as text, nothing sets `innerHTML`.
 * What the rows are is decided by `history-model.js` (pure, tested). */
import { icon } from "../components/icons.js";
import { ConfirmDialog } from "../components/confirm-dialog.js";
import { Modal } from "../components/modal.js";
import { request } from "../http.js";
import { plural, t } from "../i18n.js";
import { chat } from "./chat.js";
import { slots } from "./panel.js";
import { PAGE_SIZE, anyRunning, canDelete, clearable, hasMore, mergePage, relativeTime, rowTitle, statusMark, toMillis } from "./history-model.js";

const API = "/api/assistant/sessions";
const REFRESH_MS = 3000;
const root = document.documentElement;
const panel = document.querySelector("[data-assistant-panel]");

function make(tag, className = "", text = "") {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

/** How long ago as words ("5 minutes ago"); "" for a conversation of more than a week (the date says it). */
function ago(started) {
  const when = relativeTime(started, Date.now());
  if (!when) return "";
  return when.unit === "now" ? t("assistant.history.ago.now") : plural(`assistant.history.ago.${when.unit}`, when.count);
}

function dateOf(started) {
  const ms = toMillis(started);
  const date = new Date(ms ?? NaN);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(document.documentElement.lang || undefined, { day: "numeric", month: "short", year: "numeric" });
}

function mount() {
  const body = slots.body;
  const toggle = panel?.querySelector("[data-assistant-history]");
  if (!panel || !body || !toggle || !chat) return null;
  const newButton = panel.querySelector("[data-assistant-new]");

  // ── the structure ────────────────────────────────────────────────────────────
  const view = make("section", "assistant-history");
  view.hidden = true;
  view.setAttribute("aria-label", t("assistant.history.title"));
  const head = make("div", "assistant-history__head");
  const heading = make("h3", "assistant-history__heading", t("assistant.history.title"));
  const clearButton = make("button", "icon-button is-danger assistant-history__clear");
  clearButton.type = "button";
  clearButton.dataset.assistantHistoryClear = "";
  clearButton.hidden = true;
  clearButton.setAttribute("aria-label", t("assistant.history.clear"));
  clearButton.title = t("assistant.history.clear");
  clearButton.append(icon("trash"), make("span", "assistant-history__clear-label", t("assistant.history.clear")));
  head.append(heading, clearButton);
  const empty = make("p", "assistant-history__empty", t("assistant.history.empty"));
  empty.hidden = true;
  const list = make("ol", "assistant-history__list");
  const note = make("p", "assistant-history__note");
  note.setAttribute("role", "status");
  note.hidden = true;
  const more = make("button", "button button--ghost button--sm assistant-history__more", t("assistant.history.more"));
  more.type = "button";
  more.hidden = true;
  view.append(head, empty, list, note, more);
  body.append(view);

  // ── the state ───────────────────────────────────────────────────────────────
  const state = { shown: false, items: [], loaded: false, more: false, busy: false, confirming: null, token: 0, timer: 0 };
  const isOpen = () => root.dataset.assistant === "open";

  function showNote(text) {
    note.hidden = !text;
    note.textContent = text ?? "";
  }

  // ── drawing ──────────────────────────────────────────────────────────────────
  function drawRow(item) {
    const li = make("li", "assistant-history__item");
    const current = item.id === chat.sessionId();
    li.dataset.id = item.id;
    li.dataset.status = item.status;
    if (current) li.dataset.current = "true";
    const title = rowTitle(item, t("assistant.history.untitled"));
    const open = make("button", "assistant-history__open");
    open.type = "button";
    if (current) open.setAttribute("aria-current", "true");
    const mark = statusMark(item.status);
    const status = make("span", "assistant-history__status");
    status.dataset.tone = mark.tone;
    status.append(icon(mark.icon), make("span", "", t(`assistant.history.status.${mark.key}`)));
    const meta = make("span", "assistant-history__meta");
    const when = [dateOf(item.started_at), ago(item.started_at)].filter(Boolean).join(" · ");
    const stamp = make("time", "", when);
    stamp.dateTime = item.started_at;
    meta.append(status, stamp);
    if (current) meta.append(make("span", "assistant-history__current", t("assistant.history.current")));
    open.append(make("span", "assistant-history__title", title), meta);
    open.addEventListener("click", () => void openConversation(item.id));
    li.append(open);

    if (canDelete(item)) {
      const tools = make("span", "assistant-history__tools");
      if (state.confirming === item.id) {
        const sure = make("button", "button button--danger button--sm", t("common.delete"));
        const cancel = make("button", "button button--ghost button--sm", t("common.cancel"));
        sure.type = cancel.type = "button";
        sure.dataset.historyDeleteConfirm = "";
        sure.setAttribute("aria-label", t("assistant.history.delete_confirm", { title }));
        cancel.addEventListener("click", () => {
          state.confirming = null;
          draw();
          li.querySelector("[data-history-delete]")?.focus();
        });
        sure.addEventListener("click", () => void remove(item));
        tools.append(sure, cancel);
        queueMicrotask(() => sure.focus());
      } else {
        const del = make("button", "icon-button is-danger assistant-history__delete");
        del.type = "button";
        del.dataset.historyDelete = "";
        del.setAttribute("aria-label", t("assistant.history.delete", { title }));
        del.title = t("assistant.history.delete", { title });
        del.append(icon("trash"));
        del.addEventListener("click", () => {
          state.confirming = item.id;
          draw();
        });
        tools.append(del);
      }
      li.append(tools);
    }
    return li;
  }

  function draw() {
    list.replaceChildren(...state.items.map(drawRow));
    empty.hidden = !(state.loaded && !state.items.length);
    more.hidden = !(state.loaded && state.more && state.items.length);
    more.disabled = state.busy;
    clearButton.hidden = !clearable(state.items).count;
  }

  // ── reading ──────────────────────────────────────────────────────────────────
  function stopTimer() {
    window.clearTimeout(state.timer);
    state.timer = 0;
  }

  function scheduleRefresh() {
    stopTimer();
    if (state.shown && isOpen() && anyRunning(state.items)) state.timer = window.setTimeout(() => void refresh(), REFRESH_MS);
  }

  /** Read the first page again, as long as what is on screen (a deleted or ended conversation changes in place). */
  async function refresh() {
    const token = ++state.token;
    const limit = Math.min(Math.max(state.items.length, PAGE_SIZE), 200);
    try {
      const page = await request(`${API}?limit=${limit}&offset=0`);
      if (token !== state.token) return;
      state.items = page;
      state.more = hasMore(page, limit);
      state.loaded = true;
      showNote("");
    } catch {
      if (token !== state.token) return;
      if (!state.loaded) showNote(t("assistant.history.load_failed"));
    }
    draw();
    scheduleRefresh();
  }

  async function loadMore() {
    if (state.busy) return;
    state.busy = true;
    draw();
    const token = ++state.token;
    try {
      const page = await request(`${API}?limit=${PAGE_SIZE}&offset=${state.items.length}`);
      if (token !== state.token) return;
      state.items = mergePage(state.items, page);
      state.more = hasMore(page);
      showNote("");
    } catch {
      if (token === state.token) showNote(t("assistant.history.load_failed"));
    } finally {
      state.busy = false;
      draw();
      scheduleRefresh();
    }
  }

  // ── acting ───────────────────────────────────────────────────────────────────
  async function remove(item) {
    state.confirming = null;
    state.token += 1; // a read that is under way may still list it
    try {
      await request(`${API}/${encodeURIComponent(item.id)}`, { method: "DELETE" });
    } catch (error) {
      if (error?.status !== 404) {
        // 409: it started running in the meantime; anything else: the server could not do it. The list says what is true now.
        showNote(error?.status === 409 ? t("assistant.history.delete_running") : t("assistant.history.delete_failed"));
        await refresh();
        return;
      }
    }
    showNote("");
    state.items = state.items.filter((entry) => entry.id !== item.id);
    chat.release(item.id);
    draw();
    scheduleRefresh();
  }

  /** Ask, with the number of conversations that go, then remove every finished one. */
  async function clearHistory() {
    let all;
    try {
      all = await request(`${API}?limit=200&offset=0`);
    } catch {
      showNote(t("assistant.history.load_failed"));
      return;
    }
    if (!confirmClear) return;
    const { count, keepsRunning } = clearable(all);
    if (!count) {
      state.items = all;
      draw();
      return;
    }
    confirmClear.open({
      message: plural("assistant.history.clear_message", count),
      note: keepsRunning ? t("assistant.history.clear_running") : "",
      confirmLabel: t("assistant.history.clear"),
      onConfirm: async () => {
        state.token += 1; // a read that is under way may still list them
        await request(API, { method: "DELETE" });
        showNote("");
        const mine = all.find((entry) => entry.id === chat.sessionId());
        if (mine && canDelete(mine)) chat.release(mine.id); // the conversation of this tab is gone with the rest
        await refresh();
      },
      onClose: () => (clearButton.hidden ? toggle : clearButton).focus(),
    });
  }

  async function openConversation(id) {
    show(false);
    await chat.open(id);
    chat.focusInput();
  }

  // ── the view ─────────────────────────────────────────────────────────────────
  function show(on) {
    if (state.shown === on) return;
    state.shown = on;
    state.confirming = null;
    view.hidden = !on;
    toggle.setAttribute("aria-pressed", String(on));
    if (on) panel.dataset.view = "history";
    else delete panel.dataset.view;
    if (on) {
      showNote("");
      draw();
      void refresh();
    } else {
      stopTimer();
      state.token += 1;
    }
  }

  const clearDialog = document.getElementById("assistant-clear-modal");
  const confirmClear = clearDialog ? new ConfirmDialog(new Modal(clearDialog)) : null;
  clearButton.addEventListener("click", () => void clearHistory());
  toggle.addEventListener("click", () => show(!state.shown));
  // before chat.js clears the chat and focuses its input: an input in a hidden view takes no focus
  newButton?.addEventListener("click", () => show(false), true);
  more.addEventListener("click", () => void loadMore());
  // Escape goes back to the chat first (a question to confirm a delete is dropped before that), and only then closes the panel: the capture
  // runs before the panel's own handler, which leaves a key that is handled.
  panel.addEventListener(
    "keydown",
    (event) => {
      if (event.key !== "Escape" || event.defaultPrevented || !state.shown) return;
      event.preventDefault();
      if (state.confirming) {
        const id = state.confirming;
        state.confirming = null;
        draw();
        list.querySelector(`[data-id="${CSS.escape(id)}"] [data-history-delete]`)?.focus();
        return;
      }
      show(false);
      toggle.focus();
    },
    true,
  );
  document.addEventListener("assistantsessionchange", () => {
    if (state.shown) void refresh();
  });
  document.addEventListener("assistantpanelchange", (event) => {
    if (!state.shown) return;
    if (event.detail.open) void refresh();
    else stopTimer();
  });
  panel.dataset.history = "ready";
  return { show };
}

export const history = mount();
