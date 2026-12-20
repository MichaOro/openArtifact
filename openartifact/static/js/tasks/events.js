/* Server-sent events client. The server sends named events; only the names in EVENT_TYPES get a listener here, any other one is
 * dropped by the browser. tests/test_event_contract.py checks that every name here is published, that every published name is here
 * (or server-only, with a reason) and that every name a page compares against is here.
 * EventSource reconnects by itself after a lost connection; events missed meanwhile are not
 * replayed, so every (re)connect calls onOpen so the caller can resync from the REST API. A refused
 * connection (the sign-in expired: 401) is not retried by the browser; onClosed tells the caller.
 * Every caller of the default URL shares ONE connection per page (the STOP banner of every page listens next to the page's
 * own code, and a browser keeps only six connections per host open across all tabs): the connection closes when the last
 * caller has gone. A custom URL gets a connection of its own.
 * A tab that stays hidden for a while (tasks/events-pause-model.js) closes the shared stream and opens it again when it is shown: the
 * callers stay registered, hear onOpen again (so they resync, as after any reconnect) and never onClosed because of the pause. A caller
 * that cannot resync passes keepOpen: while it listens the stream stays open in a hidden tab. */

import { createStreamPause } from "./events-pause-model.js";
import { checkSession } from "../wipe.js";

const EVENT_TYPES = ["task.created", "task.updated", "task.moved", "task.deleted", "board.resync", "board.lanes", "board.states", "board.labels", "board.lane_header", "board.sort", "run.updated", "execution.updated", "execution.deleted", "comment.created", "comment.updated", "comment.deleted", "task.questions", "executions.uncontrolled", "executions.acknowledged", "startup_findings.acknowledged", "startup_findings.changed", "activity.created", "artifact_fields.changed", "agents.changed", "providers.changed", "settings.changed", "graph.changed", "graph.contract_changed", "agent.tool_call", "agent.turn", "board.updated", "cards.rules.changed", "storage.cleaned", "credentials.changed", "definition.changed", "assistant.context_request", "assistant.turn", "notification.sent"];

/** The one connection of the page to the default URL: the source, who listens, and whether it has opened. */
let hub = null;

const isHidden = () => globalThis.document?.visibilityState === "hidden";

function openHub(url) {
  const shared = { source: null, listeners: new Set(), opened: false, failed: false, pause: null, onVisibility: null };

  function attach() {
    const source = new EventSource(url);
    shared.source = source;
    source.addEventListener("open", () => {
      shared.opened = true;
      for (const listener of [...shared.listeners]) listener.onOpen?.();
    });
    source.addEventListener("error", () => {
      if (source.readyState !== EventSource.CLOSED) return;
      shared.failed = true;
      for (const listener of [...shared.listeners]) listener.onClosed?.();
    });
    for (const type of EVENT_TYPES) {
      source.addEventListener(type, (event) => {
        let data;
        try {
          data = JSON.parse(event.data);
        } catch {
          return; /* ignore a malformed frame; the next resync repairs any drift */
        }
        for (const listener of [...shared.listeners]) {
          try {
            listener.onEvent(type, data);
          } catch (error) {
            console.error(error); // one caller that cannot read an event must not keep the others from hearing it
          }
        }
      });
    }
  }

  shared.pause = createStreamPause({
    hidden: isHidden,
    // a refused connection is not opened again by showing the tab (it would only be refused again); a caller that cannot resync holds the stream
    keepOpen: () => shared.failed || [...shared.listeners].some((listener) => listener.keepOpen),
    pause: () => {
      shared.source.close();
      shared.opened = false; // a caller that joins now hears it is open when the stream is back
    },
    resume: attach,
  });
  shared.onVisibility = () => shared.pause.sync();
  globalThis.document?.addEventListener?.("visibilitychange", shared.onVisibility);
  attach();
  shared.pause.sync(); // a page opened in a hidden tab
  return shared;
}

/** The connection whose closing the session was asked about. */
let asked = null;

/** A tab that becomes visible again asks whether its session is still good (a hidden tab can have been revoked meanwhile). Several
 * callers ask once: checkSession keeps one question in flight. Returns the function that stops listening. */
function watchVisibility() {
  const document = globalThis.document;
  if (!document?.addEventListener) return () => {};
  const ask = () => {
    if (document.visibilityState === "visible") checkSession();
  };
  document.addEventListener("visibilitychange", ask);
  return () => document.removeEventListener("visibilitychange", ask);
}

/**
 * @param {object} options
 * @param {(type: string, data: object) => void} options.onEvent
 * @param {() => void} options.onOpen called on every successful (re)connect (at once if the shared connection is already open)
 * @param {() => void} options.onClosed called when the connection failed for good and will not be retried
 * @param {boolean} [options.keepOpen] the caller cannot resync on a new connection: the stream stays open while the tab is hidden
 * @returns {() => void} disconnect function
 */
export function connectEvents({ onEvent, onOpen, onClosed: closedBy, keepOpen = false, url = "/api/events" }) {
  // A stream that closed for good may mean the session is gone (the server closes the stream of a revoked or expired one): the session is
  // asked once per connection however many callers hear of it (ADR-194).
  const closedOf = (connection) => () => {
    if (asked !== connection) {
      asked = connection;
      checkSession();
    }
    closedBy?.();
  };
  if (url !== "/api/events") return connectAlone({ onEvent, onOpen, onClosed: closedOf({}), url });
  const stopWatching = watchVisibility();
  hub ??= openHub(url);
  const shared = hub;
  const onClosed = closedOf(shared);
  const listener = { onEvent, onOpen, onClosed, keepOpen };
  shared.listeners.add(listener);
  if (keepOpen) shared.pause.sync(); // a paused stream opens again for it
  // a caller that joins late hears what it missed: the connection is open, or it was refused before this caller came
  if (shared.opened) queueMicrotask(() => shared.listeners.has(listener) && onOpen?.());
  if (shared.failed) queueMicrotask(() => shared.listeners.has(listener) && onClosed?.());
  return () => {
    stopWatching();
    shared.listeners.delete(listener);
    if (!shared.listeners.size) {
      shared.pause.stop();
      globalThis.document?.removeEventListener?.("visibilitychange", shared.onVisibility);
      shared.source.close();
      if (hub === shared) hub = null;
    } else if (keepOpen) shared.pause.sync(); // the one that held the stream has gone: a hidden tab starts its grace period
  };
}

function connectAlone({ onEvent, onOpen, onClosed, url }) {
  const source = new EventSource(url);
  source.addEventListener("open", onOpen);
  source.addEventListener("error", () => {
    if (source.readyState === EventSource.CLOSED) onClosed?.();
  });
  for (const type of EVENT_TYPES) {
    source.addEventListener(type, (event) => {
      try {
        onEvent(type, JSON.parse(event.data));
      } catch {
        /* ignore a malformed frame; the next resync repairs any drift */
      }
    });
  }
  return () => source.close();
}
