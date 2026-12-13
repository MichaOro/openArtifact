# ADR-182: A card waits for its children behind a node and is woken by them

**Status:** Accepted (decided on the owner's standing order, 2026-12-13; the three questions of the design are answered below)  
**Date:** 2026-12-13  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Relates to:** [ADR-105](105-yes-no-question-resumes-the-pipeline.md) and [ADR-150](150-ask-the-user-carries-on-after-the-answer.md) (the run ends at a node and a later event starts a new run behind it: the same machinery), [ADR-110](110-guard-handover-and-questions-are-not-answered-by-tools.md) (the resume block `after`), [ADR-109](109-lane-meaning-and-progress-of-a-parent.md) (what "done" is), [ADR-111](111-artifact-node-changes-cards.md) and [ADR-154](154-the-artifact-node-reads-with-get.md) (the Artifact node), [ADR-128](128-weighted-quota-of-executions.md) and [ADR-129](129-execution-queue.md) (limits and the queue apply to every start made here), [ADR-131](131-core-distributions-slots-and-discovery.md) (addendum 7, the kinds of the golden file; this ADR says why the test that compares them with revision 0102 is pinned), [ADR-136](136-the-state-of-the-run-engine-has-one-owner-each.md) (one owner for each state: the new state is in the database only)  
**Implemented in:** migrations `0110_card_waits` (table `card_waits`) and `0111_card_waits_continuing` (the column `continuing_id`), `openartifact/engine/card_waits.py` (the one owner of the table), `openartifact/engine/wait_runner.py` (the node), `openartifact/engine/resume.py` (the answer kind `wake`), `openartifact/engine/runner.py` (five small places, the last one the hook `on_run_over`), `openartifact/graph/nodes/wait_children.yaml`, `openartifact/engine/family_runner.py` and `openartifact/graph/nodes/artifact.yaml` (the operations of the Artifact node), `openartifact/tasks/wakes.py` (`CardWakes`, delivering a wake, wired last in `app_services.py`), `openartifact/background.py` (`wake_watch`), `tests/test_card_waits_*.py`, `tests/test_wait_children*.py`, `tests/test_wakes_*.py`, `tests/test_artifact_node_family.py`, `tests/test_family_acceptance.py` (three levels, two families with other names, wakes at the same moment), `tests/e2e/test_waiting_children.py`  
**Affected chapters:** [building block view 5.6](../arc42/05-building-block-view/05.06-execution-engine-internals.md#who-owns-which-state), [runtime view](../arc42/06-runtime-view/README.md), the handbook pages `node-wait-children`, `node-artifact-operations`

## 1. Context

A card can have children, and the board counts how many of them lie in a lane whose meaning is done (ADR-109). What is missing is the work **between**: a card hands work to its children, rests, and goes on only when they have reported back, over any number of levels and whatever the cards and pipelines are called. Two things were not possible from a pipeline: starting the processing of another card (only an agent could, with its tool) and asking whether all children are done.

The owner's wish, summarized: the user builds this logic himself in his pipelines. A parent hands work to its children and waits; each child runs its own pipeline as its own card; as its last step a child tells its parent "wake up", optionally naming the pipeline, stage and action where the parent goes on; the parent goes on only when all its children lie in a done lane, decided at the waiting point or by an If of the parent's own pipeline. A child knows its parent only, never its siblings. A child with children of its own uses the same parts. For each part: an operation of an existing node, or a new node, whichever a user who knows the editor would look for and understand without the handbook.

## 2. Decision

### 2.1 The cut: one new node and three operations of the Artifact node

| Part | Where | Why there |
|---|---|---|
| **Wait for children** | a new node `wait_children`, group Flow, scope action | A user who wants "stop here until my children are back" looks in Flow, where the Timer is. It is not a Timer mode: a Timer holds its run and a restart ends it; this node **ends the run** and holds no place. It is not an Artifact operation either, because it reads or changes no part of a card. |
| **Check children** | Artifact node, operator **Get**, resource **Children** | A read of a part of a card, next to Get Parent. `data.children_total`, `children_done`, `all_children_done` (the names of the board, the API and the MCP records) and the list `children`. |
| **Start processing** | Artifact node, operator **Start**, resource **Processing** | "Start processing" is the name of the button on the card, and the Artifact node is where cards are made. |
| **Wake the parent** | Artifact node, operator **Wake**, resource **Parent** | It acts on another card from the last step of a child, beside Update Lane. |

**The three operations as built** (`engine/family_runner.py`, called from `engine/artifact_card_runner.py`; the settings are those of the second shape, ADR-154):

- **Get Children** reads this card or another (`which_card`, `card_number`). `output` is `2 of 3 done` or `No children yet`; `data` has `number`, `children_total`, `children_done`, `all_children_done`, `children` (the children that are not archived, by number, each with `number`, `title`, `url`, `lane` and `done`; at most 500) and `left_out`. The counts are those of ADR-109. A read: a dry run reads for real.
- **Start Processing** takes another card (`which_card` = Another artifact, `card_number`; the settings check says so when it is left at this card) and starts it with the pipeline, stage and action it has, the way the button does (`started_by` is `system`). It refuses the card of the run (`Card #N is the card of this run: a card does not start itself`) and every card above it (`Card #N is above the card of this run: Start processing does not go up, wake the parent instead`), as a failed step with `invalid_input`. Any other refusal of a start (the card runs, the emergency stop, no pipeline) fails the step with its reason; a limit of runs at the same time queues the start (`data.queued`, `data.run` the number of the execution), and the output says `Queued the start of #N`.
- **Wake Parent** wakes the parent of the card of the run (no choice of card). `place_pipeline`, `place_stage` and `place_action` (each by name or id, none of them: where it waits) name where the parent goes on; a name that is not there is a broken setting and fails the step, as does a stage without a pipeline. Every other case passes: `data.outcome` is the answer of the wake service, `data.parent` the number of the parent (empty without one), `data.reason` why it was not woken, and `data.counted` whether the card of the run lies in a done lane now; a card that does not gets a note on its step (section 2.5).

A dry run skips Start and Wake as writes (they are not reads) and the step says what each would have done; a Start that the real run would refuse by its settings fails the dry run too.

### 2.2 The waiting point ends the run; a wake starts a new run behind it

The node **Wait for children** has the setting **Go on**: `all_done` ("When all children are done", the default) or `every_wake` ("At every wake"). When the run reaches it, in this order:

1. A wake that was remembered for the card is taken (cleared).
2. The children are counted (the progress of ADR-109: archived children as they counted when archived).
3. `all_done`: all children done (and at least one) means **go on at once**. `every_wake`: a remembered wake was taken means **go on at once**, and so does a card that has children when every one is done already (nothing is left that could wake it, and a wake that came while the card was free was not kept: it would wait for ever); the step says `every child is already done`. Otherwise the card **parks**: the node writes the resume block (the same block as *Ask the user*, with the answer kind `wake`, `engine/resume.py`: where it is, and the results of the earlier nodes that later nodes read) into the row of the card in `card_waits` and **ends the run** as an ordinary finished run, with the note `Waiting for children at "NAME": 1 of 3 done`.
4. A card with **no children** parks too (children may be attached later) and says so: the step says `no children yet`, the card says so, never a silent wait without a reason.

The step of a node that went on at once has `data.waited = false` and says why; a node that was woken has `data.waited = true`, `data.woken_by` (the number of the first card that woke it) and `data.wakes` (how many wakes were collapsed into this one).

A wake of a parked card starts a **new run** through the ordinary start (`ArtifactService.start`, `retarget=False`, with the block): the run begins at the action that holds the node, the carried results are put back, the node's own result is the wake, and the run goes on from its On Pass. Every limit of a start applies, because it is a start: the emergency stop refuses it, a limit of executions at the same time or others in the queue make it **queued** (answer 202, first in first out), and the weighted quota is asked for its first action. No run is suspended and no place is held while a card waits, so no limit can make the waiting parents block the children they wait for.

The node works only in the pipeline that was started (not in a called pipeline), not in the branch of a loop node, and not in the action a guard runs; a dry run skips it (it says what it would have done and goes on, it never parks).

### 2.3 Where the state is: `card_waits`, one row per card, owned by one module

Migration `0110_card_waits` creates the table (nothing is rebuilt; the guard views are dropped in both directions as in the migrations before, and the migration is tested with the views installed). Migration `0111_card_waits_continuing` adds the column `continuing_id` (a migration that has been released is not changed, so the column is a second one; its downgrade rebuilds the table without it):

| Column | Meaning |
|---|---|
| `task_id` | the card (primary key, foreign key, removed with the card) |
| `block`, `mode`, `execution_id`, `parked_at` | the parked state: the resume block, the mode, the execution that parked. `NULL` while nothing is parked |
| `continuing_id` | the execution of the start that continues the parked card while that start **waits in the queue** (2.4). `NULL` otherwise; the claim of the start removes it with the parked state, and a new parking clears it |
| `wake_count`, `wake_from`, `wake_at` | a **remembered plain wake**: how many, the number of the first card that woke, when |
| `wake_place` | a **remembered wake with a named place** (JSON: pipeline, stage and action ids, and the number of the card that woke), the first one |

`openartifact/engine/card_waits.py` is the only module that reads or writes the table, and it imports no service. The engine reaches it through a protocol (`WakesGateway`) like the other gateways. There is **no new state in memory** (ADR-136): everything a decision needs is read from the table in the same statement that changes it.

### 2.4 Delivering a wake (`tasks/wakes.py`)

The node **Wake the parent** (second half) calls the service with the card of its run. The service finds the parent, writes an entry of the kind `wake` in the history of the parent, and decides by the state of the parent:

| State of the parent | A wake without a place | A wake with a named place |
|---|---|---|
| **parked**, all children not done, mode `all_done` | counted in the entry, nothing starts (`still_waiting`) | starts there (below) |
| **parked**, otherwise, and the card is free | the continuation starts (`continued`) | starts there |
| **busy** (running, a start on its way, queued): parked or not | **remembered**: one per card, the number is counted. Taken at the next waiting point, covered by a continuation that claims the row, dropped when the run ends without parking again | **remembered** (the first one is kept) and started when the run has ended |
| **free and not parked** | not kept (`not_waiting`): nothing runs that could reach a waiting point | starts there |
| the emergency stop is on, or the application is shutting down | remembered while parked; delivered by the next pass when it is off (after the restart) | remembered, the same |
| the parked pipeline no longer has the node (published again without it) | the parked state is removed, the entry on the card says so (`not_woken`) | starts there |
| **archived** | not delivered (`not_woken`), the entry says so | the same |

A wake that is refused for the state of the parent is **never an exception of the child's step**: the node passes and `data.outcome` says what happened (`continued`, `still_waiting`, `remembered`, `started`, `no_parent`, `not_waiting`, `not_woken`). Only a broken setting fails the node. This holds for **every failure inside the service** as well, a database that cannot be read included: the answer is `not_woken` with the reason, and the wake is kept as well as it can be (the pass delivers it); a remembered named place that was taken out of the row to be started is put back when the start fails in a way that is no refusal.

**A card is parked only by a run that ended done.** The row is written at the node, before the run has ended, so the run can still fail or be stopped after it (a step that cannot be written, an interruption). When a run that parked a card ends in any other way than done, or the pass finds that the execution that parked the card did not end done, the waiting ends: the parked state and the plain wakes are removed and an entry `released` says `waiting ended: the run that parked the card did not end done`. Nothing then waits for a wake that no continuation could honour.

**A continuation that is cancelled, stopped or fails ends the waiting.** A continuation that waits in the queue has not claimed the parked state yet, so the row keeps the block and `continuing_id` names its execution. When that execution ends stopped (the entry was cancelled, the emergency stop emptied the queue) the waiting ends with the entry `waiting ended: the continuation was cancelled`; when it ends failed without ever beginning, with `waiting ended: the continuation could not begin`. The card is then started by hand or by a wake with a named place. The continuation is **not** queued again: the first decision of this ADR (the pass delivers the wake again when the entry is cancelled) made a cancellation that the user meant undone at the next pass. A start by hand that waits in the queue is no continuation and is not marked: its cancellation leaves the card parked.

A card without a pipeline of its own is woken like any other: the block names its pipeline, and a named place names its own.

A named place is an ordinary start of the parent at that place (`retarget=False`: the card keeps its own target). It ends a waiting of the parent at a node, because it is a start (2.5).

**Exactly once.** The claim of the run that continues a parked card (`_start_run`) is a **compare-and-delete** of the parked state: it deletes the block only if the row still holds the block of the execution the wake was made for. A second wake that read the same block finds it gone, its start is refused with the code `wake_gone`, and the wake becomes a remembered one. So the closing logic behind a waiting point runs once per parking, however many children wake at the same moment; the admission of the engine refuses a second start while the first is on its way as before.

**Nothing is lost between the check and the parking.** A wake that arrives after the node took the remembered wake and before the node has written the block lands on the row (`wake_count`) and is delivered by the pass that follows the end of the run (below). A wake that arrives while the parent runs its own check (for example Get Children and an If behind the waiting point, back to the waiting point) is taken when the run reaches the waiting point again.

**Who looks at the table.** (a) The end of every run of a card that is not a dry run (and not an observed one: those are no run of the card, a wake that came while one ran is delivered by the next pass): the row of the card is read; a run that parked the card and did not end done ends the waiting (above); when the run parked (its execution is the one in the row) and a wake is remembered, the wake is delivered; when the run ended **without parking again** (it closed, failed or was stopped), the remembered plain wake is dropped, because that run covered it or there is no waiting point to go to; a remembered named place is started. (b) A task `wake_watch`, started like `watch_queue`, once at the start of the application and then every 30 seconds: one query for the rows that hold a block, one for the executions they name and one for the children of the cards that wait; it does nothing more when no card waits and ends with the application. It delivers a remembered wake or place, ends the waiting that ended for a reason of its own (above), and **continues a parked card when it has children and every one of them is done, even though no wake came, in both settings of *Go on***: the done lane is the signal and the wake only makes it immediate (2.5), and the arrival rule of the node (2.2) passes in both settings for this one case, so a child that was moved by hand, or whose run was interrupted (or whose wake was cut off by a restart) before its wake, does not leave the parent waiting for ever. A card at `every_wake` whose children are not all done goes on **only by a wake**, as before. The entry says `every child is done` and names no child (the run says `wakes 0`). A failed pass is logged and the loop goes on; the pass at the start of the application is made again until it has succeeded. (c) The pass at the start of the application, once, drops every remembered plain wake that no parked card holds: no run goes on then, so it is the leftover of a run whose end was not seen, and it would pass a waiting point it was never meant for. A card that has a start in the queue or one that has not ended keeps its wake (the start survived the restart). A wake that is remembered **right after** the run that made the card busy has ended is delivered at once and not at the next pass.

A place that is remembered while the emergency stop is on leaves **one** entry (`remembered`), not one per pass.

**The start of a card ends its waiting.** Any real start of a card that is not the continuation of its own parked state removes the parked block and writes an entry in the history that the waiting ended by a start. A remembered plain wake stays (it is taken at the next waiting point or dropped when that run ends); a remembered named place stays. A continuation that claims the row also clears the remembered plain wake, because the run it starts reads the children when it runs.

### 2.5 "Done" of a child, and the order in the child

A child is done as the board counts it (ADR-109): it lies in a lane whose meaning is done. The parent reads only its own children, and a child reads no sibling. The wake does not move the card. **The done lane is the signal and the wake makes it immediate**: the parent counts the children whenever it looks (at a wake, at the node, at the pass), so a child that is in a done lane counts whether or not it woke the parent. In mode `all_done` the card goes on only when every child is done; in mode `every_wake` it goes on at each wake, and also, without a wake, when every child is done (the one case that the pass shares with `all_done`). Moving the card to the done lane must therefore be **the last thing a child writes**: a child that is in the done lane and still writes to its card or its children afterwards can be counted before it is finished. The order in the child is: **Update Lane to a done lane, then Wake the parent**. There is no switch on the wake that moves the card first (one node does one thing, and a write must not be hidden); the node tells in `data.counted` and in a note of its step when its own card does not lie in a done lane yet, so that the mistake shows in the first run.

### 2.6 Loop protection

A wake only goes **up** one level, and the tree of parents has no cycle (the repository keeps it so). **Start processing** refuses the card of its own run and every ancestor of it (going up is the wake). A remembered wake is one per card, so many children cannot make many runs. Within one execution the limits of steps, rounds and items cap the number of starts. Every wake and every start leaves an entry on the card it concerns. A cycle between unrelated cards is **not** detected (it would need an origin carried from run to run); it is visible in the history, and the guards of a pipeline can stop a card that restarts too often.

### 2.7 What the card shows

`waiting_for_children` (and whether a wake is remembered) are derived when a card is read, from the row. The board shows a chip, the card window a line, the history the entries of the kind `wake`. The run keeps `started_by = system`: a new value would need a rebuild of `pipeline_runs`, which carries a check constraint on it. The execution list shows `Waiting for children at "NAME": 1 of 3 done` as the note of the run that parked. There is no new status of an execution.

## 3. The test of the node kinds (documentation first)

`tests/test_node_kinds_golden.py::test_the_check_constraint_of_the_last_migration_that_has_one_lists_the_golden_kinds` (now `..._lists_the_kinds_it_was_removed_with`) compared the kinds that the check constraint of the revision before 0103 lists with **the current** golden set. That holds only while no kind is added. The claim it is meant to protect is the one of migration 0103 and ADR-131 addendum 7: the revision before 0103 is the last one that has the check, and it lists exactly **the kinds of distribution 0 as they were when the check was removed** (34 kinds), which is what the downgrade of 0103 puts back. A kind that is added later is stored without a check (the check is gone), and the downgrade of 0103 refuses while a node of such a kind is stored (it names the kinds). The new kind `wait_children` is the first kind added after 0103; there is no precedent: the kinds `if`, `switch` and `timer` were part of the 34 from the start, and their golden commit changed only the hash of the node types. The test is therefore pinned to the **historical 34 kinds** (the list is written in the test, evidence: the docstring of `alembic/versions/0103_open_node_kinds.py`, `KINDS`, and ADR-131 addendum 7), and a second test (`test_the_golden_kinds_are_the_kinds_of_the_last_check_and_the_ones_added_since`) says that the golden set is exactly those 34 **plus** the kinds added since, which it lists by name (`KINDS_ADDED_SINCE`).

## 4. Accepted limits and what is not built

- In mode `all_done` the condition is checked **when the wake is delivered**. A child that leaves its done lane between the delivery and the continuation does not stop the continuation. The continuation can check again with Get Children and an If.
- A child that fails wakes nobody. The parent keeps waiting and shows how many children are done. A child can route its failure to a wake with a named place (an action that handles it).
- Cycles between unrelated cards are not detected (2.6).
- A wake that finds a free parent that is not parked is not kept in mode `every_wake` either; both modes count the children when the node is reached and pass at once when every child is done, so a parent that reaches the node after its children have finished never waits for a wake that was dropped. With some children still open it parks, and the wake of the next child delivers.
- **An archived parent** is not woken: the wake is refused (`not_woken`) and not kept. The card stays parked while it is archived. A card goes on when every child is done after it has been unarchived (the pass finds it, in both settings); a card at `every_wake` with open children needs the next wake, or a start.
- **A deleted pipeline, stage or action** of a parked card: a wake finds that the start is refused and says so (`not_woken`, with the reason from the start); the row stays until the card is started or deleted (a start by hand ends the waiting, a deleted card takes the row with it). The pass does not look at the pipeline: it would have to read a graph for every parked card at every pass.
- **What can still wait for ever** is a card whose child never gets done (nothing to count, nothing to wake it: a child that fails wakes nobody, above), and a card without children (there is nothing that could be done; the note of the run says `no children yet`). A card at `every_wake` whose last child is done goes on at the pass even when the wake of that child never came.
- **Wakes that are collapsed** into one name the first sender only (`woken_by`); `wakes` says how many there were.
- A continuation that waits in the queue is **not** kept as a remembered wake (it is marked with `continuing_id`, 2.4). A second wake that comes meanwhile is remembered and covered by the claim when the entry begins, because the run reads the children when it runs.
- The waiting point is a node of an action; it is not placed between the stages of a pipeline.
- Not built: starting all children with one operation (a loop over Get Children does it, explicit), waking by the move of a child into a done lane (implicit), a time limit of the waiting, an order or dependencies among children, a new status of an execution, MCP tools.

## 5. Consequences

- The continuation is the machinery of *Ask the user*; its tests (`test_ask_the_user_waits.py`, `test_resume_block.py`, `test_questions.py`) stay as they are. The engine changes in four places of `runner.py`: the claim of a start, the walk of a definition at the node that is continued, the detection of the result of the waiting node next to the one of a question, and the end of a run.
- A parked block holds the results that later nodes read, up to 4 MiB (the limit of the block of a question). A result carried by reference is read from the execution that made it; when the history of that execution is deleted meanwhile, the result stays as the block holds it (as for a question).
- Each parking and each continuation is an execution of the card with the note of what it waited for.
