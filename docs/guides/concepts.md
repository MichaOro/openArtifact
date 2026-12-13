# Concepts

The domain model in plain language: what an artifact is, what a pipeline does with it, and how a run
leaves a record behind. The UI uses these words; the code and the API sometimes use older storage names, listed
at the end. For the decisions behind the model see the [architecture documentation](../architecture/arc42/12-glossary.md).

## The picture

```
 Artifact #12            started in a pipeline
 (a card on the board) ───────────────────────────────┐
                                                      ▼
 PIPELINE      Trigger ──▶ [ Stage A ] ──▶ [ Stage B ] ──▶ Pipeline node ──▶ Complete
                               │                │              (runs another pipeline)
                     ┌─────────┴────────┐       ...
 STAGE A             │  Action 1 ──On Pass──▶ Action 2 ──On Pass──▶ (stage end)
                     │      └─On Error──▶ (stage end or another action)
                     └──────────────────┘
                            │ each action is linked to an
                            ▼
 ACTION DEFINITION   Trigger ──▶ Timer ──▶ Code ──On Pass──▶ HTTP ──On Pass──▶ Output: On Pass
                                             └─On Fail────────────On Fail──▶ Output: On Fail
```

An artifact is carried through a pipeline. The pipeline is a graph of stages; each stage holds actions; each
action runs an action definition, which is a small graph of nodes that do the work (wait, run code, call a
URL). Every start leaves an execution in the history.

## Terms

**List.** A JSON array under a name in the `data` of a node's result (`data.paths` of an agent with an answer format, `data.items` of Split List): no type of its own. `${node:ID.data.paths}` is the whole list as JSON, `${node:ID.data.paths.0}` its first item (counted from 0), `${node:ID.data.paths.length}` the number of items. An item is text, a number, true, false, an object or a list. A list has at most `list_max_items` items (default 200); more fails the node with the error kind `limit_reached`. The reference menu offers a list as the whole list, `.length` and the first item (`.0`); the step detail shows it as a folded, numbered list; the limit is set on *Settings > Personal > Execution* (*Items per list*). See [execution nodes](execution-nodes.md#lists).

