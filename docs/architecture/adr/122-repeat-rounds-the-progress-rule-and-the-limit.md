# ADR-122: Repeat: rounds, the progress rule and the limit

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-121](121-for-each-as-a-branch-with-a-back-edge.md) (the names `round` and `max_rounds` of the reference kind `loop` are filled now), [ADR-072](072-result-contract.md) (a step knows the round it ran in), [ADR-039](039-edit-fields-switch-rules-and-run-limits.md) (a run limit `loop_max_rounds`)  
**Amended by:** —  
**Implemented in:** migration `0091_repeat_node`; `engine/loops.py` (`run_repeat`, `RepeatState`, the progress rule), `engine/executors.py` (`_repeat`), `engine/context.py` (`RunView.loop_max_rounds`), `engine/runner.py` (`_record`, `_round`), `engine/limits.py` and `api/settings.py` (`loop_max_rounds`), `engine/schemas.py` and `models/runs.py` (`round`), `graph/loops.py`, `graph/preflight.py`, `graph/node_types.py` (`Ports.ROUND`, `Ports.LIMIT`), `graph/nodes/repeat.yaml`, `graph/nodes/_menu.yaml`, `models/enums.py`, `tests/test_repeat.py`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [concepts](../../guides/concepts.md), [configuration](../../guides/configuration.md), [security](../../guides/security.md), [guards](../../guides/guards.md); arc42 [5.3](../arc42/05-building-block-view/05.03-backend-components.md), [5.6](../arc42/05-building-block-view/05.06-execution-engine-internals.md), [6](../arc42/06-runtime-view/06.06-start-of-an-execution.md), [8.1](../arc42/08-cross-cutting-concepts/08.01-security.md), [9](../arc42/09-architecture-decisions.md), [12](../arc42/12-glossary.md)

Design: `docs/superpowers/specs/2026-12-01-lists-and-loops-design.md` (branch `docs/lists-loops-concept`), decisions E23 to E29, E31 and E35, stage 239-A. Card #239. Stage 239-B (the editor and the display of the rounds) is not built by this ADR.

## 1. Context

Two agents are to take turns, a Gap Analyzer that finds what is missing in an epic and a Gap Resolver that fills the gaps, until the Analyzer finds none or another round brings nothing more. The engine could already walk back to a node it had visited ([ADR-121](121-for-each-as-a-branch-with-a-back-edge.md)), but a loop of this kind had no counter, no limit but the step limit
(1000 steps by default), no way to say "this is round 3" and no rule for "it does not get better any more". A pipeline that never reached its condition ended at the step limit with a message about steps, not about the loop.

## 2. Decision

### 2.1 Repeat is the same mechanism as For Each, with another rule

The kind **`repeat`** (cluster *Flow*) has the inputs **`in`** (*Start*) and **`next`** (*Next round*, at the bottom) and the outputs **`round`** (*Run round*), **`limit`** (*Limit reached*) and **`fail`** (only with *If the node fails: Error output*). The branch is what the connection at `round` leads to; its end is connected back to `next`. It is the walk of
`_run_definition` and the `Arrival` of ADR-121 (`LOOP_KINDS` has `for_each` and `repeat`); `run_repeat` in `engine/loops.py` is the second rule next to `run_for_each`. The node chooses its port itself (`by_outcome=False`: no retry of the node, no On Pass).

**Repeat counts rounds, limits them and measures progress. It does not judge the result.** The condition that leaves the loop is an ordinary **If or Switch in the branch** ([ADR-034](034-branching-nodes-and-reference-suggestions.md)), placed where the author wants it (after the Analyzer, **before** the Resolver), and led to whatever follows the loop, for example the Output. The
walk simply goes on from there; the loop is over by being left. A condition inside the node would only be checked at the end of a round, too late (the Resolver would have worked on a result that had no gap), and would repeat what If does.

### 2.2 The round, in order

At the arrival at **`in`** the node drops what an earlier start kept, checks the settings (a setting that makes no sense fails **now**: `direction`, `min_improvement`, `patience`, `max_rounds`; nothing at `round` fails too), creates the state and the frame (`{"node_id", "kind": "repeat", "round": 1, "max_rounds"}`) and leaves by `round`.
At the arrival at **`next`** (a round is over) it does, in this order:

1. **Measure.** If `metric` is set it is rendered and read as a number; a text that is not a plain number (`3`, `-1.5`, `2e3`, nothing else: no `nan`, no `1_000`, no hex, at most 40 characters, at most 1e15) fails the node with `invalid_input`, naming what it got. The measure is kept (`data.metrics`).
2. **Progress rule (the marginal gain).** With two measures or more, the round **has no gain** if the change in the good direction (`direction`: `lower` or `higher`) is less than `min_improvement` (default 1, 0 or more; decimals are compared exactly with `Decimal`, so 0.3 to 0.2 is a gain of 0.1). The count of rounds without gain (`data.stalled`) goes up by one, else it is set to 0. When it reaches `patience`
   (default 2, 1 to 10) the node leaves by `limit` with `stop_reason: no_progress`. **The measure after round 1 is only the baseline**, so with patience 2 the loop ends after round 3 at the earliest (round 1 baseline, rounds 2 and 3 without gain).
