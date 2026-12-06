/* The built-in parts of the two client slots of the shell (ADR-131, addendum 24), in the order of the server's regions
 * (openartifact/ui/regions/shell.py). No DOM here, so a test can read the lists: tests/test_page_modules.py compares them with the server's
 * keys, and `main.js` refuses to run when its factories are not exactly these. */
export const HEADER_TOOLS_SLOT = "openartifact.shell.header-tools";
export const BUILTIN_HEADER_TOOLS = ["language", "theme", "signout"];
export const MODULES_SLOT = "openartifact.shell.modules";
export const BUILTIN_MODULES = ["stop-banner", "system-overlay", "notifications", "assistant"];

/** `factories` itself when its keys are exactly `keys` (in that order), otherwise an error: a part added on one side only is a bug. */
export function checkParts(slot, factories, keys) {
  const found = Object.keys(factories);
  if (found.join() !== keys.join()) throw new Error(`main.js: the factories of ${slot} (${found}) are not the built-in parts (${keys})`);
  return factories;
}
