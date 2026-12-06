/* The count-up of the live token number beside "Working" (pure, tested in tests/js/assistant-count-up.test.mjs).
 *
 * The real sum is always the one the page knows; the count-up only decides what is SHOWN on the way to it. The shown value never goes
 * above the target, never down, and ends exactly on it. The step follows the order of magnitude of the difference (ones up to 99, tens in
 * the hundreds, hundreds in the thousands, ...), so a big jump still reads as quick ticking and not as a blur of digits, and the whole
 * climb is short. With reduced motion the number jumps to the target and nothing is timed. */

/** The longest a climb takes, however big the difference. */
export const MAX_MS = 800;
/** The time of one step, so a small difference is over quickly. */
const TICK_MS = 20;

/** The size of one step for a difference: 1 up to 99, then a tenth of the order of the difference (10 for 100..999, 100 for 1000..9999, ...). */
export function stepFor(diff) {
  const digits = Math.floor(Math.log10(Math.max(1, diff))) + 1;
  return 10 ** Math.max(0, digits - 2);
}

/** How a climb from `from` to `to` goes: `{ step, ticks, duration }`; no duration when there is nothing to climb or motion is reduced. */
export function plan(from, to, reduced) {
  const diff = to - from;
  if (reduced || diff <= 0) return { step: 1, ticks: 0, duration: 0 };
  const step = stepFor(diff);
  const ticks = Math.ceil(diff / step);
  return { step, ticks, duration: Math.min(MAX_MS, ticks * TICK_MS) };
}

/** The value shown `elapsed` ms after the climb from `from` to `to` began. */
export function valueAt(from, to, elapsed, reduced) {
  const { step, ticks, duration } = plan(from, to, reduced);
  if (!duration || elapsed >= duration) return to;
  const done = Math.floor((Math.max(0, elapsed) / duration) * ticks);
  return Math.min(to, from + done * step);
}

/**
 * A counter that shows its value through `show(value)`. `set(target)` climbs from what is shown to the target (a target that is not above the shown value is
 * shown at once); a new target while it climbs carries on from the shown value. `reduced()` says whether motion is reduced.
 * `now`, `frame` and `cancel` are the clock and the scheduler (the page's own by default, a test's own otherwise).
 */
export function createCounter({
  show,
  reduced = () => false,
  now = () => performance.now(),
  frame = (run) => requestAnimationFrame(run),
  cancel = (handle) => cancelAnimationFrame(handle),
}) {
  let shown = 0;
  let from = 0;
  let to = 0;
  let began = 0;
  let handle = null;

  const put = (value) => {
    if (value === shown) return;
    shown = value;
    show(value);
  };
  const stop = () => {
    if (handle !== null) cancel(handle);
    handle = null;
  };
  const step = () => {
    handle = null;
    put(valueAt(from, to, now() - began, reduced()));
    if (shown < to) handle = frame(step);
  };

  return {
    value: () => shown,
    set(target) {
      stop();
      to = target;
      if (target <= shown || reduced()) {
        put(target);
        return;
      }
      from = shown;
      began = now();
      handle = frame(step);
    },
    reset() {
      stop();
      to = from = 0;
      shown = 0;
      show(0);
    },
    stop,
  };
}
