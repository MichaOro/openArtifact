# ADR-121: For Each as a branch of an action definition with a back edge

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-027](027-execution-flow-by-replay-over-the-frozen-snapshot.md) (the replay counts how often an edge was gone along), [ADR-114](114-nested-references-suggestions-and-artifact-navigation.md) (a new kind of reference, `loop`), [ADR-072](072-result-contract.md) (a step knows the item it ran for)  
**Amended by:** [ADR-122](122-repeat-rounds-the-progress-rule-and-the-limit.md) (`round` and `max_rounds` are filled by Repeat); addendum 1 below  
**Implemented in:** migration `0090_for_each_node`; `engine/loops.py` (new), `engine/context.py` (`RunContext.loop`, `loop_state`, the reference kind `loop`, `RunView.arrival`, the path rule of `render`), `engine/runner.py` (`_run_definition`, `_walk_definition`, `_record`), `engine/executors.py` (`_for_each`), `engine/lists.py` (`join_items(numbers=)`), `engine/flow.py` and `engine/flow_schemas.py` (`TraversedEdge.count`), `engine/schemas.py` and `models/runs.py` (`item_index`), `graph/loops.py` (new), `graph/preflight.py`, `graph/nodes/for_each.yaml`, `graph/nodes/_menu.yaml`, `models/enums.py`, `tests/test_loops.py`, `tests/test_for_each.py`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [concepts](../../guides/concepts.md), [configuration](../../guides/configuration.md), [security](../../guides/security.md); arc42 [5.3](../arc42/05-building-block-view/05.03-backend-components.md), [5.6](../arc42/05-building-block-view/05.06-execution-engine-internals.md), [6](../arc42/06-runtime-view/06.06-start-of-an-execution.md), [8.1](../arc42/08-cross-cutting-concepts/08.01-security.md), [9](../arc42/09-architecture-decisions.md), [12](../arc42/12-glossary.md)

Design: `docs/superpowers/specs/2026-12-01-lists-and-loops-design.md` (branch `docs/lists-loops-concept`), decisions E11 to E22, E30 to E32, E35, stage 238-A. Card #238. Stage 238-B (the editor and the display of the rounds), 238-D (the content of a file as the item, the result as a file, after card #236) and Repeat (card #239, [ADR-122](122-repeat-rounds-the-progress-rule-and-the-limit.md)) are not built by this ADR.

## 1. Context

An action definition is a graph that the engine walks one node after the other (`RunEngine._run_definition`): the node that runs picks its way out, the connection leads to the next node, the walk ends at the Output or in a dead end. Nothing stops
the walk from visiting a node twice, but there was no way to say "once for each item of a list", and no counter or limit but the step limit. The task the card names: an agent lists eight files of a repository, each is to be downloaded, the texts
are to be put together and given to an agent. The model of n8n (each node runs once per item) would change the result model; a container node that holds a sub-graph would need a second walk, a new nesting in the replay and a new kind of shape in the editor.

## 2. Decision

### 2.1 For Each is one node and a back edge

The kind **`for_each`** (cluster *Flow*) has two inputs, **`in`** (*Start*) and **`next`** (*Next item*, drawn at the bottom), and three outputs, **`each`**, **`done`** and **`fail`** (only with *If the node fails: Error output*;
*Continue* is not offered, there is no On Pass). The branch that runs for every item is whatever the connection at `each` leads to; **the end of the branch is connected back to `next`**. There is no second walk, no container and no
copy of a graph: the walk of `_run_definition` is the one that exists. The node chooses its port itself (`by_outcome=False`: no retry of the node, no On Pass); the nodes of the branch keep their own retry, their own *If the node fails* and their own guards.

At each visit the engine tells the node **where the walk came from** (`Arrival`: the input reached, the port of the node before, its reason and error kind, the outputs of the node that have a connection), put into the `RunView` of the node
(`RunView.arrival`). Only the nodes of a loop kind get one (`engine/loops.py`, `LOOP_KINDS`).

- Arrival at **`in`**: the loop starts. Whatever an earlier start of the node kept is dropped. `list` is read (a JSON array, a reference to a list, or one item per line) and checked by `engine/lists.py` (at most `list_max_items`, [ADR-120](120-lists-are-arrays-in-data.md)); a list that is too long fails the node
  with `limit_reached` **before the first item**. An empty list leaves by `done` at once. Otherwise the first item is the current one and the node leaves by `each`.
- Arrival at **`next`**: the item is finished. If the node before left by its `fail` port, the item is **skipped** (`{index, reason, error_kind}` is kept), else `collect` is worked out and kept. Then: `max_minutes` is checked (only if another item follows), and the node leaves by `each` for the next item or by `done`.
- `next` without a start (no state of the node): the node fails with `invalid_input` ("was not started").