3. **Limit of rounds.** `round >= max_rounds`: `limit`, `stop_reason: max_rounds`. `max_rounds` is the setting (default **5**, 1 to 100) or, when lower, the operator's **`loop_max_rounds`** (default 100, 1 to 1000, *Settings > Personal > Execution*, frozen in the snapshot of the execution like `max_steps`). `${loop.max_rounds}` is the limit that counts.
4. **Time.** `max_minutes` (default 60, 1 to 1440) is checked between two rounds: `limit`, `stop_reason: time`.
5. Otherwise `round + 1` and `round`.

A step of the node has `data = {round, max_rounds, metrics, stalled}` and, when it leaves by `limit`, `stop_reason`; `${node:ID.data.metrics}` is the list of measures and `${node:ID.data.stop_reason}` can be tested by an If after `limit`. The measure is optional: without `metric` only the limits count.

### 2.3 Leaving by `limit`, with and without a connection

With a connection at `limit` the exit is a **normal pass** (port `limit`): the author leads it to Output On Pass (accept what was reached), to On Fail (fail), or to an If on `stop_reason`. **Without** a connection the node **fails** with the error kind `limit_reached` and a message that names the loop, the number of rounds, the reason and what to do: "Repeat 'Refine' stopped after 5 rounds without leaving through its condition (stop reason: max_rounds): the limit of 5 rounds is reached. Connect its output 'Limit reached' to go on from here".
A loop that never reaches its condition therefore never ends in a silent dead end. The check before publishing warns about a Repeat without a connection at `limit` (`loop_no_limit`); a failure of the run is not made an error because ending in failure is a choice an author may make.
The frame of a loop that is left by `limit` is removed; one that fails stays readable for what handles the failure, as with For Each.

### 2.4 The frame, the state, the step

The frame is in `RunContext.loop` (stored with the context while not empty, emptied where the definition ends, [ADR-121](121-for-each-as-a-branch-with-a-back-edge.md) 2.2); `${loop.round}` (from 1) and `${loop.max_rounds}` read the innermost frame of kind `repeat`, `${loop.item}` and the others the innermost of kind `each`; they can be nested (a For Each in a Repeat and the other way round) and each name answers from its own kind.
The state (`RepeatState`: round, measures, rounds without gain, start time, the setting and the effective limit) is only in memory, as with For Each: a stop or restart ends the run, there is no way to go on in the middle of a loop.
`run_node_results.round` (migration 0091, nullable `ADD COLUMN`; the guard views are dropped in both directions as in 0090) is the round (from 1) of the innermost Repeat frame; `_record` writes it, `NodeResultRead.round` shows it. The visit that **starts** a round carries that round; the visit that leaves by `limit` carries none (its frame is gone, the number is in its `data`);
steps after a branch was left by another path ("break") carry the round in which it was left (the frame stays until the definition ends, as with the item of a For Each). A step outside a Repeat has `round` null, so nothing changes for an action without one.

### 2.5 What is passed on from round to round

What the context holds, as always: the latest result of every node (a node of round 2 sees the Analyzer of round 2) and the variables. Earlier rounds are in the history (the steps with their round), not in a reference; there is no "result of round n" ([ADR-082](082-references-by-id-and-the-publish-check.md)). Whoever needs earlier results collects them with Edit Fields into a variable.
**A node of the branch that fails** ends the action unless its On Fail leads back to `next` (as with For Each): the round is then over like any other, and the measure is read from what the context holds; if the measure node was the one that failed, the old value stands (it counts as no gain) or the reference fails the loop with its own message.
Retry ([ADR-073](073-retry-on-fail.md)) is per node and visit, a new try is not a new round; a retry of the whole action starts the definition from the beginning (round 1).

### 2.6 Guards

A node is a scope of a guard ([ADR-060](060-guards.md), [ADR-081](081-guard-versions.md)) and its counter `runs` counts every entry; for the Repeat node that is once for the start and once for every finished round. A guard on the Repeat node can therefore step in after n rounds (ask an agent, pause, abort), and a guard on a node of the branch counts one entry per round. The progress rule here is **deterministic and settable**; the judgement of an agent ("is another round worth it?") stays what a guard with the consequence `run_action` is for, no agent guard is added.

### 2.7 The check before publishing

`graph/loops.py` knows the kind (`round` is the branch output; the names `round` and `max_rounds` belong to it). Errors: nothing connected to `round` (`loop_no_branch`); `${loop.round}` or `${loop.max_rounds}` outside the branch of a Repeat (and `${loop.item}`... outside a For Each) (`loop_outside`); a Repeat in the branch of another Repeat, or two loops that have each other in their branch (`loop_nested`; a For Each in a Repeat and a Repeat in a For Each are allowed);
a question in the branch (`loop_question`). Warnings: nothing leads back to `next` (`loop_no_next`: one round only); nothing at `limit` (`loop_no_limit`); a node that reads a node later in the branch (`loop_later_in_branch`). The setting `metric` takes no secret (the validator `list_source`).

