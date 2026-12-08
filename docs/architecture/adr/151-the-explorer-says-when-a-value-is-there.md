# ADR-151: The mapping explorer says when a value is there, and opens from the menu of a released line

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-147](147-the-mapping-explorer-lists-what-a-mapping-can-take.md) (the explorer says for each value whether it is there for the node it is opened at, lists the id of the artifact and the loop values of that node, and has a third way to open)  
**Amended by:** —  
**Implemented in:** `openartifact/static/js/editor/availability-model.js` (`availabilityAt`), `mapping-model.js` (`withAvailability`), `explorer.js`, `reference-completion.js` (`CARD_BUILT_INS`), `add-menu.js` (`openFrom`, `extra`), `connect-menu.js`, `editor.js`, `openartifact/static/css/explorer.css`, `editor.css`, `openartifact/i18n/locales/*.json` (`editor.mapping.avail_*`, `editor.mapping.seen_from`, `editor.connect_menu.mapping_hint`, `editor.reference_completion.card_id`); no migration, no route  
**Affected chapters:** [UI catalog](../../guides/ui-catalog.md)

## 1. Context

The explorer (ADR-147) lists what a mapping can take, but a value that is listed is not always there when a node reads it: the node it comes from may lie behind one branch of an If, in the
branch of a loop, behind an error line, or after the reader. The suggestions never said so, and the check before publishing says it only once a reference is written. Three smaller
gaps stood beside it: the menu that opens when a line is let go on the empty canvas offers node kinds only, the explorer did not list `${card.id}` although the resolver resolves it, and it
did not list the `${loop.NAME}` values a node in a loop branch may read although the suggestions at that node do.

## 2. Decision

**One source stays the only one.** `candidatesFor` (`reference-completion.js`) is still the one function that knows what can be mapped. Nothing below adds a second list, a second reference format or a
resolver: what a click inserts is not changed by any of it.

**Availability, seen from a reader.** Opened at a node (its bar, its window, its menu, the released line) the explorer has a *reader*: the selected node. Each node's row and each value below it
carries a word, with a tooltip, in English and German, and the row's accessible name says it too (not by colour alone). The word comes from `availabilityAt(nodes, edges, readerId)`, a pure function
over the connections of the graph. The lines into the `next` input of a loop are no way in front of a node (as in `graph/preflight.py`, `check_branch_order`). For another node S:

| Word | Rule |
|------|------|
| *available* | S is in front of the reader on every way from the trigger: without S, the reader cannot be reached from the trigger |
| *conditional* | S is in front of the reader on some way only (behind one branch of an If or a Switch, behind an error line, on a way round a cycle), or S is in the branch of a loop that lies in front of the reader while the reader is not in that branch (the loop may have run for no item) |
| *not yet* (`later`) | S is not in front of the reader: it comes after it, or lies in a branch the reader is not in |
| *unknown* | the graph does not decide it: S, or the reader, is not reached from the trigger (an unfinished graph, or no trigger) |

No word at all (`null`, nothing is shown) when there is no reader (the symbol under the "+"), when the reader is not in the graph, and in a graph with stages: the way from stage to stage of a pipeline is
not told by these lines alone, so a pipeline is not judged. The reader's own row has no word (a node does not read itself), and neither have the general sources (the artifact, the time, the inputs, the loop
values, the variables): they are not the result of a node on a way. A line says which node the answer is seen from; clicking another node's row makes that node the reader. The explorer still stores nothing.

**The entry in the menu of a released line.** The menu that offers the node kinds for a line let go on the empty canvas has one more entry, *Mapping explorer*, under the line that says where the line comes
from, apart from the kinds. It opens the explorer at the node the line comes from and adds no node and no connection; the kinds keep their filter by the dragged port. The trigger, the output, the end
and a stage have no such entry, as in their own menu. There is no new permanent icon.

**What the catalogue lists, by category.**

| Category | In the explorer |
|----------|-----------------|
| System values | `${now}` (listed before) |
| Context of the run | `${card.title}`, `body`, `text`, `number`, the fields of the artifact (listed before) and now `${card.id}` (the resolver's `BUILT_IN_CARD`; a test holds the editor's list equal to it); `${input.NAME}` (listed before) |
| Node outputs | the fixed fields of a result, `data.*`, files, lists (listed before) |
| Runtime values | `${loop.NAME}` for the names a node may read (`loopNamesAt`), only when opened at a node: they exist only in the branch of a loop; with no reader they are not listed |
| User variables | `${var.NAME}` as the nodes that set them declare them (listed before) |
| Not listed | `${secret:NAME}` stays out on purpose (never listed, ADR-147) |

**Guards.** A guard leaves nothing a reference can name from the node it watches: the resolver knows no reference to a guard (`parse` in `engine/context.py` has `node`, `var`, `card`, `input`, `loop` and `now`).
The facts of a firing reach the guard's *own* action as run variables (`${var.guard_name}`, `guard_firing`, `guard_runs`, `guard_elapsed`, `guard_idle`, `guard_errors`, `guard_passes`, `guard_last_status`,
`guard_execution`, `guard_task`, and, only when the guard's condition or the run has them, `guard_cost`, `guard_agent_*` and `guard_lane_*`), which belong to that action's editor, not to the node. Nothing
of this is listed under a node; it is left until it is decided where, and in which editor, they are shown.

## 3. Consequences

- A value that is not there yet, or only on some ways, is told before a reference to it is written; the check before publishing keeps the last word and is not changed.
- The rule is read from the connections alone, so it follows what the user draws. It says what the graph shows, not what a run did: a condition that always holds still makes the other branch *conditional*.
- A node in a loop branch read from behind the loop is *conditional*; the name of the loop's value (`${loop.item}`) is not offered outside its branch, as before.
- The menu of a released line is one row taller; where the room below the pointer is short it opens upward, as it did.
- The golden files of the assets change; there is no new route and no migration.
