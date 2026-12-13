# ADR-154: The Artifact node has a second shape of settings, and its first operator, Get, reads a card

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-111](111-artifact-node-changes-cards.md) (the node has two shapes of settings; the new shape reads), [ADR-055](055-comments-on-artifacts.md) (Get comments of the new shape may name another card), [ADR-147](147-the-mapping-explorer-lists-what-a-mapping-can-take.md) (new result values and files)  
**Amended by:** [ADR-155](155-the-artifact-node-creates-and-removes.md)  
**Implemented in:** `openartifact/graph/nodes/artifact.yaml`, `graph/artifact_operations.py` (the table of what is offered, `problem`), `graph/preflight.py` (`check_artifact`), `engine/artifact_runner.py` (the dispatch on `operation`), `engine/artifact_card_runner.py` (`run_card_operation`), `engine/context.py` (`RunView.keeps_files`), `engine/runner.py`, `engine/dry_run.py`, `engine/executors.py`, `tasks/node_gateway.py` (`NodeArtifacts.read`), `static/js/editor/view-functions.js` (`artifact_summary`), `graph/manifest.py` (`CLIENT_FUNCTIONS`), `i18n/locales/*.json`, `tests/test_artifact_node_get.py`, `tests/test_artifact_node_shapes.py`, `tests/js/artifact-node-shapes.test.mjs`, `tests/fixtures/artifact-stored-configs.json`; no migration, no route  
**Affected chapters:** [execution nodes guide](../../guides/execution-nodes.md)

Builds on [ADR-153](153-a-setting-may-depend-on-two-settings-and-a-kind-may-have-two-shapes.md), which gives the manifest what a kind with two shapes needs.

## 1. Context

The Artifact node chooses a resource and then an operation, and it can only read comments. The body, the title, the labels, the status, the lane, the parent, an artifact field and the pin of a card cannot be read, so an
action cannot fetch a body, change it and hand it back. The wish is an order Operator, Resource, what the pair needs, one operation for each node, for the run's own card or for another one; the settings that exist
stay for the nodes that have them, and no existing node runs differently. This step builds the order and the operator *Get*. Writing (Create, Update, Remove, Archive, Delete) comes in later steps and is not offered.

## 2. Decision

**Two shapes in one manifest, told apart by `operation`.** The old keys (`resource`, `operation`, `target`, `target_card`, `changes`, `allow_delete`, `limit`, `max_chars`, `max_total`, `text`) are not changed. `operation` has no default
any more: a node whose `operation` has a value is of the first shape and is run by the code it always was; a node whose `operation` has none is of the second shape. Every node that was ever stored has an operation (a
published version holds the effective config), so every stored node keeps its shape; a node that was added and never configured used to be "Get comments, newest 20" and is now the second shape's default (Get, Comment, Newest, 20), which reads
the same. `resource` keeps its default, because it only filters the choice in the editor and nobody reads it. `run_artifact` decides first, and nothing of the first shape's code is edited. The settings of the second shape are new keys (`operator`, `object`,
`range`, `count`, `chars`, `total`, `field_name`, `which_card`, `card_number`); each is drawn only while `operation` is not set (the `null` and `and` of ADR-153), the old ones only while it is (so a node shows one shape). A node of the second shape never
reads a setting of the first, and the other way round: leftovers such as an `allow_delete` stored on an Add comment node are read by nobody, as before.

**Get, for the resources Body, Title, Comment, Label, Status, Lane, Parent, Artifact field, Pin.** The table of what is offered is `graph/artifact_operations.py` (`OFFERED`); the manifest's `options_by` is held equal to it by a test and the run and the check read it.
The card is the run's own or another by number (`which_card`, `card_number`; a reference may give the number). One call, `NodeArtifacts.read`, reads what the node needs; an archived card is read like any other (only writing refuses it).

| Resource | `output` | `data` |
|---|---|---|
| Body | the text | `body`, `number` |
| Title | the title | `title`, `number` |
| Comment | the transcript, "No comments yet" | `comments`, `count`, `left_out` (as *Get comments*; *Newest* with *How many*, or *All*: all that fit the same limits, `chars` and `total`) |
| Label | "bug, ui" or "No labels" | `labels` (names), `count`, `number` |
| Status | the status | `status`, `number` |
| Lane | the lane | `lane`, `number` |
| Parent | "#42 Title" or "No parent" | `parent` (the number as text, `""` for none), `number` |
| Artifact field | the value as text | `field`, `value` (any), `number`; a field without a value reads as its default |
| Pin | "Pinned" or "Not pinned" | `pinned`, `number` |

Every path has a text and a type for the explorer in English (the manifest) and German (`nodes.artifact.values.data.*`).

**A long text is a file, never cut.** The data of a node is held to the document bound of [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md) (16 KiB). A body (or a text field) over it becomes the file `card_body.md` (`card_value.md`) of the node,
`data.body` holds the marker, `${node.NAME.data.body}` is the whole text ([ADR-146](146-a-long-text-is-handed-over-as-text.md)) and `${node:ID.file:card_body.md}` the file; the step carries a note that says so, and the kind declares `produces_files` and the two names. `output`
is the text capped at 4 KiB as for every node. Where a run keeps no files (the action a guard runs, a run with no execution: `RunView.keeps_files`), a text that would need a file fails the node and says so. A text longer than one file may be fails the same way. The card of a run is 2 MiB at most
(a run is not started with more; it was 40 KiB until 2026-12-12), so a body over 16 KiB is read from the own card as it is from another card (as a file of the node, up to the size of one file).

**Refusals in plain words.** No number, a number that is no number, a card that does not exist ("There is no card #8", "The card of this run does not exist"), a field that is not named or not there (with the names there are), an operator or resource that is not offered, the own card that is deleted when the run ends. The check before
publication says the ones the settings decide alone (`artifact_invalid`).

**Effect and dry run.** A kind says `when_unset: operator, reading Get`: every Get is read, so the dry run runs it for real; the old operations decide as before and the writes are skipped.

**The editor.** The caption is the function `artifact_summary`: for a node of the first shape the words it always had (also in German), for the second `Get · Body`, `Get · Comment · another card`. Only *Get* is in the list of operators.

**The mark "changed since publication" is not avoided.** The new keys, with their defaults, are in every draft that holds an Artifact node and in no published version, so those drafts show as changed until they are published again (ADR-153). The owner wants to see them. Measured on a copy of a real database: of 7 actions with an Artifact node, all 7 show
as changed after the update; 5 of them already did for an edit, 2 are new. A run is not affected.

## 3. Consequences

- Existing nodes: every stored configuration of a real installation (34 distinct ones, `tests/fixtures/artifact-stored-configs.json`) is valid, has the same effective settings of the first shape, the same caption and the same shown settings, and runs through the first shape's code.
- A node of the first shape cannot be turned into the second in the editor; a user adds a new node. The new settings written into a node that has an `operation` are ignored by the run and not shown.
- The next steps add the operators to `OFFERED` and their code to `artifact_card_runner.py`; the dry run's `would_have` already says "run the artifact operation" for a node of the second shape that is not read-only.
- Not built: Create, Update, Remove, Archive and Delete, Marks, a comment's update or removal, unarchive, a converter from the first shape. "All comments" means all that fit the limits; a whole long thread as a file is a separate step.

## Update (2026-12-12): Get comments takes a comment of the standard length whole

*Characters per comment* and *Characters in total* are 100,000 and 983,040 by default and at most (they were 800 and 3,500, at most 4,000); the node keeps the whole transcript beside the context ([ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), second pass).
