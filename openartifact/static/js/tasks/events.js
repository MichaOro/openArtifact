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

import { peekShellState } from "../shell-state.js";
import { createStreamPause } from "./events-pause-model.js";

const EVENT_TYPES = ["task.created", "task.updated", "task.moved", "task.deleted", "board.resync", "board.lanes", "board.states", "board.labels", "board.lane_header", "board.sort", "run.updated", "execution.updated", "execution.deleted", "comment.created", "comment.updated", "comment.deleted", "task.questions", "executions.uncontrolled", "executions.acknowledged", "startup_findings.acknowledged", "startup_findings.changed", "activity.created", "artifact_fields.changed", "agents.changed", "providers.changed", "settings.changed", "graph.changed", "graph.contract_changed", "agent.tool_call", "agent.turn", "board.updated", "cards.rules.changed", "storage.cleaned", "credentials.changed", "definition.changed", "assistant.context_request", "assistant.turn", "notification.sent"];

/** The one connection of the page to the default URL: the source, who listens, and whether it has opened. */
let hub = null;

const isHidden = () => globalThis.document?.visibilityState === "hidden";

function openHub(url, query) {
  const shared = { query, lastStop: null, source: null, listeners: new Set(), opened: false, failed: false, pause: null, onVisibility: null };

  function attach() {
    const source = new EventSource(query ? `${url}?${query}` : url);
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
        if (type === "settings.changed" && data?.stop) shared.lastStop = data.stop; // for a caller that joins after it (lastStreamStop)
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

/**
 * @param {object} options
 * @param {(type: string, data: object) => void} options.onEvent
 * @param {() => void} options.onOpen called on every successful (re)connect (at once if the shared connection is already open)
 * @param {() => void} options.onClosed called when the connection failed for good and will not be retried
 * @param {boolean} [options.keepOpen] the caller cannot resync on a new connection: the stream stays open while the tab is hidden
 * @returns {() => void} disconnect function
 */
export function connectEvents({ onEvent, onOpen, onClosed, keepOpen = false, url = "/api/events" }) {
  if (url !== "/api/events") return connectAlone({ onEvent, onOpen, onClosed, url });
  // the first HTML says how the switch looked when it was written (its mark); whoever opens the stream first tells the server, which
  // answers with the state first if it has changed since (stop-state.js)
  const mark = peekShellState("stop_mark");
  hub ??= openHub(url, mark ? `stop=${encodeURIComponent(mark)}` : "");
  const shared = hub;
  const listener = { onEvent, onOpen, onClosed, keepOpen };
  shared.listeners.add(listener);
  if (keepOpen) shared.pause.sync(); // a paused stream opens again for it
  // a caller that joins late hears what it missed: the connection is open, or it was refused before this caller came
  if (shared.opened) queueMicrotask(() => shared.listeners.has(listener) && onOpen?.());
  if (shared.failed) queueMicrotask(() => shared.listeners.has(listener) && onClosed?.());
  return () => {
    shared.listeners.delete(listener);
    if (!shared.listeners.size) {
      shared.pause.stop();
      globalThis.document?.removeEventListener?.("visibilitychange", shared.onVisibility);
      shared.source.close();
      if (hub === shared) hub = null;
    } else if (keepOpen) shared.pause.sync(); // the one that held the stream has gone: a hidden tab starts its grace period
  };
}

/** The query the shared connection was opened with (`""` when the page carried no mark). */
export const streamQuery = () => hub?.query ?? "";

/** The newest state of the emergency stop the shared connection heard (the server's first frame among them), or `null`: for a caller that
 * joined after the connection opened and so did not hear it. */
export const lastStreamStop = () => hub?.lastStop ?? null;

/** Whether the shared connection has already opened (a caller that joins now missed its first frames). */
export const streamOpened = () => Boolean(hub?.opened);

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
