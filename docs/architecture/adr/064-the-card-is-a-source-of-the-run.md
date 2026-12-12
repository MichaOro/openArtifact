# ADR-064: The card is a source of the run

**Status:** Accepted  
**Date:** 2026-11-24  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-044](044-artifact-fields.md) (custom field names), [ADR-045](045-agent-editor-progressive-disclosure.md) (inputs have a source: a value or the artifact; the prompt rule stays)  
**Amended by:** [ADR-077](077-markdown-in-long-texts.md)  
**Implemented in:** `engine/context.py` (`BUILT_IN_CARD`, `check_card`, `card_problems`, `preview_references`), `artifact_fields/service.py` (`card_of`), `engine/runner.py` (`RunEngine._refresh_card`, update 2026-12-12), `api/previews.py` (`POST /api/previews/references`, also under `/api/v1`), `agents/schemas.py` (type `artifact`), migration `0051`, editor: `reference-completion.js`, `reference-preview*.js`, `agent-inspector.js`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [agents](../../guides/agents.md), [concepts](../../guides/concepts.md), [API reference](../../guides/api-reference.md); arc42 [building blocks](../arc42/05-building-block-view/05.04-frontend-components.md)

## 1. Context

A run knew only the custom artifact fields as `${card.NAME}`, not the title or the body. An agent that was given nothing
mapped ran with empty inputs and the model answered that "the text is empty". Prompts accept only `${input.NAME}`
(ADR-045); that rule stays.

## 2. Decision

- **Built-in references.** `${card.id}`, `number`, `title`, `body` and `text` always exist next to the custom fields.
  `text` is derived (`#<number> <title>` and the body) and not stored. They are a **copy** of the card that the run reads
  again before each node (update 2026-12-12; until then it was taken once, when the run started), like the fields. They are also in `card` of a Code node's `context.json`. An unknown name is refused and lists the
  names that exist.
- **Reserved names.** A custom field cannot be named like a built-in (422). Migration `0051` renames existing clashes
  (suffix `_field`) in `artifact_fields`, in the keys of `tasks.field_values` and in `${card.old}` of node settings.
- **Every defined field is a key.** A field nobody filled is an empty text (`""`) when it is referenced in text, not
  `null`; a name that is not defined at all is refused (warning when saved, error in the run).
