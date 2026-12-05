/* The slots of the providers page, in the order of the server's regions (openartifact/ui/regions/providers.py). No DOM here, so a
 * test can read the lists: tests/test_page_modules.py compares them with the server's keys. */
export const SECTIONS_SLOT = "openartifact.providers.sections";
export const ROW_ACTIONS_SLOT = "openartifact.providers.row-actions";
/** The built-in block has no module: its page script is this one. */
export const BUILTIN_SECTIONS = ["providers"];
export const BUILTIN_ROW_ACTIONS = ["test", "refresh-models", "edit", "delete"];
