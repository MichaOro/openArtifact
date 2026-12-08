# ADR-156: The Artifact node's second shape updates a text, a title, a status, a lane, a parent, a field or the pin

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-155](155-the-artifact-node-creates-and-removes.md) (Update is offered beside Get, Create and Remove), [ADR-111](111-artifact-node-changes-cards.md) (a card is changed by one operation of a node of the second shape)  
**Amended by:** [ADR-157](157-the-artifact-node-archives-and-deletes-a-card.md)  
**Implemented in:** `openartifact/graph/nodes/artifact.yaml` (the operator, `value`, `pinned`, `field_name` and `which_card` for Update), `graph/artifact_operations.py` (`OFFERED`, `CARD_CHOICE`, `update_value_problem`, `problem`), `engine/artifact_card_runner.py` (`update_change`, `_write`), `engine/dry_run.py`, `static/js/editor/view-functions.js` (`artifact_summary`), `i18n/locales/de.json`, `tests/test_artifact_node_update.py`, `tests/js/artifact-node-shapes.test.mjs`, `tests/e2e/test_artifact_node_ui.py`; no migration, no route  
**Affected chapters:** [execution nodes guide](../../guides/execution-nodes.md)

## 1. Context

The second shape of the Artifact node reads ([ADR-154](154-the-artifact-node-reads-with-get.md)), writes and creates ([ADR-155](155-the-artifact-node-creates-and-removes.md)). What an action does most often to a card besides that is to change one thing of it: write its text, rename it,
move it to another state or lane, give it a parent or take it out of one, set a field, pin it. The first shape does this with the list of changes of *Update artifact*. A node of the second shape does one operation, with the operator first, then the resource, then the value, and "no value" is a value.

## 2. Decision

**The operator *Update* is offered for seven resources:** Body, Title, Status, Lane, Parent, Artifact field, Pin, on the run's own card or on another card by its number (`which_card` and `card_number`, as *Get* and *Remove* have them; `CARD_CHOICE` lists the three). The table is `OFFERED` in `graph/artifact_operations.py`, held
equal to the manifest's `options_by` by a test. *Archive* and *Delete* are the next step and are not offered. A comment is not updated (it needs its identifier, which stays with the API), and a label is put on and taken off, not replaced.

| Resource | Setting | One change of the first shape's list | An empty value |
|---|---|---|---|
| Body | `value` | `body` | clears the text |
| Title | `value` | `title` | refused: "A card must have a title" |
| Status | `value` | `state` (by name) | refused: "Name the status" |
| Lane | `value` | `lane` (by name; the card goes to the top of the lane) | refused: "Name the lane" |
| Parent | `value` (the number of a card) | `parent`, or `no_parent` for an empty value | takes the parent away |
| Artifact field | `field_name`, `value` | `field` | clears the field; it then reads as its default |
| Pin | `pinned` (a switch, on) | `pin` or `unpin` | no value: a switch |

**Nothing is built twice.** Each Update is handed to the same `ArtifactsGateway.update` the first shape and *Create* and *Remove* use, as a list of one change, with the run passed (so the run may change its own locked card). Every refusal, the one transaction, the check of a name (an unknown
state or lane, a card that is no parent, a parent that would make a cycle or the card itself, a name that is no field, a value the field refuses), the archived card (409) and the history of the card are the first shape's: the entry says the change was made by the run, under the node's name. A name that does not exist
is refused in plain words and nothing is made: no state, no lane, no field, no label.

**Everything is checked first and a value that does not fit changes nothing.** The value, the field name and the card number may hold `${node...}`, `${var...}` and `${card...}`; they are worked out before the call. A text that is too long is refused with the service's words about the bound of the card's text and is
never cut. A title, a status or a lane that works out empty, a parent that is no number and a field without a name are refused before anything is asked of the board. The check before publication (`artifact_invalid`) says what the settings alone decide (an empty title, status or lane, a parent that is a word, a field
without a name, another card without a number); a reference is not looked at before the run.

**Result.** `output` is "Updated #N title"; `data` holds `number`, `title`, `url` and `lane`, as for *Create* and *Remove*; the paths and their texts exist already (English in the manifest, German in the dictionary). The own card that goes when the run ends takes no change (the first shape's words); another card does.

**Effect, dry run, guards.** `when_unset` lists only *Get*, so every Update is a write: the dry run skips it and says in words what it would have done ("changed the artifact of this run: set title ...", "cleared the text of ...", "cleared the field score of ...", "changed artifact #5: remove parent"), and raises
like the real run for a value or a reference it cannot work out. In the action a guard runs, an Update behaves as the other writes do.

**The editor.** `value` is drawn for Update with every resource but Pin; `field_name` for the field; `pinned` for Pin; the choice of card as for *Get* and *Remove*. The caption is `Update · Body`, `Update · Title · another card`. The texts are in English (the manifest) and German.

## 3. Consequences

- A node of the first shape is untouched: every stored configuration runs through the same code as before. The existing tests that said "Update is not offered" or listed the operators as "Get, Create, Remove" say the new list; the stored-settings tests are as they were.
- Several things at once (a title and a lane) are several nodes, one operation for each node; each is its own transaction, so a node that fails does not undo an earlier one.
- *Archive* and *Delete* add their rows to `OFFERED` and their code to `artifact_card_runner.py`; they take the choice of card as Update does.
- Not built: Update of a comment, Update of the labels as a whole set, a start (pipeline, stage, action) as a resource, marks, a converter from the first shape.
