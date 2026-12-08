# ADR-111: The Artifact node creates, changes, archives and deletes cards, and the run that works on a card may change it

**Status:** Accepted
**Date:** 2026-11-28
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-055](055-comments-on-artifacts.md) (the node is no longer limited to the run's own card), [ADR-079](079-openartifact-mcp-tool.md) (the board tools know their run and get `ask_yes_no`), [ADR-105](105-yes-no-question-resumes-the-pipeline.md) (a resume block can run the asking node again)
**Amended by:** [ADR-154](154-the-artifact-node-reads-with-get.md), [ADR-155](155-the-artifact-node-creates-and-removes.md), [ADR-156](156-the-artifact-node-updates-a-card.md), [ADR-157](157-the-artifact-node-archives-and-deletes-a-card.md)  
**Implemented in:** migration `0079` (`create_requests`), `tasks/service.py` (`update` with `run`, `labels_add`/`labels_remove`/`archive`, `_forbid_while_processing(run)`, `delete`/`archive` with `run`, `_end_of_run`), `tasks/schemas.py`, `tasks/labels.py` (`changed_set`), `tasks/idempotency.py`, `tasks/node_gateway.py`, `engine/runner.py` (end actions, `agent_asks`, `_agent_asked`, the rerun of a resume), `engine/resume.py` (`rerun`), `engine/artifact_runner.py`, `engine/dry_run.py`, `engine/executors.py`, `graph/artifact_changes.py`, `graph/nodes/artifact.yaml`, `api/board_tools.py`, `api/mcp.py`, `api/deps.py` (`Idempotency-Key`), `agents/runtime.py` (`ANSWERED_ADDENDUM`), `agents/board_tool_names.py` (`RUN_ONLY_TOOLS`), `static/js/editor/changes-model.js`, `static/js/editor/setting-controls.js` (`ChangesControl`)
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

Card #183. The Artifact node could read and write the comments of the run's own card only (ADR-055, ADR-103, ADR-105). The API and MCP could
already change a card's lane, state, labels, parent, start, fields and pin and archive or delete it, but a pipeline could not do so itself, and
the card a run works on was locked for everybody, the run included. The owner wanted a pipeline that moves its card, sets its state and labels,
fills fields, makes follow-up cards (an agent writing work packages as child cards) and finishes a card, with the same abilities over MCP and
the API, and an agent that may ask the person exactly one yes/no question.

**The audit before building** (the card asked for it): one service already serves the browser API, the integration API and MCP. The gaps were
in MCP: `update_artifact` had no parent, no pipeline/stage/action and no placement, labels were only the whole set, and parent and archive
were separate tools. The board tools of an agent node acted as `run/agent` without knowing their execution. The lock of a processed card is
`_forbid_while_processing` in `tasks/service.py`; it has no ADR of its own (ADR-094, named on the card, is the lock of the data directory).
**Naming after n8n:** operations there are *Create*, *Update*, *Delete*, *Get*, *Get Many*; the list of an update is *Update Fields* with
*Add Field* (GitHub *Edit*, Airtable) or *Add Property* (Notion). Because "field" already means the artifact fields here, the list is
**Changes** with **Add change** (owner's choice).

## 2. Decision

### 2.1 One change, checked first, done in one transaction

`TaskUpdate` gains `labels_add`, `labels_remove` (not together with `labels`; a label in both is 422) and `archive: true` (archive after the
other changes; `false` is refused, an archived card comes back with *unarchive*). The service checks every value before it writes and does
everything in one transaction: a value that does not fit changes nothing. The browser API, `PATCH /api/v1/artifacts/{ref}`, MCP and the node
all use it.

### 2.2 The claim of the card belongs to its run

A card a run works on stays locked for lane, order, parent, start, fields and archiving (title, text, state, labels and pin never were). The
service now takes `run`, the execution that asks, given only by the engine: the Artifact node and the board tools of an agent of **that**
run may change the card; the user, the API and any other MCP call (another session included) stay refused. A new pipeline, stage or action is
where the card starts **next** time; the run goes on with what it froze. Archiving or deleting the card of the run that asks is remembered and
done **when the run ends** (however it ends; `stop()` does it after closing the run). A card waiting to be deleted refuses every other change
with *The artifact is deleted: it goes when the run ends*. The end actions live in the engine's memory: a restart interrupts the run and the
card stays as it was. The history names the node (or agent) that asked, with its execution.

### 2.3 The node: resource and operation

Like the GitHub node (ADR-104): **Resource** *Comment* (Get comments, Add comment, Ask the user, Ask yes or no, unchanged names, so a node
saved before has no resource and stays a Comment node; no migration of stored names) and *Artifact* (Create, Update, Archive, Delete; stored as
`Create artifact` ... `Delete artifact`, shown short).

- **Update** applies the list of **Changes** (set title, set text, move to lane, set state, add label, remove label, set parent, remove
  parent, set pipeline/stage/action, set field, pin, unpin, archive) to **this artifact** (default) or **another artifact** by number (also
  `${node.NAME.data.number}`). Another card can be updated and archived, **never deleted**; there is no switch and no confirmation for it (the
  user names the card; the dry run and observing are the help). A card claimed by another run refuses.
- **Create** makes a card from the same list (title required; what a new card cannot take, like remove label or archive, is refused at run
  time). It stands at the top of its lane and answers `data.number`, `data.title`, `data.url` (`/?artifact=N` after the public address).
- **Archive** archives this card (when the run ends) or another one.
- **Delete** deletes only the run's own card, only with **Allow deleting** on (default off), when the run ends.
- Every value may hold references; names are resolved like the API resolves them; a field's text is read as what the field holds (number,
  true/false, a list for a multiple choice). Saving checks the shape (an unknown change, a change twice that may be there once, a label added
  and removed, parent and remove parent); a row without its value yet is kept (the editor saves every row at once) and the run says what is
  missing.
- A dry run skips every write and says what it would have changed. A failure follows the node's *If the node fails*.

### 2.4 Creating twice makes one card

A create carries an idempotency key: the header `Idempotency-Key` (browser and integration API), `request_key` (MCP), and for the node
`run:<execution>:<node>:<visit>` (a retry of the node in the same run reuses it, a later visit or a new run makes new cards; an agent's
creates in a run are numbered the same way). The key is stored with a SHA-256 of the request and the card it made, in the same transaction,
for 24 hours (`create_requests`, migration 0079). The same key and request give the first card back; the same key with another request is
422; equal contents with another key are a second card. Keys of the API, MCP and runs carry their way in, so they never meet.

### 2.5 An agent asks one yes/no question (part B)

An agent with the OpenArtifact MCP and *Allow writes* has `ask_yes_no(question)`, which only an agent inside a run has (the MCP server does
not offer it). One question per run: a second is refused; an open question cannot be asked (the answer is approve or reject, with an optional
text). The question is written when the agent node ends, under the agent node's name, with the resume block of ADR-105 marked `rerun`, and the
run ends as usual. The answer starts a new run **at the agent node itself**, whose user prompt then, and only then, ends with a fixed addendum
(*In an earlier run you asked a question, and the user has answered it ...*); the agent reads the decision with `list_comments` or
`list_open_questions`. It may also write what it found so far with `add_comment`.

## 3. Consequences

- One service, three ways in: the node, MCP and the API change a card with the same rules and messages.
- A pipeline can tidy up after itself (move, finish, archive) and make follow-up cards without an agent.
- The user stays locked out of a card while its run works on it; the run is not.
- Not built: deleting another card (never), a bin for deleted cards, end actions that survive a restart, choosing the position inside a lane
  (a moved card goes to the top as before), stage and action suggestions beyond the pipeline the list names. The owner judges the first draft
  live and fine-tunes in a new iteration.
- ADR-110 went to a parallel branch (card #187) before this one was merged: this ADR is 111. The migration number 0079 was free; a parallel branch may need to renumber
  it at the merge.

## Addendum 1: the settings of the node follow the catalog (2026-11-28)

The owner looked at the first draft and saw that the settings of the node deviated from the catalog: the pickers of a change (the field, a state,
a label, a lane, a pipeline, a stage, an action) were a text field with a native `<datalist>`, whose dark popup is not the app's; "Add change" was a
native `<select>`. Individual code stood where a catalog component exists ([ui-catalog](../../guides/ui-catalog.md), binding rule 1). What replaced it:

- **The pickers are the shared `Combobox`** (`components/combobox.js`) with the new option `freeText`: the field also takes text that is no choice (a
  ${...} reference, a name that is not there yet), the list narrows as the user types, a choice saves at once, typed text when the field is left or
  confirmed (the persist policy, ADR-059 §7). Enter with nothing highlighted closes the list. The stages and actions are those of the pipeline the
  list sets, read again when the field gets the focus. A combobox in a window takes the width of its box (`modal.css`), so two stand side by side;
  on a narrow window the field name and the value wrap one under the other.
- **"Add change" is the add button of the sorting editor** ("Add criterion"): the ghost button with the plus and the shared `ActionMenu`, which
  offers what can still be added (a change that can be there once is not offered again, a repeatable one always, `changes-model.js`).
- **The number of a card shows the card** (`components/card-ref.js`, one component for every place that takes a card number): under the field of
  *Card number* (a `text` setting with `names: card`, delivered by `GET /api/node-types`) and under the value of *Set parent* the line reads
  "#12 · Title of the card" (one line, cut with an ellipsis; an archived card carries the chip *Archived*), "No card with the number 12" in the error
  tone, and for a text that is not a plain number (a ${node...} reference) "Resolved when the pipeline runs" without a lookup. The lookup is one read of the
  card by its number (`GET /api/tasks/{number}`, archived or not: no new route), made after a pause in typing, an answer to an earlier text is dropped, and a
  card found is remembered while the field lives. The rules are `card-ref-model.js`. It shows no id.
- The tests (`tests/e2e/test_artifact_node_ui.py`) hold it: no `<datalist>` in the node window, the popup is the shared list, "Add change" is the ghost
  button with the menu, the three states of the card line and the parent line.

## Addendum (card #294, owner's decision 2026-12-02): who may put a card in a Done lane

Nothing puts a card in a lane that means done *by itself*: not the progress of a parent (ADR-109: "nothing makes a parent done by itself"), not the end of a
run. A card reaches such a lane only when someone **defined or asked for it**: the user moves it, the user's pipeline does it through an Artifact node whose
*Move to lane* change the user wrote (the pipeline may also set the state, labels, fields and the parent), **a card rule the user wrote** (*Move card to lane*,
card #369, ADR-071 addendum 9: a done lane is a target like any other, the rule is a source the user fixed, not "by itself"), or the user asks the assistant to
do it in the chat. There is no lock on the lane and none is wanted; the definition of the pipeline, or of the rule, is the decision. The assistant cannot be started by a pipeline, an action or any program (every `/api/assistant/*` route refuses a Bearer call, see
`docs/security/assistant.md`), so a card never moves because of the assistant without a person in the chat asking for it.

## Addendum (card #294, owner's decision 2026-12-02): a failed end action is shown on the card

When the end action of a run (archive or delete of its own card, section 2.2) fails, the engine (`RunEngine._apply_end`) writes one **activity entry** of kind
`end_action` on the card, which is still there: `data` = `{action: "archive" | "delete", outcome: "failed", reason}`, actor `system`, `execution_id` of the run.
The activity was chosen over a comment because a guard whose action fails does the same (ADR-060, `guard` entry with outcome `failed`) and the History tab
already lists such entries among the runs; the reason is the message of the refusal (`ArtifactError`), any other error shows "internal error, see the log"
(no secrets, the details stay in the log). The run keeps the status it ended with, the action is not retried, and if the entry cannot be written the log line
is all that is left (no exception leaves `_apply_end`). The History tab says "did not archive the card when the run ended: <reason>" (or "delete").

## Update (2026-12-08): the second shape deletes another card, and the assistant does not set a node to delete

Section 2.3 says another card is "never deleted"; that holds for the first shape's *Delete artifact*. A node of the **second shape** (the operator *Delete* for a *Card*, ADR-157) may delete another card by its number, at once, with its own switch *Allow deleting* (off by default; the first shape's `allow_delete` is not read by it);
the card of the run is still deleted when the run ends. It goes through the same `ArtifactService.delete` as a delete by hand, refuses in plain words a card a run works on, a card whose start waits in the queue (a rule for a delete by a run only), an archived card and a card that is not there, and there is no confirmation.
The board tools of MCP and the agent tool node still delete nothing, and the assistant refuses to set a node to Delete or to turn *Allow deleting* on in its draft tools (`add_node`, `update_node`); archiving stays allowed. See [ADR-157](157-the-artifact-node-archives-and-deletes-a-card.md).
