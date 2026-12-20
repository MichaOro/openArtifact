/* The emergency stop's state in the browser (ADR-076): one copy per page that the banner, the switch of the Executions page and
 * anything else subscribe to. It is read from `GET /api/settings/stop`, set with `PUT`, and follows `settings.changed` with a
 * `stop` part, so every open tab shows the same. */
import { request } from "../http.js";
import { peekShellState, takeShellState } from "../shell-state.js";
import { connectEvents, lastStreamStop, streamQuery } from "../tasks/events.js";

const URL = "/api/settings/stop";
let state = null;
const subscribers = new Set();
let connected = false;

function apply(next) {
  state = next;
  for (const subscriber of [...subscribers]) subscriber(state);
}

/** The state as last seen, or `null` before the first answer. */
export const currentStop = () => state;

/** Call `fn(state)` now (when there is a state) and at every change; returns the function that stops it. */
export function subscribeStop(fn) {
  subscribers.add(fn);
  if (state) fn(state);
  return () => subscribers.delete(fn);
}

/** Read the state (the page's first look, and a fresh count of running executions before a question). */
export async function loadStop() {
  apply(await request(URL));
  return state;
}

/** Switch STOP on or off; the server's answer (`aborted` says how many executions it ended) is the new state. */
export async function setStop(active) {
  apply(await request(URL, { method: "PUT", body: JSON.stringify({ active }) }));
  return state;
}

/** Start following the server (once per page): the first read, and what the event stream says; a reconnect reads again. */
export function followStop() {
  if (connected) return;
  connected = true;
  // the first HTML carried the state (shell-state.js) and its mark. The stream is opened with the mark: if the state changed between the HTML
  // and the stream, the server's first frame says so (a change after that is an event), so the first opening does not ask again. A reconnect never covers
  // (an event may have been missed meanwhile): it reads.
  const seed = takeShellState("stop");
  const mark = peekShellState("stop_mark"); // the stream reads it too, whoever opens it
  if (seed) apply(seed);
  const query = seed && mark ? `stop=${encodeURIComponent(mark)}` : "";
  let covered = false;
  connectEvents({
    onEvent: (type, data) => {
      if (type === "settings.changed" && data.stop) apply(data.stop);
    },
    onOpen: () => {
      if (covered) return void (covered = false);
      loadStop().catch(() => {}); // a missed event is repaired by the read
    },
    onClosed: () => {},
  });
  takeShellState("stop_mark");
  // the stream may have opened before this joined (another caller opened it): what it heard of the switch is the newer state, the server's first
  // frame among it, and the stream's opening (the one that onOpen would report) is then covered all the same
  const heard = lastStreamStop();
  if (query && heard) apply(heard);
  covered = Boolean(query) && streamQuery() === query;
}

/** For tests: forget everything. */
export function resetStop() {
  state = null;
  subscribers.clear();
  connected = false;
}
