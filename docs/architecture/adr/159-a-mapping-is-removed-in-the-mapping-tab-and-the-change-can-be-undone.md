# ADR-159: A mapping is removed in the Mapping tab and the change can be undone

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-158](158-in-the-mapping-tab-the-flow-is-inert-and-a-line-can-be-read.md) (the details of a line are no longer read only: each reference has a Remove button), [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) (the "Not built" list shrinks by removing a reference)  
**Amended by:** [ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md) (a mapping can be made in the Mapping tab; the history covers it)  
**Implemented in:** `openartifact/static/js/editor/mapping-text-model.js` (`removeOccurrence`, `textAt`, `setAt`), `mapping-history.js` (`MappingHistory`), `mapping-edit.js` (`MappingEdit`), `mapping-details.js` (Remove, `settingLabelOf`), `canvas.js` (`#removeReference`, Delete on a line), `editor.js` (`#showView`, the keys, `forget`), `openartifact/static/js/components/alert-bar.js` (a message may bring a button of its own), `openartifact/templates/graph_editor.html` (the Undo and Redo buttons), `openartifact/static/css/editor.css`, `openartifact/i18n/locales/*.json` (`editor.mapping_edit.*`), `tests/js/mapping-text-model.test.mjs`, `tests/js/mapping-history.test.mjs`, `tests/js/mapping-details.test.mjs`, `tests/e2e/test_mapping_remove.py`; no migration, no route  
**Affected chapters:** [UI catalog](../../guides/ui-catalog.md), [Concepts](../../guides/concepts.md)

Builds on [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) and [ADR-158](158-in-the-mapping-tab-the-flow-is-inert-and-a-line-can-be-read.md): the lines are read from the references in the settings, and a line can be selected. This is the first step that writes.

## 1. Context

A mapping is a reference such as `${node:ID.output}` in the text of a setting; a line of the Mapping tab is only a way of showing it. Changing a mapping is therefore changing that text, in the node that holds it. Until now the Mapping tab could only
read: to take a mapping away the user had to find the node, open its window, find the setting and cut the reference out of the text by hand.

The editor has no undo. A change of a setting is a request that the server answers, and the editor draws the answer; nothing remembers what was there before. A way to take a change back is what makes a removal in one click acceptable without a question each time.

## 2. Decision

**Removing a mapping removes one reference from one setting and nothing else.** The selected line's details have a **Remove** button on every row (a row is an occurrence, so a reference that stands twice in a field has two rows and only the chosen one goes). Remove
is the node's setting saved through the editor's one save path for settings (`#saveSetting`): one request, holding only that setting (`{config: {key: value}}`, the server merges per key), so no other setting of the node and no other node is written. The nodes, their places and
the connections of the flow are not touched. No question is asked: the notice that follows has the button that undoes it.

**How the text is cut** (`mapping-text-model.js`, pure, no DOM). The value is the stored value of the setting, ids and not names. The place of the reference comes from `occurrencesOf` (the one reading of the references, ADR-158): the way to the text inside the value (`path`: a text, a row of a list, a field of an object such as a condition or the value of an Output field) and the span in that text. The
value is read again at that place and the characters there must be the reference as it was read; if they are not, the value changed since and nothing is written (the user is told). Then exactly the characters of the reference are cut. Next to the cut at most one space goes: where the
reference had a space on both sides one of the two goes (words that were apart stay apart: `a ${x} b` is `a b`), and where it began or ended its row, its one space on the inner side (`Hello ${x}` is `Hello`, `ticket = ${x}` is `ticket =`). Nothing else is guessed: a word that touched the
reference still touches what is on the other side, nothing is added, and a comma or a new line is text and stays. When only white space is left the setting is stored as an empty text, which is what clearing the field in the node window stores. A row `name = value` keeps its name and its sign. Keys that start with an underscore (the draft's
mock and test cases, the placement number) are no settings and are never written.

**The history** (`mapping-history.js`, pure). The editor had none; this one covers the changes made in the Mapping tab and no other: an entry is `{label, patches: [{nodeId, key, before, after}]}`, the values as stored. Undo writes `before`, redo writes `after`, each through the same save path, and only when the setting
still holds what the patch expects: what was typed in a node window, or changed by another client or the assistant, since is never written over. A conflict writes nothing, says why, and drops that entry and every older one (they were made on top of a state that is not there any more); what could be done again is kept. An entry of several patches is checked
whole before its first write and written last patch first (undo) or first patch first (redo); if a later one is refused the patches that were written stay undone and the rest remains an entry of its own. After every write the setting is read back and that is what the next step expects, because the server may keep a setting in a normal form of its own
(an Output field with an empty value loses the key). The depth is 50 changes. The history lives in the memory of the editor only: nothing is stored in the browser, a reload forgets it, and it is cleared when the graph is replaced by a change from outside (another client or the assistant changed the draft, the graph
changed through a definition elsewhere, the Refresh of the notice).

