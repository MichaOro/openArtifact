# ADR-082: References by the id of a node, numbered placements, and the check before publishing

**Status:** Accepted  
**Date:** 2026-11-26  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-033](033-run-context.md) (a node can be named by its id), [ADR-070](070-versions-of-actions-and-pipelines.md) (publishing asks a check first)  
**Amended by:** [ADR-088](088-observe-mode.md), [ADR-101](101-plaintext-secret-warning-and-start-messages.md), [ADR-102](102-secrets-only-through-credentials.md), [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md), [ADR-144](144-the-syntax-of-code-is-checked-by-a-register-of-checkers-in-the-sandbox.md), [ADR-164](164-the-server-judges-each-reference-for-the-mapping-tab.md)  
**Implemented in:** `engine/context.py` (the id form, `NodeIndex.by_id`, `RunContext.entry_of`), `graph/placements.py`, `graph/preflight.py`, `api/graphs.py` (`GET …/check`, the publish body), `graph/repository.py` (`_numbered`, `placement_numbers`), `graph/readable_references.py`, `static/js/editor/reference-completion.js`, `reference-names.js`, `findings.js`, `publication-control.js`, `versions-tab.js`, `clipboard.js`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [API reference](../../guides/api-reference.md), [concepts](../../guides/concepts.md)

## 1. Context

A reference in a setting named a node by its **name**: `${(Fetch).output}`. Names are not unique, and the same action definition can be placed three
times in one pipeline, so three nodes carry one name: the reference failed with "ambiguous node name", and the nodes inside a definition shared one
result key, the latest run of any placement winning. A rename also broke every reference to the node. The edges of the graph already name nodes by
id; only the text did not.

## 2. Decision

- **A reference can name a node by its id:** `${node:<uuid>.output}`, `${node:<uuid>.data.key}` and every other field of the result. The name forms
  `${(Name).field}` and `${node.NAME.field}` keep working while the name is unique; nothing in stored text is migrated, and a context stored before
  ids answers an id by the name of the node (a context entry carries the `id` of the node that ran from now on).
- **The editor inserts the id and shows the name.** The reference list shows `(Fetch).output` and inserts `node:<uuid>.output`; typing a name finds the
  node, typing the id form works too. A field whose text holds ids shows a line under it, `Reads: …${(Fetch).output}`, with the names the nodes have
  now, so a rename shows at once and changes nothing. Where an input cannot hold a chip, the line under it is the readable form.
- **Results are kept per node id.** Two nodes of one name keep both results (the second gets the key `Name~<first 8 of its id>`); the context keeps
  one entry per node and the latest run of a node wins (the visits stay in the history; a run index is not offered). A placement of an action in a
  pipeline is a node with an id of its own, so one definition placed three times has three results of its own (ADR-083).
- **Placements are numbered.** When the same definition is placed more than once in a pipeline each placement is shown as `Name #n`: a new
  placement takes the **lowest free number** (a gap is filled), the others keep theirs, and the number is shown only while the definition is placed
  more than once there. The number is kept in the node (`config._number`, never a setting) and in a published version (`number`), and is only a label:
  references use ids. Neighbours, flow and editor show it.
- **A paste turns ids into the ids of the copies.** A copied node that holds `node:<old id>` of another copied node reads the copy after the paste;
  a reference to a node that was not copied stays as it is.
- **The check before publishing** (`graph/preflight.py`) reads the draft as data and runs nothing. For every setting of every node it looks at each
  `${…}`: a node by id or name, a card field, a secret, an input of the graph, a variable; and at the inputs a placement maps. **Errors** cannot work
  (a node or output that does not exist, a secret that does not exist, a required input without a value, an `${input.x}` the graph does not declare);
  **warnings** may (a node that is not in front of this one on every path, a variable only a script sets, a node of another action, an input
  mapped that the action does not declare). `GET /api/{pipelines|actions}/{id}/check` answers the findings. **Publish** asks the same: with findings
  the browser opens the confirmation window (as for a delete) that lists them, errors first and by the node's name, and publishes only after
  *Publish anyway* (red when there are errors); the API answers 409 `findings` with the list unless the body says `{"acknowledge": true}`.
  **Saving a draft never checks**: only what is published runs, so a draft may be wrong. The same module is what a later dry run asks.

