# ADR-171: An optional input that reads a node that has not run yet takes its default

**Status:** Accepted (by the owner's decision of 2026-12-09)  
**Date:** 2026-12-09  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-083](083-inputs-and-outputs-of-actions.md) (an input that could not be worked out failed the action)  
**Amended by:** —  
**Implemented in:** `engine/context.py` (`NotRunYetError`, `_bind`), `agents/render.py` (`resolve_inputs`)  
**Affected chapters:** handbook pages *Agent inputs*, *Inputs and outputs of actions* and *Variables and references*

## 1. Context

An action may go back to a node before it (a loop: a checker rejects the result and the run returns to the agent that made it). The agent then needs two inputs that only exist from the second round on: the previous result and the reason it was rejected. Its mapping reads nodes that have not run in the first round, and the run failed with `node "X" has not run yet`. The message is right for a field that must have a value, but for an input the author declared optional, with a default, the author has already said what the agent works with when there is nothing.

## 2. Decision

A reference that names a node of the pipeline that has not run yet raises a `NotRunYetError`, a kind of `ContextError`, so that everything that catches `ContextError` stays as it was. For an **optional** input of an agent node (`resolve_inputs`) and of an action or pipeline node (`bind_inputs`) it does not fail: the input takes its **default**, or is empty (`unset`, `None`) when it has none. The step still shows the mapping as the source. A **required** input still fails with the message. Every other error (a node that does not exist, a malformed reference, a field that is missing) fails as before. The text of an input with several references takes the default as a whole when one of them has not run.

The author writes the default so that the agent can tell the first round (`NONE` in the Sentinel's `previous_brief` and `review_findings`).

## 3. Consequences

A loop needs no separate first node without a mapping. The author sees the same step in both rounds, with the source of the input and its state `default` in the first. A typing error in a node name is still caught (the node must exist). The publish check is not changed; a reference to a later node stays a reference to a later node.
