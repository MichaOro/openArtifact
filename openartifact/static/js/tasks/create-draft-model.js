/* The draft of a card that is being created, without the DOM. The rail's entries (Parent, Pipeline, Stage, Action, Fields, Pin) collect their values here
 * while the dialog is open; nothing is sent until the card is created, and then ONE request carries them all (`createPayload`). Closing the dialog drops the
 * draft. The files of the Workbench are kept beside it (workbench-draft-model.js) because they are sent after the card exists.
 * Pure: tests/js/create-draft-model.test.mjs. */
import { parentChoices } from "./parent-picker-model.js";

/** The id the rail's components know the card that is being created by (a saved card is known by its id; this one has none yet). */
export const NEW_CARD = "new-card";

/** A draft that holds nothing: a card created from it is the one the dialog made before the rail had these entries. */
export const emptyDraft = () => ({ parentId: null, target: { pipeline: null, stage: null, action: null }, fields: {}, pinned: false, files: [] });

/** The draft with this parent (`null`: none). */
export const withParent = (draft, parentId) => ({ ...draft, parentId: parentId || null });

/** The draft with this pipeline, stage and action (the rail's start target; a level that is not chosen is `null`). */
export const withTarget = (draft, target) => ({ ...draft, target: { pipeline: target?.pipeline ?? null, stage: target?.stage ?? null, action: target?.action ?? null } });

/** The draft with these field values changed: `{name: value}`, a value of `null` takes the field back to its default. */
export function withFields(draft, values) {
  const fields = { ...draft.fields };
  for (const [name, value] of Object.entries(values)) {
    if (value === null || value === undefined) delete fields[name];
    else fields[name] = value;
  }
  return { ...draft, fields };
}

/** The draft pinned or not. */
export const withPinned = (draft, pinned) => ({ ...draft, pinned: Boolean(pinned) });

/** The draft with this list of Workbench files (workbench-draft-model.js). */
export const withFiles = (draft, files) => ({ ...draft, files });

/** The draft as the rails of the dialog read a card: they show its field values and its pin. */
export const draftCard = (draft) => ({ id: NEW_CARD, fields: draft.fields, pinned: draft.pinned });

/** What the draft adds to the create request, by the names the API has (`TaskCreate`): only what was chosen, so an untouched draft adds nothing. */
export function createPayload(draft) {
  const payload = {};
  if (draft.parentId) payload.parent_id = draft.parentId;
  const { pipeline, stage, action } = draft.target;
  if (pipeline) {
    payload.pipeline_id = pipeline;
    if (stage) payload.stage_id = stage;
    if (action) payload.action_id = action;
  }
  if (Object.keys(draft.fields).length) payload.fields = { ...draft.fields };
  if (draft.pinned) payload.pinned = true;
  return payload;
}

/** The choices of the Parent list for a card that is being created: the same list as for a saved card (No parent first, then the cards of the board in
 * order) without the card itself and its descendants, which do not exist yet. */
export const parentChoicesFor = ({ cards, draft, noParentLabel, hueOf }) => parentChoices({ cards, selfId: null, blocked: new Set(), currentParentId: draft.parentId, noParentLabel, hueOf });

/** The title of the chosen parent, or `null` (none chosen, or the card is no longer on the board). */
export const parentTitleOf = (cards, draft) => cards.find((card) => card.id === draft.parentId)?.title ?? null;
