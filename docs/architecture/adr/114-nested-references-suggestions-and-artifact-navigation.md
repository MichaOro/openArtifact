# ADR-114: Nested references, shared reference suggestions and one artifact navigation

- **Status:** Accepted
- **Date:** 2026-11-29
- **Amends:** [ADR-108](108-pinned-cards.md) (the pin shows in the dialog)
- **Amended by:** [ADR-120](120-lists-are-arrays-in-data.md) (`.length`), [ADR-121](121-for-each-as-a-branch-with-a-back-edge.md) (the reference kind `loop`), [ADR-122](122-repeat-rounds-the-progress-rule-and-the-limit.md) (`loop.round`, `loop.max_rounds`), [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md), [ADR-147](147-the-mapping-explorer-lists-what-a-mapping-can-take.md)
- **Relates to:** [ADR-064](064-the-card-is-a-source-of-the-run.md) (the card as a source), [ADR-102](102-secrets-only-through-credentials.md) (no secret in a text),
  [ADR-089](089-card-less-dry-run-and-action-by-itself.md), [ADR-040](040-agent-tools.md) (the tool loop)
- **Implemented in:** `engine/context.py` (`RunView._through`, `unresolved_references`), `agents/tools.py`, `agents/runtime.py`, `agents/loop.py` (section 1); `graph/nodes/agent.yaml`, `editor/reference-completion.js`, `agents/editor-page.js` (2); `web/navigation.py`, `templates/components/nav.html`, `task-dialog.css` (3, 5); `components.css`, `header-tools.js`, `tasks/pin-model.js`, `tasks/artifact-dialog.js` (4); `distribution.py` (`_rail`), `tasks/create-draft-model.js`, `tasks/workbench-draft-model.js`, `tasks/workbench-draft-view.js`, `tasks/processing.js`, `tasks/field-rail.js`, `tasks/main.js`, `templates/components/workbench_draft_modal.html`, `api/runs.py` (5); tests `tests/test_nested_references.py`, `tests/js/reference-completion.test.mjs`, `tests/e2e/test_dialog.py`, `tests/e2e/test_create_rail.py`, `tests/js/create-draft-model.test.mjs`, `tests/js/workbench-draft-model.test.mjs`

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
  Tools whose arguments are data that stay in the run (the answer format and the Hand Over Tool, `Tool.data_only`) are not checked: their text is
  never read for `${...}` (ADR-080), so a text that looks like a reference is kept (addendum 2026-11-30, after the full suite found the regression).
- The body shown on the board (`body_resolved`, ADR-064 addendum) keeps its one level: it is a display and leaves a name it does not know as written.

**Open work.** References are resolved through card fields in `RunView.render` for every text that goes through it, but the WARNING at the step and the refusal of a tool call with an unresolved reference exist only for the agent node today; the other nodes pass an unresolved `${card.x}` on as text.

**Checked in a browser and per node (follow-up).** `tests/test_nested_card_references_nodes.py` runs a field that holds `${card.repository}`, named by
`${card.prompt}` in the setting, through the HTTP node (URL path and query, header, body: what the fake server receives), the GitHub node (repository and
number: the route the fake GitHub receives), the Artifact node (the comment written), Set, If, Switch, SQLite (the bound value), the inputs an action node maps
and the outputs an action hands back; each resolves through, and a circle or a depth beyond five fails the node with the message above and sends nothing.
The Execute Command node does not resolve through on purpose: its script is not a text with references, it reads the run's context as data, where the field
stands as written. A name written in the setting itself that the card does not have fails the node; only a name *inside a field* stays as text (the open work
above, pinned by a test for the HTTP node).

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

**What the list offers, clicked through (follow-up).** `tests/e2e/test_reference_lists.py` types `${` into the fields in a browser. A group is drawn only when
it has a candidate: the card always, `input.` when the Trigger declares an input, `var.` when a Set or Execute Command node declares a variable, a node as
`(Name).` when it leaves a result, `secret:` only in a field with `references: all` (HTTP request and its tool) and only when a secret is stored. An HTTP node
straight after the Trigger therefore shows `card.` alone, and `${node:` shows nothing, until an earlier node, an input or a variable exists; with them it
offers every group, in URL, headers and body alike. No field was found where the list offers less or more than its renderer accepts.