### 2.2 The frame and the state

What `${loop.item}` and the others read is the **frame** in `RunContext.loop` (a list, the innermost last): `{"node_id", "kind": "each", "index", "count", "item"}`, stored with the context and only while it is not empty (a context outside a loop keeps its shape). What the node
keeps between its visits (the items, the place, the collected texts, the skipped items, the start time) is the **state** in `RunContext.loop_state`, **in memory only**: it is never stored and never in a dump. A restart ends the run ("Interrupted by restart") as before; there is no way to go on in the middle of a loop. The frame and the state are emptied where
the definition ends, whatever way it ends (`_run_definition` is a wrapper with a `finally` around `_walk_definition`), and a definition begins with none, so a context that was stored in the middle of a loop brings no frame into a new run. A guard's own action keeps the frames it was given (it may read the item the run was at) and empties its own copy.

### 2.3 The references `${loop.NAME}`

`item` (the current item as it is: text as text, anything else as compact JSON; `${loop.item.path}` reads a field of an object item), `index` (**from 1**), `count`. `round` and `max_rounds` are known to the parser and the check and are filled by the Repeat of card #239 ([ADR-122](122-repeat-rounds-the-progress-rule-and-the-limit.md)); outside the branch of a Repeat they fail ("there is no Repeat here"). Outside the branch
of the node that makes the name the reference fails with a text that says where it works ("there is no For Each here: ${loop.item} works only in the branch of a For Each node"). The numbers in paths stay **from 0** ([ADR-120](120-lists-are-arrays-in-data.md)); `loop.index` counts from 1 for people.
The value of an item is never searched for references: the one pass of `RunView.render` puts it in and does not read it again, so an item `${secret:TOKEN}` stays that text.