- **A card too large is refused, never cut.** The card as a whole is limited to 2 MiB at run start (422; it was 40 KiB until 2026-12-12, which refused cards that a user can save: a body of 100,000 characters is more than 100 KiB in UTF-8). The card is held beside the 64 KiB of the context, like the inputs, so it does not push node results out of it ([ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), addendum of 2026-12-12).
- **Every input of an agent has a source (revised 2026-11-24).** `source` is `value` (with a `type`: `string`,
  `number` or `boolean`; mapped in the action's node, required or optional, with a default) or `artifact` (with a `part`
  of the artifact the run belongs to: `title`, `body`, `title_body` = `#<number> <title>`, a blank line, the body,
  `number`, or `comments`). An artifact input is **fixed by the definition**: it has no mapping field in the agent node,
  no required flag and no default, and the API refuses (422) a node that maps it ("input 'x' comes from the artifact
  and cannot be mapped in the action"). A line left in a node for an input that became an artifact input is **ignored**
  by a run and shown in the dialog as stale with a *Remove* button. `comments` is all comments of the artifact, oldest
  first, read when the node runs, each as "<author> (<kind>), <date time>: <text>"; one input is limited to 64 KiB and a
  larger value fails the node with a clear message, it is never cut. A run without an artifact fails the node
  ("this agent needs an artifact, but the run has none"). The old shape (`type: artifact`, no `source`) reads as the
  source `artifact`, part `title_body` (migration 0052 writes it down and takes the now-ignored lines out of the nodes).
  There is no pre-fill of the node, no `${card.text}` copy and no `artifact` type choice any more.
- **The card is a source, never an implicit part of the request; the prompt decides.** Nothing about the card is added
  to the model's request on the side. The card text reaches the model only where the author wrote `${input.x}` in a
  prompt and `x` takes the card (an artifact input, or a value mapped to a card reference); an input no prompt uses is
  not sent. The node dialog says so calmly (a warning, not an error): "Input epic comes from the artifact but no prompt
  uses it: the agent does not receive it".
- **No resolved preview.** `POST /api/previews/references`, the "Preview with card" choice and the resolved line under
  fields were removed again (the owner's decision); the editors show general examples instead (the Quick test of an agent
  uses a fixed sample per part: title "Example artifact", an example body, number 1, two example comments).
- **Typos.** A `${card.x}` that names nothing is a warning when the node is saved (also in the agent dialog) and a clear
  error in the run; it is not refused when saved, like the other reference hints.

- **The body with its references filled in (2026-11-25).** A body may hold `${card.title}`, `${card.number}`,
  `${card.id}` and `${card.<field>}`; only the original is stored. One pure function
  (`artifact_fields/body.py`, `resolve_body(body, card, max_words=None)`) fills them in: `${card.body}` and
  `${card.text}` (a body cannot contain itself), `node`/`var`/`secret` references and names the artifact does not
  have stay as written, one level only, an empty field is empty text, numbers and booleans render as compact JSON.
  Where it is used: the single read (`GET /api/tasks/{id}`, `/api/v1/artifacts/{ref}`, MCP `get_artifact`) returns
  `body` (original), `fields` and `body_resolved` (`null` when nothing was filled in); the list returns `preview`
  (the first `PREVIEW_WORDS = 60` words, filled in, `null` when the body has no reference, then the client cuts the
  original as before). The preview reads the text token by token and stops when the budget is spent, so a body of ten
  thousand words costs what a short one does, and a body without `${card.` is not scanned. The budget is 60 words, not
  25: the board never cut by words (CSS clamps at six lines), 60 keeps the look. Saving a body with a reference that
  names nothing answers with `warnings` (never a refusal; not part of the events). The events carry `body_resolved`
  and `preview`. The card a run starts with holds the RESOLVED body, so `${card.body}`, `${card.text}` and the
  agent's artifact inputs read the finished text; titles are never filled in. The artifact dialog shows the finished
  text with the no marker and no toggle (Edit shows the original); an open
  dialog and the board refresh when the fields change. No migration.

- **`${card.NAME}` in every prompt (2026-11-25, replaces "a prompt takes only `${input.NAME}`").** The fields of the card
  are there for every agent, so a user prompt and a system prompt, in the agent and in a node's override, may read
  `${card.title}`, `${card.body}`, `${card.number}`, `${card.id}`, `${card.text}` and any custom field without an input
  being declared: the value is the one the card of the run has when the node runs (two cards, two values). `node`, `var`
  and `secret` references stay refused in a prompt. `fill()` (`agents/render.py`) replaces `${input.x}` and
  `${card.x}` in one pass (a value that looks like a placeholder stays text); a field the card does not have fails the
  run with the names it has, and a run without a card names that. The Quick test takes example values of card fields
  (`card` in the preview request); without them a `${card.x}` stays as written. Setting a system prompt of its own in
  a node switches it on (`resolve.py`): the node has no "Use system prompt" switch, the agent's editor keeps it. The
  version of the agent a node runs is a `vN` badge next to the close button of the node dialog (published time on hover,
  a click asks before it opens the agent).

## 3. Consequences

- A run's inputs no longer depend on the author having defined a field for title and body.
- `${card.title}` in an old node that meant a custom field called `title` was migrated; the downgrade reverses it.
- Date fields do not exist (kinds: text, number, yes/no, choice); a date is a text field and stays as typed.

## Update (2026-11-26): Markdown in the long texts

The body is drawn as Markdown (bold, italic, strikethrough, bullet lists), with the `#12` links and the marks of filled in references inside the formatting; Edit shows the text as written and has the Markdown bar ([ADR-077](077-markdown-in-long-texts.md)).

## Update (2026-12-06): the board's list leaves out the long texts

`GET /api/tasks` returned the whole body of every card, though the board draws the first words only and the dialog reads the card
itself. On a board of 120 cards with texts of about 4 KB that was 600 KB, 460 KB of it card text. The list now takes `?body=full|preview`:

- **`full` is the default and what every other reader gets** (the integration API `/api/v1/artifacts`, the MCP tools, the assistant's
  tools, the archive): nothing about their answers changed. **`preview`** is the board's choice (`listBoardTasks` in
  `tasks/api.js`, the card list of the dry run tab, which reads titles and numbers only).
