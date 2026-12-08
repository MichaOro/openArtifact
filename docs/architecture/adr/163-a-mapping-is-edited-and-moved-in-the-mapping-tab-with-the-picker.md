# ADR-163: A mapping is edited and moved in the Mapping tab with the picker

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-161](161-a-mapping-goes-into-a-row-a-condition-a-change-a-file-or-a-new-output-field.md) (its "Not built" list: editing or moving a mapping; the rows of the details of a line, ADR-159, have an Edit button next to Remove)  
**Amended by:** —  
**Implemented in:** `openartifact/static/js/editor/mapping-edit-model.js` (`planEdit`, `placeOfOccurrence`, `entryOfOccurrence`, `openIdsFor`), `mapping-text-model.js` (`replaceOccurrence`), `mapping-edit.js` (`editReference`), `mapping-picker.js` (the `edit` mode), `mapping-details.js` (Edit), `canvas.js` (`#editReference`), `editor.js` (`#editMapping`), `openartifact/static/css/mapping-picker.css`, `openartifact/static/css/editor.css`, `openartifact/i18n/locales/*.json` (`editor.mapping_edit.*`, `editor.mapping_create.why_same`, `why_stale`), `tests/js/mapping-edit-model.test.mjs`, `tests/js/mapping-text-model.test.mjs`, `tests/js/mapping-history.test.mjs`, `tests/e2e/test_mapping_edit.py`; no migration, no route  
**Affected chapters:** [UI catalog](../../guides/ui-catalog.md), [Concepts](../../guides/concepts.md)

Builds on [ADR-159](159-a-mapping-is-removed-in-the-mapping-tab-and-the-change-can-be-undone.md) (remove, the history), [ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md) and [ADR-161](161-a-mapping-goes-into-a-row-a-condition-a-change-a-file-or-a-new-output-field.md) (the picker and the places). A mapping could be made and removed in the Mapping tab; to change one the user had to remove it and make it again, and a move to another place was two steps with a gap between them in which the mapping was gone.

## 1. Context

A mapping is one reference at one place of one setting. To change it is one of three things: another **value** at the same place, the same value at another **place**, or both. The pieces exist: `occurrencesOf` knows where each reference stands (node, setting, path, span), `removeOccurrence` cuts it out, `insertIntoPlace` puts a reference into a place and never overwrites, the history holds entries of several patches and checks each patch against what the setting holds now, and the picker already chooses a value and a place and shows the result before anything is written.

## 2. Decision

**Edit is a button on each row of the details of a line**, next to Remove, named `Edit <reference> in <node>, setting <setting>`. It opens the **same picker** in an edit mode: the title is *Edit a mapping*, the button is *Change* instead of *Map*. The picker opens on what the reference stands for:

- *From* is the node the reference names, the left tree is open to its value and has it chosen. A reference whose value the tree does not list (a free path below `data`) has none chosen; the picker says so and the reference stays as it is until another value is chosen.
- *To* is the node that holds the reference, and the right list has the **place** it stands in chosen and marked *current place*. The place is found from the occurrence (`placeOfOccurrence`): the setting for a text, the row for a `name = value` setting (the row whose line holds the span), the field of an Output or the part of a condition or a change by its path, the file place for the input files of a Code node. A reference in a setting that is no place (a node cannot map into it) has no current place: the picker says so, the reference may get another value in place, or move to a place.

The user may change the **value** (another entry of the tree, or another source node), the **place** (another place of the same node, or another node), or both. The *From* and *To* lists keep the two nodes of the mapping even when the node would not be offered for a new one. The result shows each place **before and after**: *Changed in <node>, setting <setting>* for a replacement; *Put into ...* and *Taken out of ...* for a move. Nothing is written before the button; Cancel, Escape, a press outside and any reload of the graph close the picker and leave nothing behind, and the focus goes back to the Edit button (or, when the panel was drawn again, to the line).

**What is written** (`mapping-edit-model.js` `planEdit`, pure; `mapping-edit.js` `editReference`, the write).

- *Another value, same place:* the reference is **replaced where it stands** (`replaceOccurrence`: exactly the characters of its span, the text around it and the rest of the value are as they were, the maximum length of the place is kept). One patch on one setting.
- *Another place:* the reference is **put into the new place first** (`insertIntoPlace`: into an empty place it is the whole value, into a place with text it is appended, never overwritten, the maximum length kept, a new row, line or Output field gets a name as in ADR-161) **and then taken out of the old one** (`removeOccurrence`, ADR-159). The reference that is written is the one chosen when the value was changed; when it was not, it is the one that stood there, **as it was spelt** (by id, by name in brackets or by key), not a form made from the tree.
- *Inside one setting* (two fields of one Output, two rows of the inputs) the two are **one patch**: the new place is worked out on the text that is left when the old reference is out. Into **another setting or another node** they are **two patches**, the new place first. Each patch goes out as one request through the editor's save path for settings, one setting per request (the server merges per key); the history entry holds both patches.
- *The same value in the same place* changes nothing: the button is off and the picker says so.

**Stale values.** The old place must still hold the reference where the line was read (the span is compared with the text now; a key with a leading underscore is never written). The new place is read as it is when the button is pressed, as for a new mapping, so what was typed there since is kept. The picker also hands the editor the values it showed as the result, and the editor refuses when what it works out now is not what was shown (the settings changed in between): nothing is written and the user is asked to look at the result again. After each write the setting is read back (the server normalises) and the history holds what the server kept.

**A refusal in the middle of a move.** If the second write is refused the first is **put back** at once (it is a write of its `before`): the reference stands where it was, nothing is in the history, and the picker shows why, with its choice kept. This is the safer of the two readings (the other would leave the reference in two places and tell the user to clean up). If putting the first back is refused too, the editor cannot undo what it did, so it **says the state in words** (*Only half moved: the reference is in <new place> and still in <old place> ...*), records the write that stays in the history so that **one Undo takes it out of the new place**, and closes the picker. Undo of a whole move writes the patches last first, so the old place is restored before the new place is cleared and the reference is in at least one place at every moment; a refusal during it is the case ADR-159 already covers (what was written can be done again, the rest can still be undone).

**After the change** the line of the changed reference (from the node of its value to the node that holds it) is selected again when it exists, with its details open and the focus on it; else the focus goes to the node that holds the reference. The notice says what happened (*Changed ... to ... in ...*, *Moved ... from ... to ...*) and has Undo.

**What does not change.** The Definition tab, the explorer and the text mapping; no connection of the flow is made or removed and no node is added; nothing is stored in the browser; no route, no migration. The history, its depth and its keys are those of ADR-159. Texts are in English and German (`editor.mapping_edit.*`).

## 3. Consequences

- A mapping can be changed in two clicks with the result seen first, and a move never leaves the mapping out of every place, in the browser or after a refusal.
- A move to another node is two requests and not one transaction: between them the reference is in both places, and only a refusal of the second request that also defeats the rollback leaves it so; that case is said in words and undone by one Undo.
- Moving a reference to the place it stands in is no change (for a place that makes a row or a field it is a move, as the place is new).
- The input files of a Code node have one place, which adds a line. A reference in them has that place as its current place, so a move into it from it is no change and a line cannot be reordered with this picker; a replacement of the file in place works.
- Not built: adding a node in the Mapping tab, the states of a broken or unfitting mapping (ADR-162 covers the broken ones), changing several references of one line in one step.