**Loop, For Each.** A **For Each** node runs a branch of an action definition once for every item of a list, one after the other; the end of the branch is connected back to its input *Next item*. In the branch `${loop.item}` is the item and `${loop.index}` its number (from 1). It collects a text from every round into its output. A failure in the branch ends the action unless its On Fail leads back to *Next item* (the item is then skipped and reported); a question cannot be asked in a loop. The way back is drawn below the nodes, dashed, with the word *repeats*; on the flow page it shows how often it was gone along (`×8`) and the history groups the steps by item. See [execution nodes](execution-nodes.md#for-each).

**Loop, Repeat.** A **Repeat** node runs a branch of an action definition round after round; the end of the branch is connected back to its input *Next round*. The condition that ends the loop is an ordinary If or Switch in the branch (for example "no gaps found"); the node itself counts the rounds (`${loop.round}` from 1, `${loop.max_rounds}`), limits them (*Most rounds*, 5 by default, and the operator's `loop_max_rounds`) and has a **rule for the marginal gain**: it reads a number (the *Progress measure*) at the end of every round and leaves by *Limit reached* when the measure has not got better by *Least gain* for *Patience* rounds in a row (the measure after round 1 is only the baseline). Without a connection at *Limit reached* the node fails with a clear message instead of ending in a dead end. Every step of the branch carries its round; the card says *Round 3 of 5* on the flow page and the history groups the steps by round. See [execution nodes](execution-nodes.md#repeat).

**Workbench.** The text files a user chose to keep with a card. Nothing is kept by itself: a **Workbench** node adds, removes, lists or reads files, and the files belong to the card and to the execution that wrote them (they are gone when that execution or the card is deleted, or some days after the card was archived, a setting). A taken name becomes `name-1.ext` unless *Overwrite* is on. You can also upload a text file in the browser: it belongs to the card only (the group *Manual upload*) and stays when executions are deleted. A file a run wrote can be **persisted** (*Persist*): it leaves its execution for the group *Persisted*, stays when the execution is deleted and is yours like an upload ([ADR-179](../architecture/adr/179-a-file-of-a-run-the-user-persists-in-the-workbench.md)). The storage entry of the card's window opens the explorer: the files by execution, the uploads, the persisted files, the text of a file; only a file you uploaded or persisted can be removed there. See [execution nodes](execution-nodes.md#workbench-node) ([ADR-123](../architecture/adr/123-the-workbench-of-a-card.md)).

**Mock data.** The result a node of the draft hands over in a dry run instead of running (outcome, output, data, reason). A real run and a published version never hold or use it (ADR-087). See [execution nodes](execution-nodes.md#mock-data).

**Hidden card.** A dry run started without a card belongs to a technical card of its graph that is in no list, count or rule of the board; an action's dry run runs the action by itself, from its Trigger to its Output (ADR-089). See [execution nodes](execution-nodes.md#dry-run-testlauf).

**Observe mode.** A pipeline whose published version says so runs every start as a dry run that nobody asked for by hand (flag `observed`); it is set with a publication, ends after its days or runs by refusing starts until the owner releases it or observes again (ADR-088). See [execution nodes](execution-nodes.md#observe-mode).

**Artifact.** The unit of work: a card on the board with a title, a body, a lane (the board starts with Backlog, In Progress and Done; lanes can be added, renamed by clicking the name or through the lane's menu, deleted when they are empty, and given a look in their Settings: a *finished* lane shows its cards' titles struck through; a lane has an unchanging id (a uuid) and a name (its title): agents and the tools name a lane by its name or its id, and an unknown name is an error that lists the lanes; the key a lane was made from, e.g. `in_progress`, stays the storage value, is no input of any interface and says nothing after a rename, [ADR-090](../architecture/adr/090-lane-ids-and-names.md)), an optional parent and a
permanent number (`#12`, never reused; `#12` in another artifact's body is a link). An artifact is processed by
at most one run at a time. While that run is running the artifact is locked: its lane, parent, target, type and parameters cannot be
changed and it cannot be deleted (title and body stay editable); stopping the run releases it. In the
code and the API an artifact is a `task`.

**Text fields are Markdown.** The long texts (the text of an artifact, a comment, the user and the system prompt of an agent) are stored as written and are Markdown by convention; the API, the MCP server and the model get the text unchanged. A bar under the field writes the marks for you (heading, bold, italic, strikethrough, lists, quote, code, code block, link; Ctrl+B, Ctrl+I, Ctrl+K; *Preview* shows the result; the link button asks for the text and the address). Where a text is read (the artifact dialog, a comment, the archive) it is drawn; the first words of a card on the board are plain lines (no blocks, no links). The prompts are shown as written, the way the model gets them. What is drawn:

- `# Title`, `## Title` … `###### Title` (a blank after the hashes: `##Title` stays text), `**bold**` or `__bold__`, `*italic*` or `_italic_`, `~~gone~~`, `` `code` ``;
- a fence of three backticks (and a language name) above and below lines for a code block; `> quoted` for a quote; `---` for a rule;
- `- item`, `* item` or `1. item` for lists (indent a sub item by two or more spaces, three levels below the first);
- `[words](https://example.org)` or a bare `https://` address for a link (http, https and mailto only; it opens in a new tab); a link to a file of a card's Workbench (what *Copy link* in the Workbench copies, or a download address of a file) stays in the application and opens the Workbench on that file ([ADR-123](../architecture/adr/123-the-workbench-of-a-card.md), addendum of card #578);
- a table: a header row, a row of dashes (`:--`, `:-:`, `--:` set the alignment) and the rows, with pipes between the cells.

Not drawn, shown as typed: images, HTML, footnotes, task lists. A text that has none of these marks reads as it always did; `#12` is still a link to a card, `${card.x}` is a placeholder, and a mark never starts inside a word (`2*3*4`, `snake_case`) or beside a blank (`2 * 3 * 4`). Links, code and tables are safe: nothing in a text is ever markup ([ADR-077](../architecture/adr/077-markdown-in-long-texts.md)).

**Comments.** Every artifact has comments (the *Comments* tab of its dialog, with a count): Markdown text (see *Text fields are Markdown* above), oldest first, newest last,
with a box at the bottom (its label left and the hint right on one line; Ctrl+Enter or the *Comment* button in the footer next to *Close* sends). A comment shows who wrote it: a round, shaded avatar whose icon tells the way (the browser, API, MCP, a run, the system; its tooltip and accessible name say which) and the name beside it, *You* for the browser, the name of the token for *API* or *MCP*, the node's name for a *Run* (an Artifact node of a pipeline, linked to its execution). The dialog's tabs are Details, Comments, History. Any comment can be edited (it
then says "edited") or deleted; deleting the artifact deletes them. Pipelines read and write them with the
[Artifact node](execution-nodes.md#artifact-node). There is no user management yet, so "You" is every person in the browser.

**Collapsed lanes.** A lane folded to its strip of small number icons keeps its cards in order: drag an icon to move the card in the lane, with the same rules as in the open lane (a lane with a sort rule refuses it, pinned cards stay on top, a failed save puts the icon back). A click on an icon opens the card; Alt+Up and Alt+Down on a focused icon move it. What hangs at the pointer while a card or an icon is dragged takes the shape of the lane under it: a full card over an open lane, the small number icon over a collapsed one (a short cross-fade at the lane's border, none with reduced motion), and the gap in the lane has that shape; every move between open and collapsed lanes follows the same rules and is stored the same way. Not covered: touch operation is untested, and the shape follows the pointer only (a keyboard move has no ghost). ([ADR-115](../architecture/adr/115-flexible-lane-header-and-collapsible-lanes.md))

**Reorder the lanes.** The board's menu has *Reorganize lanes*: the lanes slide down a little, every lane shows a handle above it, and a lane is dragged by its handle (or moved with the arrow keys on the focused handle). Cards cannot be moved while the mode is on; *Stop reorganizing lanes* or Escape ends it and the room goes. The order is saved at once and other open pages follow. The first lane is where a new card goes when no lane is named. ([ADR-092](../architecture/adr/092-reorder-the-lanes.md))

**Search the board.** The field above the lanes finds cards by their **title and number**, never by their text: `zusammen` keeps the cards with that word in the title, `#154` the card with the number 154, `154` that card and titles that contain 154. Case and accents are ignored (`ueber` finds *Überblick*). Cards that do not match are hidden, a lane's count reads `3/16` while a search is on, Escape or the cross clears it, `/` jumps into the field, and the query is kept in the address (`?q=`). A card you make while a search is on stays shown until you change the search. ([ADR-091](../architecture/adr/091-board-search.md))

**Card rules.** A lane and the board can have rules like the retention rules: *when* a condition holds for a card (time in the lane, time since the last activity, age, time since archived, title, text, parent, artifact fields), *then* the card is set as done (lane only), hidden (archived: `archived_at` and the lane it came from are set, the card is read-only until it is taken out of the archive, which puts it back at the top of that lane), deleted (board only, only if already archived, never with children or a running run, off until switched on, every deletion logged), given a label (text and tone) or a colour (tone, fill or border). Labels add up, the first matching colour wins (lane before board). A rule *without* a condition holds for every card (unlike the retention rules, where it does nothing): the lane style *finished* is such a rule. The marks are worked out whenever a card is read; archive and delete are done by a sweeper every 15 minutes and when rules are saved ([ADR-071](../architecture/adr/071-card-rules.md)).

**History.** The *History* tab of an artifact's dialog is one timeline, newest first: what was *done to* the artifact (created, moved to another lane, renamed, description changed, parent set, a field changed, a pipeline, stage or action assigned) with who did it (the name in bold) and the artifact's *executions*. Each entry has a round marker whose icon says what kind of event it is, and the actor in bold in the sentence. Executions that still exist are rows you can open and delete; a delete action (by hand, *Clear finished*, retention or the operator's guard) leaves one slim line at the time it happened ("You deleted execution #3", ran at …; several at once are one line), nothing more. A comment is an entry too ("You commented: ‘first words’"): click it and the Comments tab opens on that comment, expands the older comments if it is under the fold, and pulses its border three times; a deleted comment becomes "You deleted a comment". The newest ten entries are shown, then "Show N older entries" (the creation always stays visible at the bottom); the Comments tab folds the same way. The filter shows all, only executions, changes or comments; the tab shows the number of entries. At most 500 entries are kept per artifact, and nothing from before this feature was recorded is known ([ADR-058](../architecture/adr/058-activity-log-of-artifacts.md)).

**Artifact fields.** Custom fields every artifact has (ADR-044), defined once in *Artifact fields* (the menu next to
*Add lane* on the board): label, name, kind (text, number, yes/no, choice) with its limits and a default that pre-fills new
artifacts (a choice is a single or a multi select; the editor lists the fields on the left, reordered by their grip,
and shows the chosen one's settings on the right). In the artifact dialog the rail entry *Fields* opens them below it; a change is saved at once and a wrong value
(a typo in a choice, a number out of range) is refused right there, not when a run fails. The fields are locked while the
artifact is processed. Removing a field removes its values; a change that stored values no longer fit is refused
([details](execution-nodes.md#card-parameters-card-the-artifact-fields)). Title, body, number and id are there too (`${card.title}`, ...), and `${card.text}` is all of it as one text (ADR-064). A body may use them too (`${card.test}`, `${card.title}`): only the original is stored, the artifact dialog and the board show the finished text Edit shows the original, and a run reads the finished text.

**Run context.** The values an execution keeps while it runs: the artifact's parameters as they were when the last node started
(`card`, read again before each node), variables an Execute Command node sets and the latest result of
every node that ran. Later nodes use them through references such as `${node.Fetch_user.output}`, `${var.user}` and
`${card.urgency}` (HTTP nodes) or the file `context.json` (Execute Command nodes). It is stored with the execution and shown in its history
([execution nodes](execution-nodes.md#the-run-context-and-references)).

**Files of an execution.** The text files a Code node returns in `result["files"]` are kept in the database while the execution runs, so that a later node can read one as `${node:Name.file:PATH}` and a second Code node can open it under `in/` (its setting *Input files*).
They are removed when the execution ends, however it ends, and they are not the permanent work folder of card #232 ([ADR-119](../architecture/adr/119-files-of-an-execution-and-input-files-for-the-code-node.md), [Code node](execution-nodes.md#code-node)).

**Pipeline.** What an artifact runs through: a trigger, a main line of stages (and pipeline nodes) and a
complete node, joined by connections you draw in the editor (point at a connection to get a bin to delete it and a pencil to choose its line style: curved, straight or elbow; a double click on a node opens its settings in an overlay, where an action offers Edit to open its definition). A pipeline can be started at any stage, and
at any action inside it; the stages before the starting point count as done (or skipped, if the artifact
never passed them).

In the editors the **right mouse button** drags the view and the wheel zooms. The **left** button selects: a click picks one node,
a frame drawn on the background picks every node it touches (Shift adds), and dragging one of several selected nodes moves them
all together. A **double click** (or Enter on a focused node) opens the node: an action or a pipeline node opens what it links to in its own
editor (when it links to nothing yet, its settings open so you can choose or create one), every other node opens its settings
in an overlay; there is no panel beside the canvas. While an execution is shown (read-only), the left button still drags the view.

Under a node a small bar appears on hover and while it is selected: a bin
(**Delete**, after asking) and a menu (**⋯**, also opened by a right click on the node): Edit (the same as a double click), Settings (for an action or pipeline node: which definition, New, Edit, Delete), Rename (F2, a small dialog for the name; in the settings the title can also be clicked to rename it), Copy (Ctrl+C), Cut
(Ctrl+X), Duplicate (Ctrl+D) and Delete (Del). Ctrl+V pastes what was copied, also into another action or pipeline editor
(pasted nodes keep their settings and the connections between them, get names like "Fetch copy", and a stage takes its
actions along). The trigger, the output and the end are part of a graph: they are not copied and not deleted. There is no
undo for the graph; only the changes made in the Mapping tab (a reference removed from a line, put in with the picker, or changed or moved with the Edit button of a line) can be undone and done again there, with Ctrl+Z and Ctrl+Shift+Z or the two buttons beside the tabs ([ADR-159](../architecture/adr/159-a-mapping-is-removed-in-the-mapping-tab-and-the-change-can-be-undone.md)).

**Straight lines.** The attachment points of a stage (three on each side) follow the stage's height, not its actions:
the top one is level with an action at the very top of the stage's inner border (the highest an action can sit, where a new one also goes), the
bottom one with an action dragged to the inner border at the bottom, the middle one is halfway; on the left they face the actions' input, on the right their On Pass.
So a line from the top or the bottom point to an action there runs horizontally, whatever the other actions do, and
the lower points move with the bottom edge when you resize the stage. A node you drag settles level with a port it is
connected to or with a point of its stage, and on the left, centre or right edge and the top, middle or bottom edge of another node
of the same stage (of the free nodes, for one that is not in a stage), as soon as it comes within 8 pixels (a thin dashed line shows it;
with a connected port as near as an edge, the port wins). It also settles so that **gaps are equal**: between two nodes of a row
(or a column) so that both gaps match, or at the same distance from a neighbour as two other neighbours have from each other; short
markers with a tick at each end show the equal gaps (only when that is strictly nearer than an edge or a port). Tools that hang below an agent settle the same way, with each other and with the other nodes. Hold **Alt** to move it freely. A
stage has grips on its right edge, its bottom edge and its bottom-right corner (shown when it is hovered or selected,
also reachable with Tab): drag one to make the stage larger or smaller, never smaller than its actions plus the band (below); arrow keys
on a grip change the size by 10 (Shift: 40), a double click or Enter fits the stage to its actions. There are no grips
on the left and top, because the actions' positions are relative to the stage. The corner grip shows the usual
glyph of diagonal strokes. Execution flows (read-only) have none.

**Borders of a stage.** A stage has an **outer border** (its edge) and an **inner border**: the limit of its actions. The
distance between them is the same on all four sides, and it is the one that has always been between the stage's top edge
and the first action (56 px: the header and the first row). An action can be dragged and put anywhere inside the inner
border; dragged towards the right or the bottom edge it pushes the stage's edge out, so the band stays. The grips stop at the
actions plus the band, the same on the right and below; a double click fits the stage exactly to that. The inner border is
a limit and is not drawn. Connections that loop back inside a stage (for example an On Error that returns to the first
action) are routed as they always were: they leave to the right and run 28 px below the lowest of the two actions,
wherever the stage's bottom edge is. A line that gets close to the inner border may cross it and run in the band; at the
least size of a stage the loop (and its corner) still lies inside the outer border. A stage saved before this may have an action closer to the left or bottom edge: nothing is moved, the
limit applies when you drag, place or resize.

**Connecting.** Press on any port and drag: from an output to an input that fits, or the other way round, from an
input to an output that can feed it (the ports that fit light up). The connection is stored the same way whichever end
you pressed (source = the output, target = the input). A press on a port never moves its node; press the node's body to
move it. While the pointer is on a port the bar under the node steps aside, so the Agent's *Tools* port at the lower
edge can be pressed too.

**Connecting to a new node.** Release the line on the empty canvas (or an empty stretch of a stage) instead of on a port and
the same menu as the "+" opens at the pointer, headed "Connects from: node · port" and listing only the kinds that can
connect there (from an Agent's *Tools* port only tools; inside a stage in a pipeline only an action). The one you choose is
made where the line ended, with the port that fits connected at once (a line close to the level of the dragged port is made
straight; a tool hangs below its agent). The connection that already left the dragged output is replaced and the notice names
the node it let go; an input may be fed by several nodes, so those stay. The new node is only selected, its settings stay
closed. Escape or a click elsewhere cancels without changing anything; if the server refuses the connection its message is
shown and the new node is taken back. A read-only flow does none of this.

**Adding to a pipeline.** The "+" at the lower left of the canvas lists what can be added, in clusters; *Guard* sits in *Structure*
after *Pipeline*. The "+" in the header of a stage opens a small menu: **Action** adds an action to that stage, **Guard** is next
to it. The menu of an action node (right click, or the "…" under it) has a **Guard** entry as well, and so does the "+" inside an
action definition (the whole action) and the menu of its nodes (that node; not the trigger and the output). Each **Guard**
entry opens the popup *Add a guard*: attach a guard of the library to that scope, or make a new one ([Guards](guards.md)).

**Guard.** A specialised action that watches a pipeline, a stage, an action (or a whole action definition, or one node of it) while it runs and is triggered by an event of
it (entered, an action passed or erred, left, the run fails; the flow waits for the guard) or by an interval. It tests a
condition over the scope's facts (rounds, time in it, time without progress, errors, …) and then pauses, aborts, continues
or runs its own action (an ordinary action definition). Guards are a **library** like actions: a guard is defined once
(*Pipeline* → **Guards**, next to **Actions**) and **attached** to a pipeline, a stage, an action, an action definition or a node of it; an attachment is
switched on or off on its own, a change to the definition acts on every place it is attached to. A scope with guards shows
one shield (next to the canvas "+", in a stage's header, on an action's card) whose popup lists them; guards are never
nodes of the canvas; every firing is an entry of the artifact's History with the facts it fired on
([Guards](guards.md), [ADR-060](../architecture/adr/060-guards.md)).

**Stage.** A container in a pipeline. It holds actions and connects to the next stage. Its start feeds
the first action; its end is fed by the last actions and leads on.

**Action.** One step inside a stage. It has an input and two outcomes, **On Pass** and **On Error**, which you
connect to the next action or to the end of the stage. An action does nothing by itself: it runs the action
definition it is linked to. An action without a definition is an empty shell: it passes at once and leaves no
step in the history. What a failure does is the setting **If the action fails** in the action's settings: *Stop the run* (the default: the run fails there), *Continue* (goes on through On Pass) or *Error output* (the **On Error** connector, which is shown only with this value). Nodes inside an action have the same three values ([ADR-061](../architecture/adr/061-what-a-failure-does.md)). The action's error output and the *On Fail* of its definition's Output are one state: switching one on switches the other on, switching it off disconnects what was connected (the editor says how many), and all uses of the definition follow.

**Placement and its number.** An action in a stage is a *placement* of an action definition. The same definition can be placed more than once: each placement has an id of
its own (what a reference names, `${node:<id>…}`) and, while it is placed more than once in that pipeline, a number in its label, `Check #1`, `Check #2`: a new one takes the
lowest free number, the others keep theirs. A definition can declare inputs (on its Trigger) and outputs (on its Output); the placement maps the inputs and its outputs are its
result ([inputs and outputs](execution-nodes.md#inputs-and-outputs-of-an-action)).

**Mapping tab.** The second view of the editor of an action and of a pipeline, beside *Definition*; the choice is not stored. The references between the nodes are lines, and a mapping is made, edited, moved, removed and undone there with an anchor, a drag and a picker ([ADR-152](../architecture/adr/152-the-mapping-tab-shows-the-references-as-lines.md), [ADR-169](../architecture/adr/169-the-mapping-tab-in-the-pipeline-editor.md)). In a pipeline the places are the inputs of a placement (one for each input its definition declares, in the version that runs), the values of the Complete, the conditions of an If and the rules of a Switch; a placement that declares no outputs has no value to take, and the tab says where to declare them. The tab judges data only ([ADR-164](../architecture/adr/164-the-server-judges-each-reference-for-the-mapping-tab.md)): an output that is not declared, or a definition with no contract, is marked; the order of the nodes is not, because that is the check before publishing's business (which does not report a later node of the same stage), and neither is a start at a later stage, which leaves every earlier result absent.

**Action definition.** What an action does, as a graph of its own: a trigger, then **execution nodes**, then an
**Output**. The Output has an **On Pass** connector and, if switched on, an **On Fail** connector; the node
that reaches On Pass makes the action pass, the one that reaches On Fail makes it leave through On Error. A
path that ends nowhere (a node with an unconnected outcome) fails the action. One definition can be used by
many actions.

**Versions of pipelines and actions.** What you edit in the editor is the **draft**. *Publish* (in the **Versions** tab of the panel on
*Pipelines* and *Actions*, not in the editor) makes the draft a numbered **version**; from then on an execution uses the **published
version** and an edit of the draft reaches no run before it is published. Until something is published the draft runs, as it always did.
The card and the panel say where it stands: *Draft* (nothing published), *v3 published* (the draft equals it) or *Draft has changes*. Each
version can be shown read-only (the *Graph* tab draws it) and published again (a rollback: a new version with that content, the history
stays, the draft is not touched). A pipeline follows the published versions of its actions. See
[ADR-070](../architecture/adr/070-versions-of-actions-and-pipelines.md).

The **Changes** tab next to *Versions* (on *Pipelines*, *Actions*, *Guards* and *Agents*) lists the change log of the object, newest first: who changed what and when, with the assistant marked by its own icon and name, and "Load older" for more; a new entry appears without reloading. When someone else (another client or the assistant) changes the draft you have open in the editor, the editor loads the change and says who made it; while a window is open it shows a bar with **Refresh** instead, and your own changes say nothing. See [ADR-126](../architecture/adr/126-change-log-of-definitions.md)).

**Execution nodes.** The nodes of an action definition that do work:

| Node | What it does | Leaves by |
|------|--------------|-----------|
| Timer | Waits 1 second to 1 day | Next |
| Code | Runs shell or Python text | On Pass or On Fail |
| HTTP request | Calls an HTTP address | On Pass or On Fail |
| If | Compares values of the run context in a tree of typed conditions | Pass or Not pass (On Fail when it cannot decide and the error output is on) |
| Switch | Tries up to 20 rules, each a group of conditions with an output you may name, and a fallback | One output per rule, Else, On Fail |
| Edit Fields | Sets variables of the run from text and references, without code | On Pass or On Fail |
| Split List | Turns a text into a list (one item per line, or a JSON array) | On Pass or On Fail |
| Join List | Joins a list to one text, every item marked as data | On Pass or On Fail |
| For Each | Runs a branch once for every item of a list, one after the other, and collects a text from every round | Each item, then Done (and On Fail) |
| Repeat | Runs a branch round after round until an If in the branch leaves it or a limit (rounds, time, marginal gain) is reached | Run round, then Limit reached (and On Fail) |
| Agent | Asks a language model for an [agent](agents.md); the tools attached below it can be called by the model | On Pass or On Fail |
| GitHub | Reads GitHub (repository, issues, pull requests, files, comments) and, if allowed, comments, without a model | On Pass or On Fail |
| Postgres | Runs one SQL statement on a Postgres database, read-only unless changes are allowed; returns the rows as a list | On Pass or On Fail |
| Agent tools (HTTP Request, which only reads pages the agent names; Execute Command Tool; Postgres Tool; SQLite Tool; Keenable Search; Hand Over Tool) and Agent MCP (MCP Client, GitHub MCP, OpenArtifact MCP, Tavily Search) | A tool of an Agent node, attached to its *Tools* port; runs only when the model calls it | none (attached, not part of the flow) |

Details in the [execution nodes guide](execution-nodes.md). Further kinds are added through a registry
([Extending](extending.md)).

**Pipeline node.** A step of the main line that runs another pipeline and, when that is complete, goes on.
Pipelines may nest five levels deep; a pipeline that calls itself (directly or through others) is refused at
the start.

**Run.** The *current state* of an artifact in its pipeline: which stage and action it is at, the status
(`running`, `done`, `failed`, `stopped`) and a note. There is one run per artifact and every start reuses it.
It is what the board shows live.

**Execution.** One start of an artifact, kept for good: its number (`#1`, `#2` ... per artifact), the pipeline
it ran in, who started it (`user`, `api`, `mcp`, `system`), its status, where it started and where it ended,
its steps and a frozen copy of the pipeline. A restart makes a new execution. The history is made of
executions; see the [execution history guide](execution-history.md).

> Run versus execution: the run is *where the artifact is now* and is overwritten by the next start; an
> execution is *what happened in one start* and stays until retention removes it.

**Step.** The record of one node being executed inside an action definition, in order: the trigger, each
timer, Code and HTTP node, and the output. It has the outcome (`pass` / `fail`), the port it left by, the
exit code for code, the output text (up to 256 KiB), a reason, a small data object (for HTTP: the status
code) and the times. Stages, actions without a definition and pipeline nodes are not steps; they are
reconstructed for the flow view.

**Snapshot.** The frozen copy of the pipeline and of every action definition and pipeline it uses, taken when
the execution starts. Editing a pipeline later never changes how an older execution is shown or how a
running one continues.

**Visit.** One pass of an execution through one graph: the root pipeline, an action's definition, a called
pipeline. An action that runs twice (a loop through On Error) has two visits. Visits nest: the root pipeline
visit contains the visits of its actions' definitions.

**Flow.** An execution drawn as a graph: the frozen pipeline and definitions on the editor's canvas with the
path that was walked highlighted, the visits you can drill into and the steps with their output. The path is
replayed from the snapshot and the steps; it is not stored separately.

**Retention.** The rule that removes old executions: per artifact by count (keep the last N) and/or age (keep
the last H hours), with an application default of 50 executions. The newest execution and a running one are
never removed by it.

**STOP.** The global switch (ADR-076) that blocks execution as a whole: while it is on, every running execution is aborted and no
execution starts from any source (browser, API, MCP); everything else, cards, pipelines, actions and guards, keeps working. It is
offered by the personal setting *Show the emergency stop*, kept across restarts and shown by a banner on every page. A guard or the stop
button ends one run; STOP ends all of them and keeps any from starting.

## UI conventions

Every control has one of three roles, so a new page looks like the others. **Primary** (purple, `button--primary`): what creates
something (New action, Add lane) or confirms a form; creating buttons sit in a row at the top right of the page content, and the page
header holds only the title, the theme toggle and sign out. **Destructive** (red, the modifier `is-danger`): what deletes or discards;
text buttons and menu items are red, icon buttons turn red when hovered or focused, a disabled one stays dimmed. **Neutral**
(`button--ghost`, `icon-button`): everything else, such as the selector of pipelines or the zoom controls. Scroll areas share one
scrollbar with a transparent track. The reasons are in [ADR-036](../architecture/adr/036-ui-conventions-and-lane-settings.md).

## Names in code and API

| In the UI | In code, API and database |
|-----------|---------------------------|
| artifact | `task` (`/api/tasks`, table `tasks`) |
| pipeline, action definition | `graph` of kind `pipeline` / `action` (`/api/pipelines`, `/api/actions`, tables `graphs`, `graph_nodes`, `graph_edges`) |
| run | `pipeline_runs` (one row per artifact) |
| execution | `executions` |
| step | `run_node_results` |

Never "workflow": that was the earlier name of pipeline and is gone from the UI and the API.