## 3. Consequences

- Scenario C of the design is a test (`tests/test_repeat.py`): the analyzer reports 3, 1, 0 gaps and the pipeline goes on after round 3 (`data.metrics` `[3, 1]`, the steps carry rounds 1 to 3); always 2 ends after round 3 through `limit` with `no_progress`; without a measure it ends after 5 rounds with `max_rounds`; without a connection at `limit` the node fails with `limit_reached`; a guard on the node steps in at the third entry.
- A loop in a definition is bounded in four ways that need no care of the author: `max_rounds` (never unlimited), the operator's `loop_max_rounds`, `max_minutes` between two rounds, and the step limit and time limit of the run. A wiring that ignores `next` (the branch back to `in`, or a cycle through nodes without a Repeat) ends at the step limit, not for ever (tests).
- **Not built, said honestly** (the editor and the display are done, see Addendum 1): the editor and the display (the connection with its own look, "Round n of m", the history grouped by round, the setting `loop_max_rounds` on the settings page: stage 239-B; the API and the engine have it now); a Repeat between the **actions of a stage** (E29: there is no condition there, a loop back between actions stays as it is and has no round);
  a condition inside the node; an agent as the judge of the progress (a guard does that); a reference to an earlier round; files per round (card #236); parallel rounds; a question in a loop; a measure that is not a number; a restart that goes on in the middle of a loop.
- Decisions the author of this ADR took where the design left room (the safer variant), to be confirmed by the owner: a round that ends through a failed node led to `next` is measured like any other (no special rule); `limit` unwired fails at the limit (a warning when publishing, not an error); `min_improvement` of 0 is allowed and means "no change is enough"; a measure above 1e15 or not in plain notation is refused;
  `${loop.max_rounds}` is the limit that counts (the lower of node and operator) and `data.max_rounds` too, the node's own setting is named in the reason when the operator's is lower; the error kind of the time limit is `limit_reached` like the others (For Each uses `timeout`).
- Risks: a loop with an agent in it costs money every round (the limits and guards are the brake); a measure read from a node that failed before it set a value is stale; the frame of a branch that was left by another path stays readable (and a Repeat inside a For Each that was left that way can leave a stale `round` on the steps up to its next start).

## Addendum 1 (2026-12-01): the editor and the display, stage 239-B

Implemented in `graph/nodes/repeat.yaml` (icon `repeat`), `templates/components/icons.html` (the icon), `static/js/editor/reference-completion.js` (the names `round` and `max_rounds` of `${loop.NAME}` had no text and were therefore not offered), `execution/visit-model.js` (`loopProgress`), `execution/flow-view.js` (`loopText`), `tasks/item-groups.js`, `tasks/history-detail.js`, `tasks/history-step.js`, `templates/components/history_step_template.html`, `settings/run-limits-panel.js`, `templates/personal.html`, `i18n/locales/*.json`; tests `tests/js/loop-flow.test.mjs`, `tests/js/loop-model.test.mjs`, `tests/e2e/test_repeat_editor.py`.

- **No view class again** (as ADR-121 Addendum 1): the card is the manifest's. The provisional icon `rerun` (the arrow of the Rerun button) is replaced by a new catalogue icon `repeat` (two arrows, Lucide-style), so the two loop kinds have two symbols: `refresh` for For Each, `repeat` for Repeat. The way back, its pill *repeats* and its count `×n` are the loop edge of ADR-121 unchanged.
- **`loopProgress`** gives `{round, maxRounds, done}` for a step with `data.round` and `data.max_rounds` (`done` at the port `limit`) and `{index, count, done}` as before; the flow page says *Round 3 of 5* and, at the limit, *3 of 5 rounds*. `max_rounds` is what the engine put in the step: the limit that counts (the lower of the node and the operator), so the replay needs no setting.
- **The history groups by item first, then by round** (`groupByItem` returns `{kind, index, steps}`). Not nested: see the guide. The step that leaves by `limit` carries no round (the frame is gone when the step is recorded, like `done` of a For Each); it is shown outside the groups with the measures and `stop_reason` in its facts line. An engine change that would put the last round on it was **not** made (stage A is closed).
- **The check before publishing is not computed in the browser** (as in ADR-121): the texts of the server are shown. They name the ports by their internal names (`limit`, `next`, `round`), not by the labels *Limit reached*, *Next round*, *Run round*; kept as they are (the same texts are asserted for For Each in `tests/test_for_each.py`); changing them to the labels is a small change for a later stage.
- **The setting `loop_max_rounds`** is the field *Rounds per Repeat* on *Settings > Personal > Execution*, saved with the other limits; the server refuses values outside 1 to 1000 and the form shows its message.
- **Not done:** the round of a Repeat in the lifecycle view (concept only); nested groups in the history (a For Each in a Repeat shows its items as groups with the round in the flag, the steps of the Repeat between them as groups of the round); a Repeat on stage level.
