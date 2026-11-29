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
  `reference ${card.x} was not resolved` (`detail.prompt_warnings`, and in the step's note), and a tool call whose arguments still hold a context reference
  (`${card/...}`, `${card.x}`, `${var.x}`, ...) is refused with that reason; the tool does not run. A `${secret:NAME}` the model wrote in an argument is
  not refused: it stays literal text on purpose (an existing rule of the HTTP tool), the step only warns when a prompt still holds one.
- The body shown on the board (`body_resolved`, ADR-064 addendum) keeps its one level: it is a display and leaves a name it does not know as written.

**Consequences.** A run whose card text held `${card.x}` for a name the card does not have now shows a warning instead of nothing; it still runs.
A body that holds `${card.body}` and is read through `${card.text}` fails with the circle named.

## 2. One suggestion list for every field that takes a reference (defect 2)

**Context.** The editor has one list for `${` (`editor/reference-suggest.js`, pure part `reference-completion.js`). A setting gets it when its manifest
says `references:`. The agent node's `system_prompt` and `user_prompt` said nothing, so their override fields offered nothing; the agent's own page never
used the list.

**Decision.**

- The two prompt settings of the agent node declare `references: prompt`, a third value next to `context` and `all`. An agent prompt takes the artifact
  (`${card...}`) and inputs (`${input...}`) only (`agents/render.py` refuses the rest), so the list offers exactly those: `candidatesFor(..., { scope: "prompt" })`
  returns the card built-ins, the artifact fields and the inputs of the trigger, and no node result, variable or secret. A secret is never offered
  as a value, and elsewhere only as `${secret:NAME}`.
- The agent's own page uses the same `suggestReferences` for its two prompts; its source is one trigger-like entry with the inputs declared on the page.
- No second list, no copy of the sources: the other reference fields (conditions, Set, HTTP, GitHub, the Artifact node, input mappings) already had it.

**Consequences.** The names of the agent's declared inputs are offered on the agent's page, not yet in the node's prompt override (the node does not hold
the agent's input list; a later change can pass it through `source.inputsOf`).

## 3. The Fields entry sits on the axis of the rail (defect 5)

**Context.** The entry "Fields" of the artifact dialog's rail is the shared `nav-group` entry (a `.nav-section`, ADR-044). The rail's own CSS undid two
things the sidebar relies on: `.card-nav__custom .nav-section { margin-inline: 0 }` took away the negative margin that puts the section's padding and border
outside the icon column, so the icon sat 5 px (`--space-1` + 1 px) to the right; and `.card-nav[data-state=collapsed] .nav-group .nav-link { width: auto }` made
the link as wide as its content, not as wide as the rail like the others.

**Decision.** The cause is removed, not nudged: both rules are deleted, so the entry is the same component with the same spacing as the other entries and the
section's frame hangs outside the icon column as in the sidebar. A browser test measures the icon centre, the left edge and the width of every entry,
collapsed and expanded, with and without fields.