**In the path of a URL** `render(..., percent_encode=True)` keeps the `/` of a `loop` value (`src/app/main.py` is sent as `/src/app/main.py`, not `src%2Fapp%2Fmain.py`) and encodes everything else; it **refuses** a value with a `.` or `..` segment, a first character `/` or `\`, or a control character ("the item is not a safe path"). The HTTP node
passes the kind through unchanged, `check_url_placement` still allows a reference only in the path and the query, and the check of the address (private networks, redirects, the dot segments added to the path) is the one that existed. Other references are encoded as before.

### 2.4 Collecting

`collect` is a text worked out **after every finished item** (so it may use `${loop.item}`, `${loop.index}` and the results of the nodes of the branch). The texts are joined by `engine/lists.py` `join_items`, with the settings of Join List: `separator`
(default a blank line), `item_limit` (8 KiB), `size_limit` (16 KiB, at most 32 KiB, so at most what the context can keep), `on_overflow` and `fence` (default `untrusted`: every text stands between two lines that say that it is data; the lines carry the number of the item in the list, so a skipped item leaves a gap in the numbers, not a shift). `result: text`: the output is the text
(`keep_bytes` is the size limit); `result: list`: `data.results` has one text per collected item and the output says "8 of 8 items". The size is checked **as the texts are collected**: with `on_overflow: fail` the node fails at the item that does not fit (`limit_reached`, with the size, the item and the limit), with `cut` the later texts are left out and the text ends with `…[cut]`;
either way nothing is cut without the mark and the memory of the loop stays within the size limit. The result of `done` is `data = {count, collected, skipped, failed (at most 20), cut, size_bytes, results?}`; the `reason` lists up to three skipped items ("7 of 8 items done, 1 skipped: item 3: HTTP 404 is not an accepted status").

### 2.5 Errors, limits, questions

- **A failure in the branch ends the action** unless the author leads the **On Fail** of the node (with *If the node fails: Error output*) back to `next`: then the item is skipped and reported (`data.failed`, the `reason` of `done`). `if_skipped: fail` makes the node fail at the end instead, with the error kind of the first skipped item. No switch of its own: the existing failure model ([ADR-061](061-what-a-failure-does.md)) is used.
- **The loop cannot run for ever:** the list has at most `list_max_items` items, the whole loop `max_minutes` (default 60, 1 to 1440, checked between two items, so a node of the branch is limited by its own limit), the run has its step limit (`max_steps`, default 1000: a loop of 100 items with 5 nodes in the branch takes about 600 steps) and its time limit. A node that waits for ever is limited by its own timeout, a guard with an interval, and the time limit of the execution.
- **Stop** ([ADR-076](076-stop-switch.md)) cancels the task of the run; the state of the loop is in the memory of the walk and goes with it.
- **A question cannot be asked in a loop.** *Ask yes or no* of the Artifact node and the one question of an agent end the run and let the answer start a **new** run, which has no loop state: in a loop the node fails with `invalid_input` ("A question cannot be asked inside a loop") and nothing is written. The check before publishing reports an Artifact node with *Ask yes or no* in the branch as an error.
- **No isolation per item.** Every round shares the context: the variables and the latest result of each node. A node that writes for good (an HTTP write, the Artifact node, GitHub) does it for every item; a dry run skips them for every item and says what each would have done ([ADR-086](086-dry-run.md)).
- **Secrets:** a node of the branch resolves and masks its `${secret:NAME}` at every visit like anywhere; `list` and `collect` take no secret (the validator `list_source`).

### 2.6 What a step knows, and the replay

`run_node_results.item_index` (migration 0090, null for every step that exists) is the item (from 1) of the innermost For Each the step ran for; the For Each node's own visit carries the item it **starts**, the visit of `done` none. It is `NodeResultRead.item_index`. The replay ([ADR-027](027-execution-flow-by-replay-over-the-frozen-snapshot.md)) needed no
change in its logic (it follows the steps and already visits a node more than once); `TraversedEdge.count` (default 1) is how often the execution went along an edge, so the edge back to `next` has the number of items.

### 2.7 The check before publishing

`graph/loops.py` (`body_of`: the nodes reached from the connection at `each` without going through the For Each) and `graph/preflight.py`: errors for a For Each without a connection at `each` (`loop_no_branch`), for `${loop.item|index|count}` outside the branch of a For Each and `${loop.round|max_rounds}` where there is no Repeat (`loop_outside`), for a For Each in the branch of another (`loop_nested`), for a question in the branch (`loop_question`) and for an empty `list` (`list_source_empty`); warnings for a For Each that nothing leads back to (`loop_no_next`) and for a node of the branch that reads a node that comes later in the same branch (`loop_later_in_branch`: it has no result in the first round).

## 3. Consequences

- A pipeline can do what the card names with the nodes that exist: Agent, For Each, HTTP, Agent. Scenario B of the design is a test (`tests/test_for_each.py`).
- Nothing changes for an action without a For Each: the walk is the same, the context has no `loop`, a step has no `item_index`, an edge in the replay has the count 1 or more where it was gone along more than once (a loop between actions of a stage, [ADR-060](060-guards.md), now counts too).
- The state is in memory: a restart or a stop ends the run. A **handover of a guard** ([ADR-110](110-guard-handover-and-questions-are-not-answered-by-tools.md)) that would resume in the middle of a loop reaches `next` without a state, and the node then fails with the text above (not tested).
- **Not built, said honestly:** `${loop.content}` and the result as a file (238-D, after card #236); parallel items (one walk, one context, one `seq`: a later card would need partial walks and a replay with interleaved steps); a question in a loop;
  the order "later in the branch" is judged without the connections that lead back, so a branch that joins in a way the check cannot read may be told wrongly (a warning only); a branch that is left through another path ("break") leaves its frame readable until the definition ends, and the steps after that carry the last `item_index`.
- Risks: a loop multiplies what its branch does (calls, cost, writes); the limits above are the brakes, and the operator can lower `list_max_items` and `max_steps`. The collected text and the item frame count to the 64 KiB of the run context; a long item and a long bundle push older results out of it (`_fit`), so the bundle has the limit of 32 KiB and a clear message.

## Addendum 1 (2026-12-01): the editor and the display, stage 238-B

Implemented in `static/js/editor/edge-kinds.js` (row `loop`, `LOOP_TARGET_PORT`, field `label`), `editor/geometry.js` (`backPath`, route `back`), `editor/edge-pill.js`, `editor/canvas.js`, `editor/loop-model.js` (the mirror of `body_of` and `LOOP_KINDS`), `editor/reference-completion.js`, `execution/visit-model.js`, `execution/flow-view.js`, `tasks/item-groups.js`, `tasks/history-detail.js`, `tasks/history-step.js`, `templates/components/history_step_template.html`, `static/css/editor.css`, `history.css`.

- **One kind `loop` for every loop node.** A connection that arrives at the input `next` is the kind `loop` (ADR-093: a row in the table and one route). It has the arrow, the width and the three styles of a flow edge and is told apart by the route (`backPath`: right, below both nodes, up into the bottom port), a dashed line and the word *repeats*, written on the line by the common code from the row's `label`. Repeat (card #239) adds no kind: it has an input `next` and a row in `LOOPS` of `loop-model.js` (and in `LOOP_KINDS` of `graph/loops.py`), and the way back is drawn and counted the same. `tests/test_edge_kinds.py` now forbids the names `loop` and `next` outside the table as well. The design left the look of the way back to a sample picture of the owner; the simplest drawing that fits the existing lines was taken (screenshots in the report of the stage, to be checked by the owner).
- **No view class.** The card of For Each is the manifest's (ports with `side: bottom`, labels, caption, icon `refresh`, colour `branch`); the design named `ForEachView` and `RepeatView`, but ADR-054 says there is no class per kind and nothing in the card needed one. The icon `refresh` and the colour `branch` are kept (they are existing tokens and icons of the catalogue, shared with If and Switch for the colour).
- **The mirror of `body_of` is a file of its own,** `loop-model.js` (pure, no API import, so a test can load it), not `graph-model.js`. `tests/js/fixtures/loop-bodies.json` holds the cases and the table of kinds; `tests/test_loop_mirror.py` and `tests/js/loop-model.test.mjs` read it, so the two functions are held equal. The editor uses it for one thing: the suggestions offer `${loop.item}`, `${loop.index}` and `${loop.count}` only where the check would accept them. **The findings are not computed in the browser:** the window before a publish already shows what the server's check found (`loop_outside`, `loop_no_branch`, `loop_no_next` ...), so a second implementation of the rules would only be a second place for them to differ.
- **The flow page** gets `TraversedEdge.count` as `edgeCount` of `FlowModel.describe`; the walked way back shows `×n` in place of its name, another edge gone along more than once its place and count (`2 ×3`). A loop node's last step says how far it went (`loopProgress`: `data.index` of `data.count`, or all of them at `done`) and the badge of the card says *Item 4 of 8* / *8 of 8*.
- **The history** groups steps by `item_index` (`item-groups.js`) in folded groups; the title, the count and the preview come from the step of the For Each that starts the item. A group is not nested: with a Repeat around a For Each (later) the inner `item_index` alone would group; that case is for card #239.
- **Not done:** the `loop.item.<field>` entry for object items (free text only), a warning of the editor before the publish window, the round (`round`) of Repeat, a drawing aid for a way back that crosses a card of the branch (the line runs below the two nodes it joins; a third node of the branch that hangs lower than both can be crossed by it).

## Update (2026-12-12): the limits of the collected text

*Longest text* and *Size limit* of a For Each node are 983,040 bytes by default and at most (they were 8 KiB, 16 KiB and 32 KiB): a collected text of 100,000 characters is whole ([ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), second pass).

## Update (2026-12-16): an item that did not reach a node collects nothing

**Before.** The collect text is worked out after every finished item. A reference in it to a node read the latest result of that node, also when the node did not run for this item (an If inside the loop sent the item past it): the item then collected the result of an earlier item, so a filter inside the loop gave `[A, A, C]` for the items A, B, C instead of `[A, C]`. A variable (`${var.NAME}`) set in an earlier item and not set in this one was read the same way, because the variables of the run live across the items.

**Now.** The context keeps, for each running For Each, which nodes recorded a result and which variables were set in the item that runs now (`RunContext.item_scopes`, filled by `record` and `set_vars`, reset where an item begins, only in memory like the state of the loop). When the item is finished, every node reference of the collect text (`${node:ID...}`, `${(Name)...}`, the named form, the file form) must point to a node that ran in this item, and every `${var.NAME}` to a variable set in this item; otherwise the item collects nothing: no empty text and no stale one, in the result `text` as in the result `list`. Two limits keep what worked: a node that has a result from before the loop and did not run in any item is read as it always was (likewise a variable set before the loop); a node that has no result at all counts as not reached (before, the For Each failed with "has not run yet"). A node that ran more than once in an item gives the latest result of that item. References that are not about a node or a variable (`${loop...}`, `${input...}`, `${card...}`, `${now}`) are not checked. A collect text without such a reference behaves as before.

**The count.** The item is not a failure, so it is not in `skipped` or `failed` (they keep their meaning: the branch failed and the item was skipped, and `if_skipped: fail` does not fire). The data of the Done step has a new count `not_reached`, and `collected` is the number of entries. The reason says it in words: `3 items, 2 collected, 1 left out (item 2: the node Edit Fields did not run)`.

**A behaviour change** for pipelines that read a node (or a variable) behind a branch in the collect text: items that did not reach it used to repeat the result of an earlier item and now collect nothing. The check before publishing does not warn about it (whether a node is behind a branch of an If is a question of paths through the branch, not asked by the check today); the reason of the Done step names the items that were left out and why. The collected entries stay texts: with the result `list` the entries of `data.results` are texts, so a second loop over them reads `${loop.item}`, not `${loop.item.field}`.
