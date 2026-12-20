/* The modules' door to the registry of stored keys (ADR-194). The registry itself, with the class of every key, lives in theme.js (a
 * classic script: it must run in <head>, before any module, and a module cannot be loaded that way):
 *   pref     localStorage, a preference that survives a sign-out (theme, sidebar, view options);
 *   session  sessionStorage, what the person made or named (clipboard, board groups, last pipeline, dry-run card, assistant state);
 *            removed by a wipe (wipe.js).
 * A key is stored where its class says, whichever call is used; a key that is not registered is refused. Storage can be missing or throw
 * (private windows, blocked site data), so every read and write goes through here and fails quietly. */
const { keys, storage } = window.OpenArtifact;

export const KEYS = keys;
export const readStorage = storage.read;
export const writeStorage = storage.write;
export const removeStorage = storage.remove;

/** The registry's views of `sessionStorage` and `localStorage`, for code that takes a storage object (getItem, setItem, removeItem). */
export const sessionArea = storage.session;
export const prefArea = storage.pref;

/** The value stored as JSON, or null if there is none or it is unreadable. */
export function readJson(key) {
  try {
    return JSON.parse(readStorage(key));
  } catch {
    return null;
  }
}

export const writeJson = (key, value) => writeStorage(key, JSON.stringify(value));
