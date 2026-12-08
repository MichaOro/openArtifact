# ADR-155: The Artifact node's second shape creates a comment, a question, a label or a card, and removes a label

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-154](154-the-artifact-node-reads-with-get.md) (Create and Remove are offered beside Get), [ADR-111](111-artifact-node-changes-cards.md) (a card is made and a label is changed by a node of the second shape), [ADR-150](150-ask-the-user-carries-on-after-the-answer.md) (a question has a second way to be chosen)  
**Amended by:** [ADR-156](156-the-artifact-node-updates-a-card.md)  
**Implemented in:** `openartifact/graph/nodes/artifact.yaml` (the operators, `write_as`, `value`, `new_card`), `graph/artifact_operations.py` (`OFFERED`, `problem`, `asks_question`), `graph/preflight.py` (the question in a loop), `engine/artifact_card_runner.py` (`run_card_operation`), `engine/artifact_runner.py` (`checked_text`, `question_result`, `add_comment`, shared with the first shape), `engine/dry_run.py`, `static/js/editor/view-functions.js` (`artifact_summary`), `static/js/editor/changes-model.js` (`makesCard`), `static/js/editor/setting-controls.js`, `i18n/locales/de.json`, `tests/test_artifact_node_create.py`, `tests/test_artifact_node_shapes.py`, `tests/js/artifact-node-shapes.test.mjs`; no migration, no route  
**Affected chapters:** [execution nodes guide](../../guides/execution-nodes.md)

## 1. Context

The second shape of the Artifact node ([ADR-154](154-the-artifact-node-reads-with-get.md)) only reads. The things an action does most often to a card, besides reading it, are writing a comment, asking the user a question, putting a label on, taking a
label off and making a new card. The first shape has them as *Add comment*, *Ask the user*, *Ask yes or no*, the changes *Add label* and *Remove label* of *Update artifact*, and *Create artifact*; a new node should have them in the order Operator, Resource, what the pair needs, one operation for each node,
with nothing built twice and no node that exists running differently.

## 2. Decision

**Two operators join *Get*: *Create* (for a Comment, a Label, a Card) and *Remove* (for a Label).** The table is `OFFERED` in `graph/artifact_operations.py`, held equal to the manifest's `options_by` by a test. *Update*, *Archive* and *Delete* are later steps and are not offered; *Remove* of a parent, of
a comment, and the marks are not built (Update to empty will do the first, a comment needs its identifier).

| Operation | What it does | `output` | `data` |
|---|---|---|---|
| Create Comment, written as *Comment* | writes the text as a comment of the run's own card, as the run (the node's name, the execution) | "Comment added as NAME" | `id` |
| Create Comment, written as *Question* or *Yes or no* | hands the text to the engine, which writes the question and ends the run at the node; the answer goes on after it | "Question asked as NAME: waiting for the answer" | `approval_text` (and `free_text` for *Question*), then the answer as the node's result |
| Create Label | puts an existing label, by name, on the run's own card | "Updated #N title" | `number`, `title`, `url`, `lane` |
| Create Card | makes a card from the list *New card* | "Created #N title" | `number`, `title`, `url`, `lane`, `visit` |
| Remove Label | takes a label, by name, off this card or another by number | "Updated #N title" | as Create Label |

**Nothing is built twice.** A comment, a question and the refusal of an empty or too long text are written by the functions the first shape now shares (`checked_text`, `question_result`, `add_comment` in `engine/artifact_runner.py`; the first shape's behaviour is the same, its tests are unchanged). A question
only hands its text to the engine, so the run ends at the node and the answer starts a new run after it exactly as for *Ask the user* and *Ask yes or no* ([ADR-103](103-questions-to-the-user.md), [ADR-105](105-yes-no-question-resumes-the-pipeline.md), [ADR-150](150-ask-the-user-carries-on-after-the-answer.md)): the same data, the same engine paths,
in a loop the same refusal, in the action a guard runs the same plain question. A label is put on or taken off with the one change the first shape makes (`add_label`, `remove_label` of one `update` with the run passed, so the run may change its own locked card), and a new card is made from the same list of changes as *Create artifact*
(`new_card` is that list; the editor offers in it only what a new card can take) with the same key, so a retry in the same run makes no second card and a later visit makes a new one.

**Everything is checked first and a value that does not fit changes nothing.** The text may hold `${node...}`, `${var...}` and `${card...}` (`value`; no secrets, one line for a label); a label that does not exist is refused in plain words and never made ("Unknown label 'x'. Labels: a, b"), a label the card does not carry
is no error to take off; a card that is archived refuses the write (409, as through the API); a card another run works on refuses; a new card needs a title and a list that a new card cannot take (Archive, Remove label) is refused with the first shape's words. The check before publication (`artifact_invalid`) says what the settings alone decide
(an empty text, no label name, no title); a reference is not looked at before the run.

**Which card.** *Remove* has the choice *This artifact* or *Another artifact* (by number, a reference works). *Create* of a Comment and of a Label work on the run's own card only, and a new card has no target: the choice of card is not drawn for them, and what `which_card` was left holding when the operator was changed is not read. The own
card that goes when the run ends takes no comment, no question and no label (the first shape's words); a new card may still be made.

**Effect, dry run, guards.** `when_unset` lists only *Get*, so every Create and Remove is a write: the dry run skips it and says in words what it would have done ("added this comment...", "asked the user this question ... (and the run would have ended there)", "put the label 'x' on ...", "took the label 'x' off ...",
"created an artifact: ..."), and raises like the real run for an empty text or a reference it cannot work out. A question in a loop is an error before publication for both shapes (`asks_question`). The node behaves in the action a guard runs as the first shape does: the same data goes through the same engine paths.

**The editor.** The operator list is Get, Create, Remove; the resource list follows it (Card is Create's). The caption is `Create · Comment`, `Create · Question`, `Create · Yes or no`, `Remove · Label`, `Remove · Label · another card`. New: `write_as`, `value`, `new_card`, and the results `id` and `visit`, with texts in English (the manifest) and German.

## 3. Consequences

- A node of the first shape is untouched: every stored configuration (`tests/fixtures/artifact-stored-configs.json`) runs through the same code as before; the stored settings test stays as it was. Its three tests that said "only Get is offered" and "use Get" say the new list.
- Writing is by the existing calls, so every refusal, the one transaction and the end-of-run handling are the ones of the first shape; a node that fails after its write does not undo it, as for every node that writes.
- Several labels at once are several nodes (one operation for each node).
- The next steps add *Update*, *Archive* and *Delete* to `OFFERED` and their code to `artifact_card_runner.py`; `which_card` is read for the operators in `CARD_CHOICE` (`artifact_operations.py`), which they extend; `value` is the setting the Update of a text, a title, a status, a lane, a parent and a field will use (its conditions are extended then).
- Not built: Update, Archive, Delete, Remove of a parent or a comment, Update of a comment, marks, a label made by naming it, a label on another card by *Create*, a converter from the first shape.
