/* The built-in tabs of Settings > Personal as the factories of the client slot `openartifact.settings.tabs` (ADR-131, addendum 20): one
 * per tab the server's region has, same keys (pinned by tests/test_page_modules.py). Each builds what the tab needs and loads it; a
 * factory is called by `runSlot` (registry.js) with the facade of the slot. */
import { AssistantPanel } from "./assistant-panel.js";
import { HandbookPanel } from "./handbook-panel.js";
import { RunLimitsPanel } from "./run-limits-panel.js";
import { RuntimesPanel } from "./runtimes-panel.js";
import { StoragePanel } from "./storage-panel.js";
import { BUILTIN_TABS } from "./personal-tabs.js";

export { TABS_SLOT } from "./personal-tabs.js";

/**
 * @param {{banner: object, tabs: object, fromHash: Function, readStorage?: Function, document?: Document}} deps the page's alert bar,
 *   its tabs, the function that names the tab the address asks for and the one that reads the storage status (it hands it to the forms and says in the banner when it cannot be read)
 * @returns {Object<string, Function>} the factory of each built-in tab, by its key; what a factory builds is kept in `panels`
 */
export function panelFactories({ banner, tabs, fromHash, panels = {}, readStorage, document: doc = globalThis.document }) {
  /** A tab the installation hides (ADR-131, addendum 19) has no panel in the page: nothing is built for it (`null`), the page skips it. */
  const at = (selector, make) => {
    const element = doc.querySelector(selector);
    return element ? make(element) : null;
  };
  const factories = {
    general: () => undefined, // the form of this tab is the page's own (the manifest `personal`)
    storage: () => {
      /** The Storage tab: its status is a scan of the database, so it is read when the tab is shown, not when the page opens. */
      panels.storage = at("[data-storage-panel]", (element) => new StoragePanel(element, { read: readStorage }));
      /** The forms of the tab need the status also when the layout hides the database section (no panel): then the page reads it, once. */
      let asked = false;
      tabs.whenShown("storage", () => {
        if (panels.storage) return panels.storage.ensure();
        if (asked) return;
        asked = true;
        readStorage?.().catch(() => {}); // the banner says it
      });
      return panels.storage;
    },
    execution: () => {
      /** The Execution tab: the run limits (read when the tab is first shown), one request with an explicit Save (their own endpoint, not the auto-saved personal settings). */
      panels.limits = at("#st-panel-execution", (element) => new RunLimitsPanel(element, { banner }));
      tabs.whenShown("execution", () => panels.limits?.ensure());
      return panels.limits;
    },
    runtimes: () => {
      /** The Runtimes tab is the operator's: the server renders it visible for the operator only (nothing changes after the first paint), its
       * status is read when the tab is opened, and an answer 403 (a role the page did not know) hides it again (`#runtimes` then opens General). */
      panels.runtimes = at(
        "[data-runtimes-panel]",
        (element) =>
          new RuntimesPanel(element, {
            banner,
            onAvailable: (available) => {
              tabs.setVisible("runtimes", available);
              if (!available) tabs.select(fromHash(), { notify: false });
            },
          }),
      );
      let asked = false;
      tabs.whenShown("runtimes", () => {
        if (asked) return;
        asked = true;
        panels.runtimes?.load();
      });
      return panels.runtimes;
    },
    assistant: () => {
      /** The Assistant tab: the definition of the assistant, one request with an explicit Save (its own endpoint). */
      panels.assistant = at("[data-assistant-settings]", (element) => new AssistantPanel(element, { banner }));
      tabs.whenShown("assistant", () => panels.assistant?.ensure());
      /** The Handbook section of that tab: the state, the one button that fetches the handbook and the fixed source. */
      panels.handbook = at("[data-handbook-panel]", (element) => new HandbookPanel(element, { banner }));
      tabs.whenShown("assistant", () => panels.handbook?.ensure());
      return panels.assistant;
    },
  };
  const keys = Object.keys(factories);
  if (keys.join() !== BUILTIN_TABS.join()) throw new Error(`personal-panels.js: the factories (${keys}) are not the built-in tabs (${BUILTIN_TABS})`);
  return factories;
}
