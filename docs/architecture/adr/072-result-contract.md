# ADR-072: The result contract of a node

**Status:** Accepted  
**Date:** 2026-11-26  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-033](033-run-context.md) (the shape of a node's entry in the run context), [ADR-054](054-node-kinds-as-yaml-manifests.md) (what a kind that produces a result must leave)  
**Amended by:** [ADR-078](078-build-context-node.md), [ADR-080](080-hand-over-tool.md), [ADR-083](083-inputs-and-outputs-of-actions.md), [ADR-085](085-answer-format-of-an-agent.md), [ADR-120](120-lists-are-arrays-in-data.md), [ADR-121](121-for-each-as-a-branch-with-a-back-edge.md), [ADR-122](122-repeat-rounds-the-progress-rule-and-the-limit.md)  
**Implemented in:** `engine/results.py` (`NodeResult.success`, `attempts`, `duration_ms`), `engine/context.py` (`record`, the reference fields), `engine/runner.py` (the time is measured by the engine), `engine/schemas.py` (`ContextNodeRead`), `engine/guard_views.py` (`success`), `static/js/editor/reference-completion.js`, `tests/test_result_contract.py`  
**Affected chapters:** guide [execution-nodes](../../guides/execution-nodes.md#results)

## 1. Context

Every kind of node told the run what happened in its own words: a Code node has an `exit_code`, an HTTP node a `status` in `data`, an
If node a `condition`. A later node (an If, a Set, a guard, an agent reading the context) could read `outcome` (the text `pass` or
`fail`) and `output`, but not ask the one question every flow asks: *did it work?* as a boolean, nor how many tries it took. The owner
wants a canonical schema that every node maps to, so that `success` can be asked of any node; the node knows whether it succeeded.

## 2. Decision

- **One core for every node that ran**, in the step and in the run context: `success` (boolean), `outcome` (`pass` | `fail`), `reason`,
  `output` (4 KiB in the context, the step has all), `data` (the extras of the kind), `attempts` (whole number, 1 without *Retry on fail*,
  ADR-073) and `duration_ms` (wall time in milliseconds). `exit_code` stays where a kind has one.
- **`success` is derived, never set apart:** it is `outcome == "pass"`, computed by the engine when the result is recorded
  (`NodeResult.success` is a property). A kind cannot say `success` and `outcome` differently, so there is nothing to keep in step.
- **The engine measures `duration_ms`** around the whole node, all tries and the waits between them included. A kind's own
  `NodeResult.duration` (seconds) stays what it was.
- **References:** `${(Node).success}`, `.attempts`, `.duration_ms` (and the older `${node.NAME...}` spelling). `success` renders as `true`
  or `false`, which is what an If node's *is true* / *is false* reads. Only `data` takes a path.
- **Nothing is taken away.** `outcome`, `exit_code`, `reason`, `output`, `data.key` mean what they meant; old pipelines run unchanged. A
  context stored before this ADR has no `success` or `attempts`: the resolver and the API (`ContextNodeRead`) derive `success` from
  `outcome` and `attempts` as 1.
- **The editor offers the three new fields** after `${(Node).` for every node that leaves a result; guards read `success` in
  `v_guard_steps` (`attempts` too, with ADR-073).
- **The contract is kept by a test:** `tests/test_result_contract.py` runs every registered executor and checks that the entry has the
  core with the right types, and that a manifest that says `produces_result` has an executor.

## 3. Consequences

- A condition on any node is `${(Name).success}` is true, the same for Code, HTTP, Postgres, an agent or a future kind: a new kind that
  returns a `NodeResult` gets the whole core for free.
- Mapping to the canonical schema is the kind's job only for `output` and `data`; the extras stay in `data` under the keys the
  guide lists per kind.
- The contract is about the *result of a node*, not the state of a run, a stage or an action (an action's failure is data of the action,
  ADR-061).

## Addendum 1: the keyword of a failure (2026-11-28, card #188)

The core has a seventh field, `error_kind` ([ADR-112](112-error-kind-of-a-node-result.md)): a keyword of one small list that says why a node failed, empty on a success and never
empty on a failure (`unknown` when a failure names none). It is in the step, in the run context and in the API, and `${(Node).error_kind}` reads it as text, so a condition
tells one failure from another without searching the free text of `reason`. A context stored before it gives the empty text. The contract test
(`tests/test_result_contract.py`) is joined by `tests/test_error_kinds.py`, which fails when a failure site names no keyword.

**Addendum 2026-12-01 (ADR-121).** The contract of a result is unchanged. A **step** (not the result in the run context) also knows the item of a For Each it ran for: `run_node_results.item_index` (from 1, null outside a loop; migration 0090), `NodeResultRead.item_index`. A For Each chooses its port itself (`each`, `done`, `fail`) like If and Switch and has the same result fields as any node.

**Addendum 2026-12-01 (ADR-122).** A step also knows the round of a Repeat it ran in: `run_node_results.round` (from 1, null outside a Repeat; migration 0091), `NodeResultRead.round`. A Repeat chooses its port itself (`round`, `limit`, `fail`); its `data` is `{round, max_rounds, metrics, stalled}` and, at `limit`, `stop_reason`.

**Addendum 2026-12-02 (card #433): no time limit of the agent by default, and a reserve for the answer.** The default of the agent's `total_timeout_seconds` was 900 s (`TOTAL_TIMEOUT_DEFAULT` in `agents/schemas.py`, applied in `agents/runtime.py` `_settings`; the form showed it as the grey default). It ended healthy runs of many rounds without an answer (card #264). Now the setting not set, or `0`, means **no time limit** (the runtime reads it as `None`); a stored value stays unchanged; the request timeout (60 s), the iterations (100) and the token budget guard by value. The constant stays as the default of the assistant (`assistant/config.py`), which always stores its own. With a limit set, the loop keeps a reserve: from `ANSWER_RESERVE_SHARE` (0.8) of the time on, no new tool call is started and the agent gets the final request without tools ("Write your final answer now") with the rest of the time; the step passes with a note that the answer was written from what the agent had and may be incomplete. The share leaves room for one long answer and a retry and four fifths for the work. With *On limit: Fail* there is no reserve. A request that runs into the limit itself still fails loudly. No migration.
