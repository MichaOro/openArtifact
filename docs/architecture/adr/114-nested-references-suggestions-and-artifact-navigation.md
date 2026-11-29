# ADR-114: Nested references, shared reference suggestions and one artifact navigation

- **Status:** Accepted
- **Date:** 2026-11-29
- **Relates to:** [ADR-064](064-the-card-is-a-source-of-the-run.md) (the card as a source), [ADR-102](102-secrets-only-through-credentials.md) (no secret in a text),
  [ADR-089](089-card-less-dry-run-and-action-by-itself.md), [ADR-040](040-agent-tools.md) (the tool loop)
- **Implemented in:** `engine/context.py` (`RunView._through`, `unresolved_references`), `agents/tools.py`, `agents/runtime.py`, `agents/loop.py`;
  tests `tests/test_nested_references.py`

Card #209 joins five defects. This ADR is one record with a section per defect.

## 1. Nested references (defect 1)

**Context.** Card #98 has a field `promt` that holds `${card.repository}`; the agent prompt `${card.promt}` left the inner reference as text, the model
passed `${card/repository}` to the GitHub tool and got a 404. A value was pasted as it was, "in one pass" (ADR-064).

**Decision.**

- Every text that holds references goes through `RunView.render` (agent prompts, node settings, conditions, the artifact node, guards): the rule lives
  there once.
- A value of a **card field** that holds `${card.NAME}` is resolved through. The depth is 5 (`REFERENCE_DEPTH_LIMIT`); a circle is an error that names the
  way round (`circular reference: ${card.a} -> ${card.b} -> ${card.a}`); a result longer than 64 KiB (`RENDER_LIMIT_BYTES`) is an error, never cut.
- Only card fields are read through. The output of a node, an input and a variable stay plain data (they may come from outside). A `${secret:...}` that a
  field holds is never resolved (ADR-102); it stays as written.
- What cannot be resolved inside a field (a name the card does not have) stays as written and is **not silent**: the agent step lists
  `reference ${card.x} was not resolved` (`detail.prompt_warnings`, and in the step's note), and a tool call whose arguments still hold a reference
  (`${card/...}`, `${secret:...}`, ...) is refused with that reason; the tool does not run.
- The body shown on the board (`body_resolved`, ADR-064 addendum) keeps its one level: it is a display and leaves a name it does not know as written.

**Consequences.** A run whose card text held `${card.x}` for a name the card does not have now shows a warning instead of nothing; it still runs.
A body that holds `${card.body}` and is read through `${card.text}` fails with the circle named.
