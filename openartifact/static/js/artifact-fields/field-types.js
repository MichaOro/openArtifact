/* The slot `openartifact.artifact-fields.field-types` (ADR-131, addendum 29): the field types other distributions add to the editor of the artifact
 * fields. Additive only: the built-in types are not parts of the slot. A part is a module whose default export `(ctx, config)` returns
 * `{value, label, base, preset?}` (see `cleanTypes` in model.js); the editor offers it after its own types, and choosing it makes the field of the
 * base type with the preset's settings (the kinds of the server stay text, number, boolean and choice). The page plans the slot once. */
import { runSlot } from "../registry.js";
import { cleanTypes } from "./model.js";

export const FIELD_TYPES_SLOT = "openartifact.artifact-fields.field-types";

/** The usable types the modules of the slot give, in the order of the slot (none without a manifest: nothing is imported). */
export async function planFieldTypes(ctx = {}, manifest = undefined) {
  const options = manifest === undefined ? { ctx } : { ctx, manifest };
  const results = await runSlot(FIELD_TYPES_SLOT, options);
  return cleanTypes(results.filter((part) => !part.failed).map((part) => part.value));
}