**Where it works.** Only while the Mapping tab is shown, and the interface says so. Two buttons, **Undo** and **Redo**, stand beside the tabs while Mapping is shown and are off when there is nothing to do; their tooltip and the messages say that they cover changes made in the Mapping tab only. The keys are `Ctrl` or `Cmd` with `Z`, `Ctrl+Shift+Z`
and `Ctrl+Y`; they are taken while the Mapping tab is shown and no text is being edited (not in a field, not in a dialog or the explorer, a button may have the focus: the one just pressed). Switching to Definition hides the buttons and the notice with its button, and the keys do nothing there, so no key outside the Mapping tab changes behaviour. What a
node window or the Definition view does is not in the history; if it changes a setting that an entry expects, undoing that entry is refused as a conflict.

**The notice.** After a change the alert bar says what was removed ("Removed `${node:Fetch.output}` from Ask, setting URL.") with an **Undo** button, and after an undo what was undone with **Redo**; it is a live region, so a screen reader hears it. The alert bar's button can now belong to one message (`action`), and it is Retry again for every other message.

**Delete on a line.** A focused line with one reference removes it. A line with several does not guess: it selects the line, puts the focus on the first Remove of its details and says to pick one. There is no "remove all" and no question: a removal is one reference, and undo is one key.
After the last reference of a line went, the line and its selection are gone and the focus goes to the node that held the reference.

**The node window.** It is modal, so a line cannot be pressed while one is open; the window shows what the node holds when it is opened, so the text there has no reference after a removal and has it again after an undo. Text typed in a field and not left yet is saved before a mapping change is written (`flushDirty`).

## 3. Consequences

- The text mapping, the explorer, the Definition view and every key outside the Mapping tab are unchanged; the only shared piece that changed is the alert bar, which got an optional button action.
- The history protects against a change made in this browser. Against a change by another client that the editor has not heard of yet it cannot: the API has no version of a setting, so the check compares with what the editor holds. When the editor hears of such a change it reloads and clears the history.
- A setting that the server refuses in the shape the removal leaves is not changed and the user gets the server's reason. Known case: a Code node's *Input files*, where `name = ${node:...file:PATH}` loses its reference and `name =` is not a file; remove the line in the node window.
- A removal that empties the field is the same as clearing it by hand: the server's rules for an empty setting apply, and a refusal is shown as above.
- Not built: creating, changing or moving a mapping, the anchors, the picker, the states of a broken or unfitting mapping, adding nodes in the Mapping view, a way to undo moving or deleting a node (the history is generic, so these can join later).

## Update (2026-12-08): a mapping can be made

[ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md) adds making a mapping in the Mapping tab (an anchor, a drag, a picker). The history, Undo and Redo, the notice and the save path of this ADR carry it unchanged: a creation is one entry with one patch. The list under "Not built" shrinks by creating a mapping, the anchors and the picker.

## Update (2026-12-20): a step waits for every write of a setting that is on its way

"The node window" above says only that text typed in a field and not left yet is saved before a mapping change is written (`flushDirty`). The rule built is broader:

- **A step reads a setting only when no write of a setting is on its way, whoever sent it.** The steps of the Mapping tab are Remove, Edit, Create, Undo and Redo (`removeReference`, `editReference`, `createReference` and `step` of `MappingEdit`). Each begins with `flushDirty` (`persist-policy.js`), which saves the fields with unsaved text and then waits until nothing is on its way: the saves of a text field, the saves of a control that saves at once, a step of the Mapping tab, and a write that began while it waited. What the step reads after that is what the server kept; the history's check of "the setting still holds what the patch expects" no longer meets a value that a write on its way is about to replace.
- **What counts as a write on its way.** The editor's one save path of a setting, `Editor.#saveSetting`, tracks its write with `trackSave`: from the moment the request is sent until the node object the page holds has the answer, or the refusal is known. What it does after that (drawing the canvas, reloading the graph) is not tracked, because that may itself wait for the writes on their way and would then wait for itself.
- **Steps take effect in the order they were asked for.** `MappingEdit.#inOrder` starts a step when the step asked for before it has finished, whether that one succeeded or failed, so a step never reads what the one before it is still writing.
- **Consequence: a write that is never answered keeps the steps waiting.** A request that gets neither an answer nor a refusal stays in the tracked set, `flushDirty` does not return, and every later step of the Mapping tab (and the step after it, in order) waits behind it; nothing in these steps gives up on its own. The editor's other functions are not held by this.

The save path, the history, the notice and the keys are otherwise as written above.

