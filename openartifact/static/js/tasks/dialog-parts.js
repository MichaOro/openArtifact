/* The parts of the artifact dialog's slots (ADR-131, addendum 29): the ids of the two client slots, the keys of the built-in parts in the order of
 * the server's regions (openartifact/ui/regions/artifact_dialog.py; tests/test_artifact_dialog_slots.py compares them), and the plan of each slot,
 * made ONCE per page (a foreign module is imported there, not for every card the dialog shows).
 *
 * The server draws the tabs, the blocks and the footer of the dialog; a part that also has a module gets a function here: the default export
 * `(ctx, config)` returns `(task, element) => void`, which the dialog calls each time it draws a saved card (a tab's `element` is the panel
 * `#artifact-panel-<key>`, a section's the part's own `[data-artifact-section=<key>]`, or null when its template drew none). A function that
 * throws is logged and skipped; the dialog never breaks. */
import { planParts } from "./board-parts.js";

export const DIALOG_TABS_SLOT = "openartifact.artifact-dialog.tabs";
export const DIALOG_SECTIONS_SLOT = "openartifact.artifact-dialog.sections";
export const DIALOG_FOOTER_SLOT = "openartifact.artifact-dialog.footer";
export const RULES_TABS_SLOT = "openartifact.card-rules.tabs";

export const BUILTIN_DIALOG_TABS = ["details", "comments", "history"];
export const BUILTIN_DIALOG_SECTIONS = ["title", "labels", "body", "warning"];

/** The plans of the dialog's two client slots: `{tabs, sections}`, each the list `planParts` gives. */
export function planDialog(ctx, manifest = undefined) {
  return Promise.all([planParts(DIALOG_TABS_SLOT, BUILTIN_DIALOG_TABS, ctx, manifest), planParts(DIALOG_SECTIONS_SLOT, BUILTIN_DIALOG_SECTIONS, ctx, manifest)]).then(([tabs, sections]) => ({ tabs, sections }));
}

/**
 * Call the foreign parts of a plan for a card, in the order of the plan. `elementOf(key)` gives the element of a part (or null).
 * @param {{key: string, foreign: boolean, fn: Function|null}[]|null} parts
 * @param {object} task the card shown
 * @param {(key: string) => Element|null} elementOf
 * @param {string} slot for the log
 */
export function showParts(parts, task, elementOf, slot) {
  for (const part of (parts ?? []).filter((each) => each.foreign && each.fn)) {
    try {
      part.fn(task, elementOf(part.key));
    } catch (problem) {
      console.error(`${slot}/${part.key}: a part failed and is skipped`, problem);
    }
  }
}
