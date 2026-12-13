# ADR-146: A long text is handed over as text; a failed entry of an action leaves a step

**Status:** Accepted  
**Date:** 2026-12-07  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md) (what a reference to a text that went to a file does), [ADR-083](083-inputs-and-outputs-of-actions.md) (a failure at the entry of an action is a step)  
**Amended by:** [ADR-175](175-the-output-of-an-agent-with-an-answer-format-is-the-whole-answer.md) (`output` of an agent shows the text of a field left in a file)  
**Implemented in:** `openartifact/engine/context.py` (`resolve`, `spilled_references`, `RunView.render`), `openartifact/engine/runner.py` (`_view_with_files`, `_record_failed_entry`, `_run_actions`), `openartifact/graph/preflight.py` (`reference_unterminated`), `tests/test_text_handover.py`, `tests/test_failed_entry.py`, `tests/test_action_contract.py`  
**Affected chapters:** [execution nodes](../../guides/execution-nodes.md), [agents](../../guides/agents.md)

## 1. Context

ADR-142 gave every content text the standard length of 100,000 characters and made what the run context cannot keep (a document over 16 KiB) a file of its
node, with a marker `{"spilled_to_file": "output_NAME.md", "characters": N}` in the `data`. It also made a reference `${node:ID.data.NAME}` to such a marker a
failure that tells the reader to write `${node:ID.file:output_NAME.md}` instead.

That broke the use the limit was raised for. An action hands a user prompt and a system prompt, together about 15,000 characters, from its Output to
the Trigger of the next action. The longest of them went to a file, the reference to it failed, and the notation that works for a text of 2 KB did not work for
one of 13 KB. The user had to know the size of the text, which the system keeps and the user does not see. A reference `.file:` fails for a text that is short
enough to stay in the data, so there was no notation for both.

The failure had a second effect. The action that took the text failed at its entry, before a node of it ran. A failed entry left no step: the flow
showed no visit for the action, no count on the error edge that led the run back, and the reason stood nowhere. A run that goes back along the
error edge for every round looked like the same first round.

## 2. Decision

**The system turns a file back into the text.** A reference `${node:ID.data.FIELD}` (or by name, `${(Name).data.FIELD}`) that reaches a marker is the whole text
of the file the marker names. It is so wherever a reference is valid: the inputs an action maps, Edit Fields, the settings of a node, the prompts of an
agent, the values of a condition. One notation for a short and a long text; the user never sees the file.

- **How.** Before a node runs, the engine loads the files its settings refer to (ADR-119). It now also loads the file of every `${node:...data.FIELD}` in the settings
  whose field is a marker (`context.spilled_references`), and `resolve` reads the text from them. Only what a setting names is loaded; a text is not copied into the
  run context. A reference that cannot be resolved is left to fail when the node reads it, with its own reason.
- **No marker passes for a text.** Where the file was not loaded (a place that renders without the files of the execution) the reference fails with
  `the text of node "NAME" (N characters, too long to keep in the data of the run) is kept in the file F of the run, which could not be read here`.
- **Not marked as data.** The text of a file read with `.file:` goes into an agent prompt between two lines that say it is data and no instruction (ADR-119). The
  text of a `.data.` reference is put in as it is, as every text of the data is: the user's own prompt that arrives from another action stays an instruction.
- **`.file:` stays** as the explicit way to read the file of a node, for what an agent or a Code node returns as a file.
- **Not changed.** The 100,000 characters, the refusal of a longer text with its message (`'NAME' is longer than 100000 characters`), the 16 KiB of the
  document, the 64 KiB of the context, the 512 KiB of the inputs together, the files of an execution that last until it ends.

**A failed entry is a step.** When the inputs of an action cannot be bound, the engine records a failed step of the Trigger of its definition (the node that declares
the inputs): `kind` trigger, the definition and the action, outcome `fail`, error kind `invalid_input`, the reason, no port. The flow then has a visit for
the action that ends with *fail* and leaves by the error edge, and the edge is counted every round; the reason is shown at the Trigger and, with it, at the action
(`engine/flow.py` and the execution view need no change: a step belongs to the visit by the node id of its graph). An action that did not run has no visit, as before.
One step is written for the last try of an action that retries.

**A reference that was cut off is an error before publishing.** The check before publishing (ADR-082) flags a `${node:`, `${var.`, `${card.`, `${input.`, `${loop.` or
`${(Name).` that has no `}` before the end of its line (`reference_unterminated`), in any setting.

## 3. Consequences

- The goldens of the contract stay as they are: no field was added.
- A pipeline that wrote `.file:output_NAME.md` for a long output keeps working; one that wrote `.data.NAME` works for every length.
- A long text that is read many times is loaded once for each node that refers to it. A node that is run again loads it again.
- A failed step of a Trigger exists now. Consumers that read Trigger steps as always passing must look at the outcome.
- Not decided here: that a failed entry ends the run instead of taking the error edge, and a bound on rounds that fail the same way at the same place (ADR-061 is unchanged).