**Where results of earlier nodes enter an agent (follow-up, 2026-11-29).** A prompt never names a node, a variable or a secret (`agents/render.py`, on purpose),
so `${(Node).field}` typed in a prompt offers nothing. The results of earlier nodes (an HTTP node, an Artifact node, any `data` field) reach an agent node only
through its **input mapping** (setting `inputs`, one `name = value` per line; the value may hold `${(Node).field}`, `${var...}` and `${card...}`, and the Inputs
fields offer all of them: `tests/e2e/test_agent_node_mapping.py`, `tests/test_card_source.py` for the run); the prompt then uses `${input.NAME}`. An input
the agent takes from the artifact is fixed and cannot be mapped.

**Consequences.** In the prompt override of an agent node, `${input.` offers the inputs the agent declares first, then those of the Trigger, and says whose
they are (the node passes the agent's list through `source.agentInputs`). The list of a prompt ends with the line "Results of other nodes: map them in
Inputs, then use `${input.NAME}`" (and shows it alone for a typed node, variable or secret reference). An agent whose inputs all come from the artifact has
no input that can take a node result: its Inputs area says so instead of staying empty.

## 3. The Fields entry sits on the axis of the rail (defect 5)

**Context.** The entry "Fields" of the artifact dialog's rail is the shared `nav-group` entry (a `.nav-section`, ADR-044). The rail's own CSS undid two
things the sidebar relies on: `.card-nav__custom .nav-section { margin-inline: 0 }` took away the negative margin that puts the section's padding and border
outside the icon column, so the icon sat 5 px (`--space-1` + 1 px) to the right; and `.card-nav[data-state=collapsed] .nav-group .nav-link { width: auto }` made
the link as wide as its content, not as wide as the rail like the others.

**Decision.** The cause is removed, not nudged: both rules are deleted, so the entry is the same component with the same spacing as the other entries and the
section's frame hangs outside the icon column as in the sidebar. A browser test measures the icon centre, the left edge and the width of every entry,
collapsed and expanded, with and without fields.

## 4. A pinned card is visible in the dialog (defect 4)

**Context.** The pin entry of the rail looked the same pinned or not (only its words turned into "Unpin card"), and the header said nothing. Its state was already
read from the card (`pinned`, ADR-108), and the dialog follows every change (the entry's own click, a `task.updated` event: `refreshView` calls `showPin`).

**The look of an on entry.** The UI has one concept for a pressed toggle, which the existing elements share: tinted with the accent (`--btn-chip-on-bg` =
`--accent-soft`) **and** framed in the accent colour, the frame never coming and going in size (`chip-button[aria-pressed]` in `forms.css`, the edge style bar in
`editor.css`, the summary tiles in `executions.css`; the catalog lists the chip as *Chip (toggle)*). `aria-current` (tint plus a left bar) means "this page" and
is not a toggle. So the rail takes the same: `.nav-link[aria-pressed="true"]` in `components.css` gets the tint, an inset 1 px ring in the accent colour (inset, so
the entry keeps its size) and an accent icon. It is keyed on `aria-pressed`, so it holds for every toggle of the rail; the registry declares such an entry
(`NavActionEntry(..., toggle=True)`, Pin card is the only one) and the page sets the attribute. No new pattern, no per-entry style.

**The pin in the header.** The icon of the board's card (`icon("pin")`, `.task-card__pin` is its place there) stands in the dialog header between the number and the
close button, as an entry of the existing header icon list (`components/header-tools.js`: order number 10, pin 15, origin 20, close 30; drawn only while the card is
pinned, no gap, anchored at the right edge). It is passive (an image with the label "Pinned"): the toggle is the rail's entry. `pin-model.js` `pinView(task)` is
the one function that says pressed and which words, used by the rail and the header.

## 5. One rail for creating and for a saved artifact (defect 3)

**Architecture check.** The entries of the rail already are independent components: each is a registered entry (`web/navigation.py`: `NavFieldEntry`,
`NavActionEntry`, `NavGroupEntry`, `NavDividerEntry`, one registry, one `nav_items` macro), and the behaviour of Lane, Status and Labels already worked for a
card that is being created (`artifact-dialog.js` keeps `status`, `stateChoice`, `labelChoice` and `#create` sends them; the handlers in `tasks/main.js` branch on
`editing`). The only thing that kept the create dialog without a rail was `cardNav.hidden = !editing`. So no second implementation and no new abstraction: the
abstract definition is the registry, its specialisation is one attribute.

**Decision.**

- A registered entry says where it exists: `only="edit"` (a saved artifact), `only="create"`, or nothing (both). The template draws it as `data-nav-only`, the
  dialog sets `data-context="create|edit"` on the rail, and one rule in `task-dialog.css` does not draw an entry of the other context. CSS, not the `hidden`
  attribute, so the read-only window of an archived card (which hides Delete and shows *Remove from archive* with `hidden`) is not in the way.
- For a saved artifact only: Archive, Delete, Remove from archive (`only="edit"`). Everything else is offered while a card is created too: Lane, Status, Labels, Parent,
  Pipeline, Needed fields, Stage, Action, Fields, Pin and Workbench, collected in the browser and saved with the artifact by the one create request. The dialog's width is
  the same as before (the form column plus the collapsed rail); its height follows the rail, which has more entries now, and stops at the window (the rail scrolls, `task-dialog.css`).

**First slice, built.** `TaskCreate` takes `pinned` (ADR-108, addendum), so one request makes a pinned card. The entries keep the draft of the card in `ArtifactDialog.cardDraft`
(`tasks/create-draft-model.js`: `withParent`, `withTarget`, `withFields`, `withPinned`, `createPayload`); the draft is dropped when the dialog closes, whatever the way, and nothing is
sent before *Create*.

- **Parent:** the same list as for a saved card (`parentChoices`, through `parentChoicesFor`): the cards of the board, not archived ones, no card is its own parent.
- **Pipeline, Stage, Action:** the same three entries as for a saved card (`StartTargetRail`, owner `NEW_CARD`); no pipeline is suggested, and after a pipeline is chosen the stage and the action
  are its first ones. The choice goes into the create request; creating never starts processing. **Needed fields** appears when the pipeline needs one; `GET /api/pipelines/{id}/needed-fields`
  answers it for a card that has no id yet (the route of a card, with what a new card has: the defaults).
- **Fields:** `FieldRail` keeps its component; its `save` hands the value to the draft (`ArtifactDialog.collectFields`) instead of the server. A refusal of the create request (422, `Field NAME: ...`) is
  shown under that field (`FieldRail.showProblems`) and the dialog stays open with every value.
- **Pin:** the entry toggles the draft; the card is created pinned.
- **Workbench:** the entry opens its own small window (`workbench-draft-modal`, `tasks/workbench-draft-view.js`), not the read-only explorer. The files stay in the browser's memory
  (`tasks/workbench-draft-model.js`) with the limits of an upload to a saved card (text only, one file's size, the number and the total of `workbench_max_*`, a name once, case ignored). After the card
  exists they are sent one by one to `POST /api/tasks/{id}/workbench/upload` (ADR-123, addendum). A file the server refuses leaves the card as it is and is named in an error of the board.

**Addendum 2026-11-30 (card #224, the lists of an agent node).** The scope model is unchanged. What changed is how it is shown. Every group of the `${` list has an
icon from the shared set (card, plug for inputs, tag for variables, key for secrets, the kind's own icon for a node), and the detail text of a node group is
translated. In an agent node, the inputs the agent takes from the artifact are listed under *Inputs* as read-only lines with the way to use them
(`${input.NAME}` in a prompt) and, when no input takes a node result, a button that opens the agent's editor to add one. The server's two warnings about an input
no prompt uses stay English in the API; the page maps them to its language (`problemText` in `agents/model.js`).

**Addendum 2026-11-30 (ADR-116, addendum 3).** The nested resolution of section 1 also decides whether a card field *has a value* for the start check of a pipeline: a field
whose text resolves to nothing counts as empty (`engine/needed_fields.py`), a circle or too deep a chain as a field that does not resolve. The rail gets one more entry between
*Pipeline* and *Stage*, **Needed fields** (`NavGroupEntry("needed")`), which reuses the component and the save path of *Fields*.

**Addendum 2026-12-01 (ADR-121).** A fifth kind of reference, `${loop.NAME}` (`item`, `index`, `count`, and `round`, `max_rounds` for the Repeat of card #239), reads the frame of the innermost loop (`RunContext.loop`) and fails outside a loop with a text that says where it works. It is in the one pass of `RunView.render` like the others: its value is put in and never read again.
In the path of a URL its `/` is kept and an unsafe path is refused. The grammar (`CANDIDATE`, `_ANY`, `_LEFTOVER`, `parse`), the check before publishing and the prompts of an agent (a prompt takes no `${loop...}`) know the kind.

**Addendum 2026-12-01 (ADR-122).** `${loop.round}` (from 1) and `${loop.max_rounds}` are read from the innermost frame of kind `repeat`, `${loop.item}`, `${loop.index}` and `${loop.count}` from the innermost of kind `each`, so a For Each in a Repeat (and the other way round) reads both. `max_rounds` is the limit that counts (the lower of the node and the operator). Neither takes a field path.
