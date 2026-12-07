/* When a tab in the background lets go of the event stream, without a browser (tasks/events.js uses it; tests/js/events-pause-model.test.mjs).
 * A browser keeps only six connections per host open across all of its tabs, and every open tab holds one stream: with five or more
 * tabs open every other request of a page waits in the queue. A tab that has been hidden for a short time therefore closes its stream
 * and opens it again when it is shown; the callers stay registered and, on the new connection, resync from the REST API as they do after
 * any reconnect. Nothing here knows the stream or the page: what it needs is passed in. */

/** How long a tab stays hidden before its stream is closed: a short visit to another tab keeps the stream. */
export const HIDDEN_GRACE_MS = 15_000;

/**
 * @param {object} options
 * @param {() => boolean} options.hidden whether the tab is in the background now
 * @param {() => boolean} [options.keepOpen] whether something needs the stream even while hidden (a caller that cannot resync, a failed stream)
 * @param {() => void} options.pause close the stream
 * @param {() => void} options.resume open the stream again
 * @param {number} [options.graceMs]
 * @param {(fn: () => void, ms: number) => unknown} [options.setTimer]
 * @param {(id: unknown) => void} [options.clearTimer]
 * @returns {{sync: () => void, stop: () => void, readonly paused: boolean}} `sync` is called when the tab's visibility changed, a caller came or went
 */
export function createStreamPause({
  hidden,
  keepOpen = () => false,
  pause,
  resume,
  graceMs = HIDDEN_GRACE_MS,
  setTimer = (fn, ms) => globalThis.setTimeout(fn, ms),
  clearTimer = (id) => globalThis.clearTimeout(id),
}) {
  let timer = null;
  let paused = false;
  let stopped = false;
  const wanted = () => hidden() && !keepOpen();

  const cancel = () => {
    if (timer === null) return;
    clearTimer(timer);
    timer = null;
  };

  return {
    sync() {
      if (stopped) return;
      if (wanted()) {
        if (paused || timer !== null) return;
        timer = setTimer(() => {
          timer = null;
          if (stopped || !wanted()) return; // shown again, or something needs the stream, and no change was reported
          paused = true;
          pause();
        }, graceMs);
        return;
      }
      cancel();
      if (paused) {
        paused = false;
        resume();
      }
    },
    stop() {
      stopped = true;
      cancel();
      paused = false;
    },
    get paused() {
      return paused;
    },
  };
}
