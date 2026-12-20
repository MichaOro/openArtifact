/* What a page says about its screen, for the assistant when it asks (card #289, ADR-125 addendum). Static and small: the pages register their
 * readers at start, while the assistant itself (ui-context.js, an assistant chunk) loads only when the panel is opened, and reads them then. */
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