## 3. Consequences

- A rename breaks nothing; the same action twice in a stage is addressable; an old pipeline runs unchanged.
- Raw text (API, MCP, an Execute Command's input) shows ids, not names; the editor's line under the field is the readable form.
- The check is static: a variable a script sets and a path that depends on data are warnings at most.
- Not built: a run index (an earlier run of a node), a chip inside a text field (a line under the field instead), a check of the guards.

## Addendum 1: how a numbered placement is written on its card

The number is the system's: it counts the placements of one definition in one pipeline (a copied stage in the same pipeline continues the count) and the
user cannot change it. On the card it comes **first and quiet** (`#4`, lighter and not larger than the name, secondary text colour), then the name:
`#4 Test: Code und HTTP`; a card without a number shows only the name. The name is **one line, cut with an ellipsis**, and the whole name (with its
number) is the tooltip; an action card draws its port labels (On Pass, On Error) inside its right edge, so it keeps room for them (`padding-right: 4rem`)
and the name stops before them. The node's window shows the number in front of the heading in the same quiet way; it is not part of the text that can be
edited. A node the user names is edited as a whole: the existing limit of 255 characters stands (the API refuses a longer name with 422; the owner
suggested about 200, and the larger limit that was already there is kept so no stored name becomes invalid). Menus, dialogs, the reference list and the
flow keep saying `Name #n`. `NodeView.nameParts` gives the two parts, `displayName` the whole.

## Addendum 2: the editor never shows an id

Storage, the API and MCP keep the id form `${node:<uuid>.field}`; that is unchanged. The user, however, never reads a uuid in the editor: every field that takes
references (mapping rows, the value of an output, the settings of the HTTP, Agent, Set, If/Switch, Artifact, GitHub, Postgres and SQLite nodes) shows
`${node:<name>.field}`, the name as the card shows it (`Test: Code und HTTP #4` for a numbered placement), and the reference list inserts that form. It is a way of
showing text, done by two pure conversions in the editor (`editor/reference-names.js`): **id to name** when a value is loaded, **name to id** when it is saved,
both through the nodes of the graph as they are now, so a rename changes the display and not the stored text. Names that nodes share carry `#1`, `#2` (addendum 4; they were
`(1)`, `(2)` before). A name that is ambiguous or names no node stays as typed (the publish check reports it). An id that no node has any more is shown as `(deleted node)` and goes
back to its own id on save: a save never destroys a reference. The old form `${(Name).field}` stays valid and is shown as written. The line *Reads: …* under a
field is gone, the field itself now says it. The check before publishing reads the draft as data and is not changed.

## Update (2026-11-28): secrets typed into a node

The check also warns about a secret written in plain text in a node (the value of a stored credential, known token shapes); see [ADR-101](101-plaintext-secret-warning-and-start-messages.md). They are warnings the owner confirms, like the others.

## Addendum 3 (2026-11-28): no id in a short text or a check message

Addendum 2 kept the id out of the fields; the same rule holds for every short text. The line under a card's name (an If node showed `${node:6780c646-86aa…` in the editor and in the execution view) is made from the config **as the user reads it**: `NodeView.caption(node, nodes)` and `subtitle(node, nodes)` convert the texts of the config with `displayConfig` (`editor/reference-names.js`, the same conversion as the fields) before the manifest's template or function runs, so the cut-off at 40 characters can no longer end in the middle of an id. The canvas passes its nodes (in the execution view these are the nodes of the run's frozen snapshot, so a run shows the names it had), the inspector the model's nodes. An id that no node has any more reads `(deleted node)`. The messages of the check before publishing name the node in the same way: `_Checker.readable` (`graph/preflight.py`) turns `${node:<uuid>.field}` in a message into `${node:<name>.field}` (the server makes the check text, the client the card text: two small conversions with one rule, each tested). Stored text, the API and MCP are unchanged. A test reads the manifests (no caption template writes an id form) and the two call sites.

## Addendum 4 (2026-12-01): one marker for every shared name

Names that nodes share are no longer told apart by a separate `(1)`, `(2)` in the reference list. Every node whose name another node of the graph shares carries the number of an action placed twice: `Code #1`, `Code #2`, `Artifact #1`. The number is `placement_number`, worked out in one place (`graph/placements.py` `numbers_of`: an action by its definition, any other node except a stage by its name, in the order of the nodes; nothing is kept for them), and the card title, the inspector, the neighbours, the flow, the reference completion and the conversions of addendum 2 all read it, so a unique name has no marker. `labelsFor` (`editor/reference-completion.js`) adds `#n` itself only for a shared label the server has not numbered yet (a node added since the last load). Stored references are ids and are untouched. The old shown form `${node:Name (1).field}` is not read any more: a text typed that way stays as typed and the check reports it; nothing stored is affected (see ADR-114, which makes the reference list the one place that offers names).

## Update (2026-12-06): one rule for the readable form `${node:<name>.field}`

Addendum 2 made the editor show and insert `${node:<name>.field}` and store the id, but only the controls that remembered to call the two conversions did so: the conditions window of an If node and the rows of a list of changes did not, so the list inserted a text that the application's own check then called malformed. The rule is now one rule with no place that can forget it. Storage, the API and MCP still keep the id; nothing in this update stores a name.

- **The editor.** `ReferenceNames` (`editor/reference-names.js`) converts a value of any shape (`displayValue`, `storedValue`: every text at any depth of a list or an object, the shape stays). `SettingControl` makes its input from the value as shown and sends the value with ids for every setting whose manifest says `references:`, whatever its control looks like; the conditions window shows its tree by names and saves it with ids through one converter (so a deleted node goes back to its own id); and `Editor#saveSetting`, the one place every setting passes, converts once more, so a control that forgets still sends ids. A place that offers suggestions but forgets is found by `tests/e2e/test_suggested_references_are_valid.py`, which takes the first node result each place offers, saves it and checks that the page sent the id, the check finds nothing malformed and the field shows the name again after a reload.
- **The server.** What a client other than the editor sends (an API call, MCP, an older page) is converted as well, by `graph/readable_references.py`: `labels_of` gives every node the name the editor writes (the definition name of an action, `#1`, `#2` for a shared name, the same rule as `labelsFor`), `resolve` writes a readable form that names **exactly one** node with the node's id. It runs when a node is saved (`GraphRepository.add_node`, `update_node`) and when a graph is read as content (`graph_of`, which the check, a publication, a dry run and a run read), so a draft saved before this update is published and run with ids too. A name that names no node, or two, is not converted: the check (`_Checker.check_node`, `reference_unknown_node`) and the hints of a save say which name it is and, for a shared name, which numbered names tell the nodes apart; it no longer says "malformed reference". The text of a `code` or `query` setting is never converted.
- **Why not leave it to the editor.** The server's check and the run are the ones that decide; a text the editor cannot have converted (written by an assistant, an import, an old page) would otherwise be accepted by the page that wrote it and refused by the check.
- The two implementations are held to one table, `tests/js/fixtures/readable-references.json`, read by `tests/test_readable_references.py` and `tests/js/reference-names.test.mjs`.

## Update (2026-12-06): the check reads the code of a node

With a runner, the check before publishing reads the code of Execute Command, Execute Command Tool and Code nodes as the node's language says: a syntax error is the error `code_syntax`; what could not be checked is a line of `notes` in the answer of `GET .../check`, never a finding. [ADR-144](144-the-syntax-of-code-is-checked-by-a-register-of-checkers-in-the-sandbox.md).