- **What `preview` changes.** A body of more than `PREVIEW_WORDS` (60) words is left out: `body` is `null` and `preview` holds its first
  60 words, cut at a word and ended with the same ellipsis as before (`artifact_fields/body.py`, `cut_preview`; with references the
  filled in text as before, `preview_or_none`). A body of 60 words or fewer stays in `body` and `preview` is what it always was (`null`,
  or the filled in text of a body with references), so a short card opens at once. The cut reads at most 61 words of the text.
- **Who reads the text of a listed card.** The board's card draws `preview ?? body` (`cardPreview`); the search of the board looks at
  the title and the number only; the archive and its search keep asking for the whole text. The dialog (view, Edit, the copy button, what the
  assistant is told is on the screen) needs the whole text: `showTask` reads the single artifact first when `bodyOmitted(task)` (no `body`,
  a `preview`) and opens the dialog with it, so the dialog is fitted to the real text; when that read fails the dialog does not open
  and the board says why. `startEdit` does nothing for such a record, so a preview can never be saved over the text. The events of a change
  and the single read carry the whole body, as before.
- A preview is cut by words only: a text that is one very long word is not cut.

## Update (2026-12-12): the card of a run is read again before each node

**The fault.** `${card.title}`, `${card.body}` and every field were read from the copy the run took when it started, while an Artifact node (*Get*) and the board
tool of an agent read the card as it is. One body gave two values, depending on who asked. A loop of a pipeline (Gap Analysis, then Gap Resolver, which writes the
body of its own card with an Artifact node) showed the analyst in round 2 the body of the run's start, so it asked again what was settled.

**The rule: one body, one value, whatever the source.** Every `${card.NAME}` (title, body, text, number, id and every field, by whatever name the user gave it) is the
card as it is when the node starts: the value an Artifact node or the board tool would return at that moment, whoever changed it (a person, another run, an earlier node
of this run). Nothing is kept from the start and no field is treated by its name; the earlier decision that the fields a pipeline needs stay frozen (ADR-116, addendum 3,
point 4) is withdrawn.

- **Where.** `RunEngine._refresh_card` reads the card with `card_of` (one read, one query for the fields) and replaces `context.card`. It runs before each node of an action
  definition (the Output node too, which builds the outputs from it), before a branch node (If, Switch, Timer between actions or stages), before the mapping of an action's inputs and
  before the mapping of a called pipeline's inputs. The context's card changes only there, between nodes: a node sees one card from its start to its end, so a node that clones the
  repository `${card.repository}` names uses the value its field has when that node starts, and it cannot change under it. What is stored with each step holds the card of that
  step. A start that resumes after an answer reads at the start and again at its first node; a run that waited for the quota and goes on reads at its next node.
- **The start stays the gate.** `check_card` and the check of the needed fields (`needed_fields.check`) still refuse a start that would fail at its first node. `snapshot["needed_fields"]`
  stays as a record of what the start saw; no node reads it.
- **Dry runs.** They read the card as well: a dry run writes no card (writes are skipped), so what it reads is what the store has, the same a *Get* in that dry run reads, and nothing
  differs from a skipped write. An observed run likewise.
- **A card that is gone.** Deleted or not readable while the run goes on: the last copy stays and the run goes on (a card that is archived is still read).
- **The bound.** The card of a run may hold 2 MiB (`CARD_LIMIT_BYTES`, ADR-142 addendum 2026-12-12), at the start and before each node, so every card a user can save runs. A card that grew past it
  (a body whose references multiply a long field) is neither taken nor cut: the run fails before the next node with the message of the start. The action a guard runs keeps its copy instead.
- **Guards.** The copy of the context a guard's own action works on is refreshed the same way before its nodes.
- **Out of scope, not designed.** A long-lived coding-CLI session with its own branch and worktree (ADR-116) must not have those changed while the session is open. If such a
  session is built it needs its own rule for what stays fixed while it is open; nothing of it is decided or built here.
