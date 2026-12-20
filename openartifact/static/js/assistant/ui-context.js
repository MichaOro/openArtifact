/* The assistant asks what is on the screen (card #289, ADR-125 addendum): the answer, on request only.
 *
 * Nothing is reported on its own. The server publishes `assistant.context_request` (the session id and a request id) when the running
 * session calls its tool `get_ui_context`; the tab that owns that session, and only while it is visible, reads its page through the readers
 * that the pages registered and sends ONE answer to `POST /api/assistant/sessions/{id}/ui-context`. The server takes it only for that
 * request id. A page names what it can say through `registerScreenReader`; what is not registered is not read, and no other window than the
 * application is ever looked at. */
import { fetchChecked } from "../http.js";
import { sessionArea } from "../storage.js";
import { connectEvents } from "../tasks/events.js";
import { readSession } from "./chat-model.js";
import { buildReport } from "./ui-context-model.js";

const readers = new Set();

/** A page says what it shows: `reader()` returns `{ subject?, node?, texts? }` (see ui-context-model.js) or null. Returns a function that removes it. */
export function registerScreenReader(reader) {
  readers.add(reader);
  return () => readers.delete(reader);
}

/** The snapshot of this page now, from the registered readers. A reader that fails is skipped. */
export function readScreen() {
  const parts = [];
  for (const reader of readers) {
    try {
      parts.push(reader());
    } catch {
      /* one reader failing must not hide the rest of the screen */
    }
  }
  return buildReport({ pathname: window.location.pathname, title: document.title }, parts);
}

/** The chat panel says so when the tab has stored the id of the conversation it just started (assistant/chat.js). */
export const SESSION_STORED = "oa:assistant-session";

let latest = 0; // only the newest request is waited for: the server waits for one at a time

/** A fast model can ask for the screen before the answer of "start the conversation" has reached the tab and the id is stored. A tab with no
 * id yet waits for the panel to store it (no timer, nothing is read meanwhile) instead of dropping the request. */
function storedSession() {
  return new Promise((resolve) => {
    window.addEventListener(SESSION_STORED, () => resolve(readSession(sessionArea)), { once: true });
  });
}

async function answer({ session_id: sessionId, request_id: requestId }) {
  if (!sessionId || !requestId) return;
  const mine = ++latest;
  // the tab of this conversation answers: a stored id is compared at once (a stranger's is ignored here), a tab with none waits for it
  if (sessionId !== (readSession(sessionArea) ?? (await storedSession()))) return;
  if (mine !== latest) return; // a newer request has come meanwhile
  if (document.visibilityState !== "visible") return; // a tab in the background does not
  try {
    await fetchChecked(`/api/assistant/sessions/${encodeURIComponent(sessionId)}/ui-context`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ request_id: requestId, ...readScreen() }),
    });
  } catch {
    /* no answer: the tool waits out its time and says there is no screen context */
  }
}

connectEvents({
  onEvent: (type, data) => {
    if (type === "assistant.context_request") answer(data);
  },
});
