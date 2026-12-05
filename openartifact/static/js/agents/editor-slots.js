/* The slots of the agent editor, in the order of the server's regions (openartifact/ui/regions/agent_editor.py). No DOM here, so a test can
 * read the lists: tests/test_agent_editor_slots.py compares them with the server's keys. The built-in parts have no module of their own (the
 * page's script builds what they need), so their parts do nothing; the modules other distributions add run after the built-in ones are set up.
 *
 * The facade `ctx` of a module: `root` (the editor), `agentRef` (the address of the agent), `tabs` (the tab bar: `select`, `setVisible`),
 * `t`, `request` (components/../http.js) and `panel(key)` (the tab panel element). A module may return a disposable; the editor ignores it. */
export const TABS_SLOT = "openartifact.agent-editor.tabs";
export const SECTIONS_SLOT = "openartifact.agent-editor.sections";
export const BUILTIN_TABS = ["prompts", "inputs", "limits", "versions"];
export const BUILTIN_SECTIONS = ["status", "options", "quick-test"];

/** Factories that draw nothing, one per built-in key: what `runSlot` needs to put the built-in parts in the order of the slot. */
export const noParts = (keys) => Object.fromEntries(keys.map((key) => [key, () => undefined]));
