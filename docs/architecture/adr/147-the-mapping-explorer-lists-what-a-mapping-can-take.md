# ADR-147: The mapping explorer lists what a mapping can take

**Status:** Accepted  
**Date:** 2026-12-07  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-054](054-node-kinds-as-yaml-manifests.md) (a manifest says what its kind leaves, with a text and a type for each value), [ADR-114](114-nested-references-suggestions-and-artifact-navigation.md) (the list of the suggestions is also the list of the explorer)  
**Amended by:** [ADR-151](151-the-explorer-says-when-a-value-is-there.md) (availability of each value for the node it is opened at, the id of the artifact and the loop values, a third way to open it), [ADR-154](154-the-artifact-node-reads-with-get.md), [ADR-177](177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md) (the explorer of a guard action lists the guard values as a root of their own)  
**Implemented in:** `openartifact/graph/manifest.py` (`ValueSpec`, `ValueType`, `RESULT_FIELDS`, `value_path`, `VariablesSpec.info`), `openartifact/graph/node_types.py` (`values`), `openartifact/graph/localize.py`, `openartifact/api/schemas.py`, `openartifact/graph/nodes/*.yaml`, `openartifact/i18n/locales/*.json` (`nodes.<kind>.values.*`, `editor.mapping.*`), `openartifact/static/js/editor/mapping-model.js`, `explorer-model.js`, `explorer.js`, `reference-completion.js`, `reference-suggest.js`, `canvas.js`, `editor.js`, `mock-chrome.js`, `openartifact/static/css/explorer.css`, `openartifact/templates/graph_editor.html`, `openartifact/templates/components/icons.html` (`tree`)  
**Affected chapters:** [Extending](../../guides/extending.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

A mapping field takes a reference such as `${node:Fetch.data.status}`. The suggestions list the references while someone types, but only as far as the typed
text leads, and a value had no text that said what it is. To map something a user had to know the path already. Two things were missing: one place that shows
**everything** a mapping can take, with a text and a type for each value, and a text for the values of **every** node kind, not only for those that happen to
have one.

## 2. Decision

**The manifest says what a kind leaves.** `result_fields` names which of the fixed fields of the result (ADR-072: `output`, `exit_code`, `outcome`,
`success`, `reason`, `error_kind`, `attempts`, `duration_ms`, `data`) the kind really sets. `result_data` and `result_files` accept, besides a bare name, an entry with
`path`, `info` and `type` (`text`, `number`, `flag`, `list`, `object`, `any`), and `variables` may carry an `info` per variable. The manifest check fails a
kind that leaves a value without a text or a type. The values reach the editor as `values` of `/api/node-types`; the German texts are the keys
`nodes.<kind>.values.<path>` of the locale files (the English text is the manifest's), applied by `localize.py` like the other node texts. All kinds of the
core carry the texts, in both languages, and a test compares every kind's `values` with what its candidates offer.

**One source for the suggestions and the explorer.** `candidatesFor` (`reference-completion.js`) stays the one function that knows what can be mapped; its
candidates now carry `info`, `valueType`, `origin`, the node and the contract. The suggestions and the explorer both read it, so they cannot differ; the
explorer only builds a tree from it (`mapping-model.js`, pure, tested with `node --test`) and changes nothing of how a reference is stored (the id) or shown (the name). A
click inserts the reference through `insertCompletion`, the helper the suggestions use.

**The explorer is one window for the editor.** It is a tree (`role="tree"`, arrow keys, Enter, Home and End, one roving tab stop) with a search line that finds nodes, paths
and texts. It is one window for the whole editor, not the dialog of a node: it can be opened at a node, kept open, and goes from node to node while the node dialogs
open and close. Without a preselected node nothing is selected. A click on a value puts the reference at the caret of the mapping field that has the focus
(the explorer's rows do not take the focus), and copies it when no field has it or the field takes only the card and the inputs (an agent's prompt).

**Where it is.** Docked beside the canvas with a splitter (arrow keys on it), undocked as a window that moves with the same moves as the assistant's window
(`assistant/dock-model.js`), and a sheet over the editor below 640 px. The node dialogs are modal and make the rest of the page inert, so while one is open the
explorer's element lives inside the topmost open dialog, at the place it had, and goes back when that dialog closes.

**It stores nothing.** Not its place, not its width, not its mode, not the last search: it belongs to the view and is closed and docked whenever the view is entered
(`pagehide` closes it). The sources use neither `sessionStorage` nor `localStorage`; a JS test reads the sources and a browser test checks the storage.

**Three ways to open it, one symbol.** The tree symbol (a tree is not a bell or an eye) is in the node's bar and in the header of the node's dialogs and opens the
explorer at that node; the node's context menu has the entry *Mapping explorer* (added by the editor, it is not a slot entry); the symbol under the "+" of the canvas
opens it with nothing selected. Each has a tooltip and an `aria-label` in English and German. The trigger, the output, the end and a stage have no symbol: they leave nothing to map.

**The pipeline editor is the same code.** In a pipeline the nodes are actions; an action leaves the outputs its definition declares as `data` of the node (ADR-083), so an
action that declares none is **not** in the tree, and a node without values answers "This node leaves nothing to map." when it is asked for.

## 3. Consequences

- A kind of a distribution adds its values with the same manifest keys and gets the explorer for them; a bare name still works for a value without a text, but the check asks for one.
- A change to what can be mapped is made once, in `candidatesFor` or the manifest, and both the suggestions and the explorer follow.
- The explorer cannot be remembered between visits by design; a user who wants it open opens it again.
- The golden files of the node kinds and of the assets change with it; there is no new route and no migration.

## 4. Update

**The kinds, from the symbol under the "+".** Opened with no node (the symbol under the "+"), the explorer lists after the nodes of the graph one root for **every kind the "+" menu offers in that editor**, each with the values a node of that kind would leave, with their texts and types (`kindRoots` in `mapping-model.js`; the values are those `candidatesFor` gives a node of the kind, so they cannot differ from the real ones). A kind that leaves nothing is listed with a text that says so, and a kind that links a definition (a pipeline node) says that the definition decides. Nothing in this catalogue has a reference: there is no node to refer to yet, so a click opens or closes a branch and puts nothing in a field. Opened at a node (its bar, its window, its menu) the explorer lists only what the graph has, as before; the catalogue is not kept: it is there as long as the explorer stays open from the "+".

**In front of a window that is open already.** The element is placed where it docks (in the slot beside the canvas) **before** it moves into the topmost open dialog, so that it keeps that place there. Opened from the symbol in a node window when it had not been open, it used to take the place of an element that was not laid out yet, a line below the visible page.
