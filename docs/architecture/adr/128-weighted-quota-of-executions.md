# ADR-128: A weighted quota of executions: a weight per kind of agent, in session points

**Status:** Proposed  
**Date:** 2026-12-02  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** — (stage 2 would add a second rule next to [ADR-100](100-limit-of-parallel-executions.md); it changes none of its rules)  
**Amended by:** —  
**Implemented in:** stage 1 only: `engine/quota.py` (pure arithmetic, called by nothing in the engine), the personal settings `execution_quota`, `quota_weight_claude_code`, `quota_weight_opencode`, `quota_weight_internal` (`ui/forms/personal.yaml`, `api/settings.py`), the `quota-conversion` widget (`static/js/components/form-widgets.js`, `quota-model.js`). Nothing starts, waits or stops differently because of them.  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

Card #245 (epic): a running agent loads the host very differently by kind. Measured (card #363, internal agent, a foreign model): one agent is about
1 % of the host (4 cores), 14 at once peak at 18 % CPU; for the external coding agents the owner's experience is "2 sessions are good, the third is at
the limit". ADR-100 limits the **number** of executions, which cannot say "6 internal agents or 1 Claude Code and 1 OpenCode".

The owner decided (2026-12-02): **only a weighted budget, no second hard limit of the count.** What fits into the quota starts; what does not fit does not
start. The owner's example ratios are *1 Claude = 0.9 OpenCode* and *1 internal = 0.2 Claude and/or 0.25 OpenCode*. As pair ratios they cannot hold on one
scale (0.2 / 0.9 = 0.22, not 0.25), so the model keeps **one weight per kind** and **derives** every conversion from them.

## 2. Decision (proposed)

- **Unit: session points.** Weight per kind of agent execution, editable, defaults **Claude Code 1.0, OpenCode 0.9, internal runner 0.2**. A weight is more
  than 0 with at most two decimals (up to 100).
- **Quota:** a number of session points (more than 0, at most two decimals, up to 999) or none (off, the default). No second limit of the count.
- **A start fits** when `sum(weights of the running agents) + weight(new) <= quota`. A start that ends exactly at the quota fits. A quota that is none
  fits everything. Numbers are exact decimals, never floats (`0.2 + 1.0 + 0.2 <= 1.4`).
- **Derived display:** "1 Claude Code = 1.11 OpenCode = 5 internal runner", "1 internal runner = 0.2 Claude Code = 0.22 OpenCode" from the weights, in
  hundredths; never stored, so it cannot contradict the weights.
- **Example (quota 2 / 4, defaults):** 2: Claude + OpenCode (1.9), Claude + 5 internal (2.0); Claude + OpenCode + 1 internal (2.1) does not fit; two
  internal (0.4) leave room for one Claude (1.4), then no OpenCode (2.3). 4: 4 Claude, 4 OpenCode (3.6) with 2 internal more, 2 Claude + 2 OpenCode (3.8)
  with 1 internal more. These are tests (`tests/test_quota.py`).

### Stage 1 (built)

The arithmetic (`fits`, `used`, `conversion_table`, `check_weight`), the four personal settings (read and written through `/api/settings/personal` and
`/api/v1/settings/personal`, written by the browser or an operator like `max_parallel_executions`; a weight cannot be cleared, the quota is cleared with
`null`), and the form section *Weighted quota (not applied yet)* in *Settings › Personal › General*, below *Execution*, with the derived *Equals* lines.
**The section says "not applied yet" in its title and in the help of the quota: no start is refused, delayed or stopped because of these settings.**

### The questions of stage 2, with a recommendation

**(a) Where is it checked: at the start of the pipeline or at the agent node?** *Recommendation: at the agent node.* The kind is a fact of the node
(`NodeKind.AGENT` in `engine/executors.py`, `frozen["runtime"]`: `internal`, `claude_code`, `opencode`); a pipeline may have several agents one after
the other, or none, and a check at the start would have to reserve the heaviest kind for the whole run (a Claude Code agent as the third node would hold
1.0 point during all the stages before it). A reservation is taken when the agent node starts and released when it ends; it is not held between
two nodes, so no run holds one reservation while it waits for another (no deadlock between runs). This is also the meaning of wish 4 of #245
(parallelism in the action, not only in the pipeline). A cheap check at the start stays possible and useful: a pipeline whose single heaviest agent
weighs more than the whole quota can never run and is refused at once (`409`), as a validation and not as a wait.

