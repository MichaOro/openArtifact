# ADR-157: The Artifact node's second shape archives and deletes a card, and the assistant does not set it to delete

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-156](156-the-artifact-node-updates-a-card.md) (Archive and Delete are offered beside Get, Create, Update and Remove), [ADR-111](111-artifact-node-changes-cards.md) (a node of the second shape may delete another card; the first shape still deletes only its own), [ADR-129](129-execution-queue.md) (a run does not delete a card whose start waits in the queue; by hand it still does), [ADR-125](125-the-definition-of-the-assistant.md) (the draft tools of graphs refuse the settings that make an Artifact node delete)  
**Amended by:** —  
**Implemented in:** `openartifact/graph/nodes/artifact.yaml` (the operators, `allow_deleting`, the choice of card), `graph/artifact_operations.py` (`OFFERED`, `CARD_CHOICE`, `sets_deleting`), `engine/artifact_card_runner.py` (`_write`, `DELETING_OFF`), `engine/dry_run.py`, `tasks/service.py` (`_forbid_while_queued`, the three refusal texts as names), `tasks/node_gateway.py` (the words of a refused delete), `assistant/tools_graph_edit.py` (`refuse_deleting`), `static/js/editor/view-functions.js` (`artifact_summary`), `i18n/locales/de.json`, `tests/test_artifact_node_delete.py`, `tests/test_assistant_deleting_setting.py`, `tests/js/artifact-node-shapes.test.mjs`, `tests/e2e/test_artifact_node_ui.py`; no migration, no route  
**Affected chapters:** [execution nodes guide](../../guides/execution-nodes.md), [assistant security](../../security/assistant.md)

## 1. Context

The second shape of the Artifact node reads ([ADR-154](154-the-artifact-node-reads-with-get.md)), creates and removes ([ADR-155](155-the-artifact-node-creates-and-removes.md)) and updates ([ADR-156](156-the-artifact-node-updates-a-card.md)). What is left of the first shape's list is to put a card away and to remove it. The first shape archives the run's own card
or another one, and deletes only the run's own card, with the switch *Allow deleting*, when the run ends.

Two things are new. A node of the second shape may **delete another card** by its number: it lies in the responsibility of the user who builds the action, there is no confirmation in an action, and the switch is the user's explicit consent. And deleting is the one thing MCP never does (the board tools say so in their
own text, and no tool deletes a card, a lane or an execution), so the assistant, which may do nothing that MCP cannot, must not be able to make a node that deletes.

## 2. Decision

### 2.1 The operators

**Archive** and **Delete** are offered for the resource **Card**, on the run's own card or on another card by its number (`which_card` and `card_number`, as *Get*, *Update* and *Remove* have them; `CARD_CHOICE` lists the five). The table is `OFFERED`, held equal to the manifest's `options_by` by a test.

| Operator | The card of the run | Another card |
|---|---|---|
| Archive | archived when the run ends (the service answers "The artifact is archived when the run ends") | archived at once |
| Delete | deleted when the run ends; every later node on the card fails with the first shape's words | deleted at once |

Each is the call the first shape makes for the same thing (`ArtifactsGateway.archive` and `delete`, with the run passed), so the deferral to the end of the run, the lock on a card another run works on, the archived card (409), the events (`task.deleted`, `board.resync` for the children) and the history are the services' own. Nothing new writes to the database around them: the node's code
makes no query. *Unarchive* is not built. A value (the card number) may hold `${node...}`, `${var...}` and `${card...}`; it is worked out before the call and the check before publication says what the settings alone decide (another card without a number).

### 2.2 The switch and the refusals of Delete

**`allow_deleting`** is a switch of the second shape, off by default, shown only for the operator Delete of a node without an operation. The first shape's `allow_delete` is not reused: it is shown only for the operation *Delete artifact*, a setting cannot be shown for one of two unrelated conditions, and a node of one shape never reads the other's. Off, the node fails (`permission_denied`) with
"Deleting is off: switch on Allow deleting to delete a card" before anything is asked of the board; this is not an error before publication, as for the first shape. A dry run fails the same way.

A refusal is a failing step with plain words, an error the node's *If the node fails* setting handles. There is no confirmation. The node refuses:

| Card | Why | Words of the node |
|---|---|---|
| a run works on it | the service refuses while a run is running (409) | "Card #N is not deleted: a run is working on it" |
| a start of it waits in the queue | new, see 2.3 | "Card #N is not deleted: a start of it is waiting in the queue; stop that start first" |
| archived | the service refuses a delete of an archived card by hand (409) and the node is consistent with it | "Card #N is not deleted: it is archived, and an archived card can only be read" |
| not there | 404 | "There is no card #N" |

