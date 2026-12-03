/* The assistant asks what is on the screen (card #289, ADR-125 addendum): the answer, on request only.
 *
 * Nothing is reported on its own. The server publishes `assistant.context_request` (the session id and a request id) when the running
 * session calls its tool `get_ui_context`; the tab that owns that session, and only while it is visible, reads its page through the readers
 * that the pages registered and sends ONE answer to `POST /api/assistant/sessions/{id}/ui-context`. The server takes it only for that
 * request id. A page names what it can say through `registerScreenReader`; what is not registered is not read, and no other window than the
 * application is ever looked at. */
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

/** How long a tab that has just started a conversation waits to learn its id (the server waits 5 s for an answer). */
const ID_WAIT_MS = 4000;
const ID_STEP_MS = 50;

/** The id of this tab's conversation. A fast model can ask for the screen before the answer of "start the conversation" has reached the tab
 * and the id is stored: a tab with no id yet waits a short while for it instead of dropping the request. */
async function ownSession() {
  for (let waited = 0; waited < ID_WAIT_MS; waited += ID_STEP_MS) {
    const id = readSession(window.sessionStorage);
    if (id) return id;
    await new Promise((resolve) => setTimeout(resolve, ID_STEP_MS));
  }
  return readSession(window.sessionStorage);
}

async function answer({ session_id: sessionId, request_id: requestId }) {
  if (!sessionId || !requestId) return;
  if (sessionId !== (await ownSession())) return; // the tab of this conversation answers
  if (document.visibilityState !== "visible") return; // a tab in the background does not
  try {
    await fetch(`/api/assistant/sessions/${encodeURIComponent(sessionId)}/ui-context`, {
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
