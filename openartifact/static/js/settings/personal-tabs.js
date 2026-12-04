/* The built-in tabs of Settings > Personal, in the order of the server's region `openartifact.settings.tabs` (openartifact/ui/regions/
 * settings.py). No DOM here, so a test can read the list: tests/test_page_modules.py compares it with the server's keys, and
 * `panelFactories` (personal-panels.js) refuses to run when its factories are not exactly these. */
export const TABS_SLOT = "openartifact.settings.tabs";
export const BUILTIN_TABS = ["general", "storage", "execution", "runtimes", "assistant"];
/* The blocks inside a tab (`openartifact.settings.sections`): the built-in ones have no module of their own (the factory of their tab
 * builds what they need), so their parts here do nothing; the keys are pinned against the server's by tests/test_page_modules.py. */
export const SECTIONS_SLOT = "openartifact.settings.sections";
export const BUILTIN_SECTIONS = ["storage-database", "handbook"];
