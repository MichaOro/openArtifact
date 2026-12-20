/* The start of the board, without the page: which requests go out at once and what is applied in which order. The page (main.js)
 * hands in the requests and the functions that show their answers. */

/** What is applied before the cards, in this order: the cards then come out sorted and in the chosen view. */
const BEFORE_CARDS = ["view", "states", "labels", "sort"];

/**
 * Send every request of the start now, in one turn: none of them needs another one's answer, only drawing does. When the parts of the page are
 * planned, the answers are applied in the order of `BEFORE_CARDS` (an answer that failed or cannot be shown is left out: the board then shows what
 * it has by default), then `draw` gets the request of the cards. A failing cards request is for `draw` to show (the board offers a retry).
 *
 * @param {{requests: Record<string, () => Promise<unknown>>, apply: Record<string, (answer: unknown) => unknown>, planned: Promise<unknown>, draw: (cards: Promise<unknown>) => Promise<unknown>}} options
 *   `requests` and `apply` are keyed by `view`, `states`, `labels`, `sort`; `requests` also has `cards`.
 * `requests.runs` and `apply.runs` are optional: the run summaries ask with the cards and are shown after them.
 * @returns {{started: Record<string, Promise<unknown>>, done: Promise<void>}} `started`: the requests in flight, `done`: after the cards are drawn
 */
export function startBoard({ requests, apply, planned, draw }) {
  const started = {};
  for (const name of [...BEFORE_CARDS, "cards", ...(requests.runs ? ["runs"] : [])]) {
    started[name] = requests[name]();
    started[name].catch(() => {}); // an answer that fails while the parts are still planned is not "unhandled": it is looked at below
  }
  const done = (async () => {
    await planned;
    for (const name of BEFORE_CARDS) {
      try {
        await apply[name](await started[name]);
      } catch {
        // left out: the classic view, no states, no labels, no sort rules
      }
    }
    await draw(started.cards);
    // the runs go out with the cards but never hold the drawing: their marks follow when they are there (the stream's first open reads them again)
    if (started.runs) started.runs.then(apply.runs, () => {});
  })();
  return { started, done };
}

/**
 * The stream opened for the first time: what the start asked for is not asked again (the cards are 600 KB). What the start could not read,
 * now or later, is asked once more through its function in `reloads`; a request without one (the personal settings) is not.
 *
 * @param {{started: Record<string, Promise<unknown>>}} start the answer of `startBoard`
 * @param {Record<string, () => unknown>} reloads
 */
export function recoverAtOpen({ started }, reloads) {
  for (const [name, reload] of Object.entries(reloads)) started[name]?.catch(() => reload());
}