The words are made in `tasks/node_gateway.py` from the three texts the service refuses with (named in `tasks/service.py`); the API and MCP keep the service's own. The children of a deleted card become parentless (the service's behaviour). The result is `data.number` and `data.title` (an address of a card that is gone leads nowhere) and, for another card, a note that the card is gone; for the own card
the output says "Deleted when the run ends: #N title".

### 2.3 A start that waits in the queue

A card whose start waits in the queue (ADR-129) has an execution `queued` and a queue entry but no run, so the refusal while a run is *running* did not cover it, and deleting the card dropped the start. By hand that is still how it is: the user sees the card and the queue. A run deletes a card nobody looks at, so `ArtifactService.delete` refuses with 409 when it is
called with a `run` (only the engine gives it) and an execution of the card is `queued` (`_forbid_while_queued`, the same path as the refusal for a running run, the same transaction). The own card of the run is not affected: it has a running run and no waiting start. A delete by hand is unchanged.

### 2.4 Effect, dry run, guards

Both operators are writes (`when_unset` lists only *Get*): the dry run skips them and says in words "archived the artifact of this run", "archived artifact #5", "deleted the artifact of this run when the run ends", "deleted artifact #5 at once", and raises like the real run when the switch is off or the number cannot be worked out. In the action a guard runs both behave as the other writes do: the run of the
guarded card is the run that asks.

### 2.5 The editor

The operator list has Archive and Delete; the choice of card is shown for both; `allow_deleting` for Delete. The caption is `Archive · Card`, `Delete · Card (off)` (until the switch is on), plus ` · another card`. Texts in English (the manifest) and German.

### 2.6 The assistant may not set a node to delete

**The rule.** The assistant may do nothing that MCP cannot. MCP deletes nothing. The assistant therefore does not set an Artifact node to delete a card: it refuses to put the operator **Delete** (second shape), the operation **Delete artifact** (first shape) or a switch that allows deleting (`allow_deleting`, `allow_delete`) into a node, with words that name the setting and tell the user to set it themselves in the editor.
**Archive stays allowed**, because MCP archives (`archive_artifact`, `archive_artifacts`).

**What MCP and the assistant can do with node settings (checked in the code).** MCP has no tool that adds or changes a node of a graph: the board tools are cards, comments, executions, processing and the documentation; the tools of the MCP server alone read (secrets, agents, providers, guards, observe mode) and set the emergency stop, the enabled state of a guard and the observe mode of a pipeline draft; the
tools another distribution adds through the slot are that distribution's own. So MCP cannot make a node delete, today or by a draft. The assistant can write the settings of a node in a draft only through `add_node` and `update_node` (`assistant/tools_graph_edit.py`), which pass `config` through `merge_config` with the check of secrets; a draft runs only after the user publishes it. No other tool of the assistant takes node settings (a test lists every tool that has a `config` argument).
The assistant has no tool that imports or copies a graph or a node, restores a version or publishes; the clipboard, the import of a graph and the restore are the user's, through the editor and the REST routes, and are not limited. MCP can do nothing with graph drafts that the assistant cannot, so the assistant is left as it is except for this rule.

**Where it is enforced.** In one function, `assistant/tools_graph_edit.refuse_deleting`, called by `add_node` and `update_node` before anything else is looked at, which asks `graph/artifact_operations.sets_deleting` (the table of the node's settings is the one place that knows the operator, the operation and the two switches; a spelling that differs in case or in spaces counts; a switch counts as on unless it is off, empty or null).
It looks at the Artifact node only, at the settings the call sends (not at what a node already holds, so a node the user set to delete can still be renamed or moved by the assistant), and it refuses a switch turned on but not turned off. The user's own saving of the same settings, through the node route of the editor and the API, is not affected.

## 3. Consequences

- A node of the first shape is untouched: every stored configuration runs through the same code as before. The one change a first-shape node sees is in the words of a refused delete of its own card (the three refusals above now name the card); the refusal and the status are the same. The tests that said "Archive and Delete are not offered" or listed the operators as "Get, Create, Update, Remove" say the new list.
- A user who builds an action can delete any card by number. The switch, the dry run and the plain words are the help; nothing asks again.
- A delete by a run is stricter than by hand in one case (a waiting start). That is deliberate and written here; if by-hand deletion of a card with a waiting start should be refused too, it is a change of ADR-129's rule.
- The assistant cannot build an action that deletes; the user adds the operator and the switch in the editor. The pages that list what the assistant does not do say it ([assistant security](../../security/assistant.md)).
- Not built: Unarchive, Delete of a comment, a bin, a confirmation in an action.