**(b) What happens when it does not fit: refuse (`409`) or wait?** *Recommendation: wait ("queued") with a time limit; this is the main decision for
the owner.* At the node, a refusal would fail a pipeline that is half done (work and cost lost); a wait loses nothing. The node shows "waiting for quota
(1.9 of 2 points in use)" and takes its turn in **first come, first served** order (a heavy agent is not starved by a stream of light ones; the price is
that a heavy head of the queue holds light ones back, which a later version may relax). The wait ends with a failed node of the error kind
`limit_reached` after a time the owner chooses (suggestion: 10 minutes, a setting), with stop and the emergency stop, and counts against the time limit of
the run. How a waiting node is shown (card #281, the assistant, the queue mock of #235) is the owner's. Refusing at the start (like ADR-100) remains the
rule for the number of executions and for a pipeline that can never fit.

**(c) What is the weight of a running execution?** The weight of **the agent node it runs right now**; 0 while it runs another kind of node or waits. In
the engine one execution is one job (`RunEngine._jobs`, one task per run, nodes one after the other; no `gather` of nodes in `engine/`), so one execution
never has two agents at once, and loops, lists and Repeat rounds run their agent one round after the other. Stage 2 therefore keeps one entry per running
agent node (`kind`) in memory, next to `_jobs`, and calls `fits(running, new, quota, weights)`. If agents ever run in parallel inside one execution,
each is one more entry and the rule does not change. An agent that starts further executions as tools is a question of its own (those are executions
with their own agent nodes; a parent that waits for its child while it holds a reservation could block it: the child must not wait on the parent's
points, to be settled in stage 2).

**(d) The relation to the other limits.** All apply, and the strictest wins: `max_concurrent_runs` (operator, default 8, `429`, ADR-013) and
`max_parallel_executions` (personal, ADR-100, `409 parallel_limit`) count **executions** at the start, as today; the quota counts **agents** at the node.
A run that waits at a node is still an active run, so it holds a slot of both counts: with 8 runs waiting no new run can start. With internal weights of
0.2 the quota would allow more than 8 agents (measured, #363: the limit of 8 was the brake), so the owner must raise `max_concurrent_runs` or accept
8. The runner's `max_parallel` (default 4, ADR-113, a semaphore for all runner jobs) is below all of this: it is the operator's protection of the host and
should be at least the most external agents the quota allows (quota 4 with OpenCode 0.9: 4); stage 2 shows a hint when it is lower. The quota does not
replace any of them.

**(e) Restart.** Like ADR-100: the engine remembers the numbers, reads them at startup (as `refresh_parallel_limit`), and decides from memory, not from
the database. `recover()` ends every row left `running`, so after a restart no reservation exists and none is read from the database; a node that waited
is ended with the run ("Interrupted by restart"). Stage 2 must check what `recover()` does about jobs of the external runner that outlive the
application (the `uncontrolled` list), so that the quota does not start new agents beside orphans it cannot see.

**(f) The defaults and the measurements.** The default weights come from the owner's experience, not from the CPU: the unit is "one Claude Code
session", and "2 sessions are good" is a quota of 2 (suggested when the quota is switched on). By CPU alone an internal agent is lighter than 0.2
(about 1 % of the host against about a third to a half for one external session, grossly 0.03 to 0.05); 0.2 is careful and also covers memory (213 MiB
at most per application, the 1 GiB limit), rate limits of providers and the window of a subscription. The external agents are **not measured yet**
(#363, open point 2): until then all defaults are placeholders, editable, and the quota is off.

## 3. Open decisions for the owner

1. **Wait or refuse** at the node, and the wait limit (recommended: wait, 10 minutes, first come first served).
2. **Check at the node** (recommended) or at the start with the heaviest kind.
3. **`max_concurrent_runs`:** raise the default (8) for runs that wait, or leave it.
4. **0 or empty:** the setting accepts only `null` for "no quota", like `max_parallel_executions` (`0` is `422`); the arithmetic also reads `0` as "none".
   Say if the API should take `0` too.
5. **Dry runs** count like real runs in ADR-100; whether a dry run of an agent node takes points (it may not call the agent) is open.
6. **Defaults and the suggested quota** (2) until the external agents are measured.
7. **Where a waiting node is shown** and whether a notice is posted (#281, the assistant, #235).
8. **Agents that start executions as tools** (see (c)).

## 4. Consequences

- Stage 1 changes no behaviour: the settings are stored and drawn, the arithmetic is tested and called by nothing.
- Stage 2 touches the one place every agent passes (`_agent` in `engine/executors.py`, a shared reservation object in the engine next to
  `_check_parallel_limit` in `engine/runner.py`), a wait that can be stopped, the display of a waiting node and the three limits above.
- One weight per kind is simple and cannot contradict itself; it cannot express a pair ratio that differs from the ratio of the weights (the owner's 0.25).
