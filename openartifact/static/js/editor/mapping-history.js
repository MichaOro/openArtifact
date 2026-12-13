/* The history of the mapping changes, without a DOM (ADR-159). The editor has no undo for its graph; this is a small one for the changes made in the Mapping tab and nothing else: an entry is
 * `{label, patches: [{nodeId, key, before, after}]}`, the values as they are stored. One change is one entry however many settings it touches.
 *
 * A patch is applied only when the setting still holds what the patch expects (`after` to undo it, `before` to do it again): whatever was changed since, in a node window, by another
 * client or by the assistant, is never written over. A whole entry is checked before its first write, so a change of several settings is applied whole or not at all as far as the
 * check can tell. When a patch cannot be applied the entry is dropped with everything that lies behind it on that side, because those entries were made on top of a state that is
 * not there any more. The history lives in the editor's memory only and is cleared when the graph is replaced from outside.
 *
 * It knows no page and no server: `io.read(nodeId, key)` gives `{found: false}` or `{found: true, value}` for what the setting holds now, `io.write(nodeId, key, value)` resolves to
 * null or to the reason the write was refused. The editor gives it the one save path of the settings. */

/** The most changes the history keeps. */
export const LIMIT = 50;

/** Whether two stored values hold the same: texts, numbers, lists and objects by what they hold, whatever the order of the keys of an object. */
function same(a, b) {
  if (a === b) return true;
  if (a === null || b === null || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => key in b && same(a[key], b[key]));
}

export class MappingHistory {
  /** @param {{limit?: number}} options `limit` how many changes are kept */
  constructor({ limit = LIMIT } = {}) {
    this.limit = limit;
    this.past = []; // entries that can be undone, the newest last
    this.future = []; // entries that can be done again, the next one last
    this.busy = false;
  }

  /** How many changes can be undone. */
  get size() {
    return this.past.length;
  }

  get canUndo() {
    return this.past.length > 0;
  }

  get canRedo() {
    return this.future.length > 0;
  }

  /** What undo would undo, as the entry was labelled (undefined when nothing). */
  get undoLabel() {
    return this.past.at(-1)?.label;
  }

  get redoLabel() {
    return this.future.at(-1)?.label;
  }

  /** Remember a change that was written: what could be done again is gone, the oldest change goes when there are more than the limit. The patches are copied. */
  record({ label, patches }) {
    this.past.push({ label, patches: patches.map((patch) => ({ ...patch })) });
    this.future = [];
    if (this.past.length > this.limit) this.past.splice(0, this.past.length - this.limit);
  }

  clear() {
    this.past = [];
    this.future = [];
  }

  /** Undo the newest change: `{status: "done", entry}`, `"empty"`, `"busy"`, `"conflict"` (with `reason` `"changed"` or `"gone"`) or `"refused"` (with `message`). */
  undo(io) {
    return this.#step(io, this.past, this.future, { expects: "after", writes: "before", reverse: true });
  }

  /** Do the change again that was undone last; the answers are those of `undo`. */
  redo(io) {
    return this.#step(io, this.future, this.past, { expects: "before", writes: "after", reverse: false });
  }

  async #step(io, from, to, { expects, writes, reverse }) {
    if (this.busy) return { status: "busy" };
    const entry = from.at(-1);
    if (!entry) return { status: "empty" };
    this.busy = true;
    try {
      const order = reverse ? [...entry.patches].reverse() : [...entry.patches];
      for (const patch of order) {
        const now = io.read(patch.nodeId, patch.key);
        if (!now.found || !same(now.value, patch[expects])) {
          from.splice(0, from.length); // this entry and every one behind it
          return { status: "conflict", reason: now.found ? "changed" : "gone", entry };
        }
      }
      const done = [];
      for (const patch of order) {
        const message = await io.write(patch.nodeId, patch.key, patch[writes]);
        if (message) {
          if (done.length) {
            // what was written stays written: it moves to the other side, what was not is the entry that is left
            const rest = entry.patches.filter((patch) => !done.includes(patch));
            from[from.length - 1] = { label: entry.label, patches: rest };
            to.push({ label: entry.label, patches: entry.patches.filter((patch) => done.includes(patch)) });
          }
          return { status: "refused", message, entry };
        }
        const stored = io.read(patch.nodeId, patch.key);
        if (stored.found) patch[writes] = stored.value; // the form the setting was kept in: what the next step in the other direction expects
        done.push(patch);
      }
      from.pop();
      to.push(entry);
      return { status: "done", entry };
    } finally {
      this.busy = false;
    }
  }
}
