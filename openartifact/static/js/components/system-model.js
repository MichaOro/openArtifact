/* The decisions of the one window that reports what the system found (the executions it ended, ADR-106, and the findings of the start, card #295).
 * Pure: which sections are shown, how the window is titled, what closing acknowledges, and when the window opens, stays or closes. The window is
 * components/system-overlay.js; tests/js/system-model.test.mjs. The delay and the pages are decided once, in uncontrolled-model.js, and re-exported. */
import { ARM_MS, isArmed, mayShow } from "./uncontrolled-model.js";

export { ARM_MS, isArmed, mayShow };

/** The slot of the sections of the window (openartifact/ui/regions/system.py); the built-in ones are locked, so no manifest ever hides them. */
export const SECTIONS_SLOT = "openartifact.system.sections";

/** The sections, in the order they stand in the window. */
export const SECTIONS = ["executions", "findings"];

/** Which sections show (the ones with something unseen), whether one section is the whole window, and how many items there are. `order`
 * is the sections in the order they stand (the built-in ones, and those other distributions added: ADR-131, addendum 25). */
export function layoutOf(counts, order = SECTIONS) {
  const sections = order.filter((name) => (counts?.[name] ?? 0) > 0);
  const total = sections.reduce((sum, name) => sum + counts[name], 0);
  return { sections, single: sections.length === 1, total };
}

/** The key of the title and its count: one built-in section keeps its own title (as before), two or a section of another distribution share
 * the title of the whole window. */
export function titleOf(counts, order = SECTIONS) {
  const { sections, single, total } = layoutOf(counts, order);
  if (single && SECTIONS.includes(sections[0])) return { key: sections[0] === "executions" ? "uncontrolled.title" : "findings.title", count: total };
  return { key: "system.title", count: total };
}

/** Whether the close button and Escape acknowledge this section: the executions do (ADR-106 addendum 2), the findings never do (nor does a section of
 * another distribution unless it says so itself). A reflex must not acknowledge what the user did not read; a finding is acknowledged by its own buttons. */
export const closeAcknowledges = (section) => section === "executions";

/** The identity of an item in the window (an execution and a finding never share one). */
export const keyOf = (section, id) => `${section}:${id}`;

/** The keys that were not shown before. */
export const freshKeys = (shown, keys) => keys.filter((key) => !shown.has(key));

/**
 * What to do with the window: "open", "close" or "stay". `fresh`: how many listed items were never shown in this page. A window the user closed
 * (dismissed) does not come back because of an acknowledgement elsewhere, only for something new.
 */
export function decide({ total, isOpen, dismissed, fresh }) {
  if (total === 0) return isOpen ? "close" : "stay";
  if (isOpen) return "stay";
  return dismissed && fresh === 0 ? "stay" : "open";
}

/** Whether a section is shown now that was not before (the window then takes a deliberate click only after the delay again). */
export const appeared = (before, after) => after.some((name) => !before.includes(name));

/** Every call into a section of another distribution is isolated: what it throws is logged and does not reach the window. */
const guarded = (key, call, fallback) => {
  try {
    return call();
  } catch (problem) {
    console.error(`page-modules: ${SECTIONS_SLOT}/${key} failed`, problem);
    return fallback;
  }
};

/** A section another distribution added (its module returned `{items, load, render, onEvent?, acknowledgeOnClose?, closeAcknowledges?}`),
 * in the shape the window uses for its own: `name`, `root`, `items`, `count`, `load`, `render`, `onEvent`, `acknowledgeOnClose`. */
export function adopt(key, root, value) {
  return {
    name: key,
    root,
    get items() {
      return guarded(key, () => (Array.isArray(value.items) ? value.items : []), []);
    },
    get count() {
      return this.items.length;
    },
    closes: value.closeAcknowledges === true,
    async load() {
      try {
        await value.load?.();
      } catch (problem) {
        console.error(`page-modules: ${SECTIONS_SLOT}/${key} could not load`, problem);
      }
    },
    render: () => guarded(key, () => value.render?.(), undefined),
    onEvent: (type, data) => guarded(key, () => value.onEvent?.(type, data), undefined),
    acknowledgeOnClose: () => guarded(key, () => value.acknowledgeOnClose?.(), undefined),
  };
}
