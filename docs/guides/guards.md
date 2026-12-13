# Guards

A **guard** watches a part of a pipeline while it runs and steps in: it pauses a run that makes no progress, aborts one
that runs too long, or every few rounds of a loop runs its own action (an agent that judges whether more rounds are
still worth it). A guard is a specialised action: its logic is an ordinary action definition, but it is not part of
the flow. It is triggered by an **event** of what it watches or by an **interval**. The decision record is
[ADR-060](../architecture/adr/060-guards.md); the terms are in [Concepts](concepts.md).

Guards live in a **library**, like actions: a guard is *defined* once (the **Guards** page, under *Pipeline* next to
*Actions*) and *attached* wherever it should watch (a pipeline, a stage, an action). A definition changes for all the
places it is attached to; an attachment can be switched on or off on its own.

## What a guard watches

| Scope | Entered | Left |
|-------|---------|------|
| Pipeline | after its trigger | when the run is done (a called pipeline: when it returns) |
| Stage | before its entry action starts, **and again** every time a loop brings the flow back to that action | when the flow leaves the stage |
| Action | before it runs | after it ended (On Pass or On Error) |

A guard watches only while its scope is active. There are no guards on guards.

An **action definition** can hold guards too. They are scopes of the *action editor*:

| Scope | Entered | Left |
|-------|---------|------|
| Definition (the whole action) | before the action runs, wherever it is used | after it ended |
| Node (one execution node of it) | before the node runs, every time a loop brings the flow back to it | after it ended |

A guard on a definition watches that action in **every stage of every pipeline** that uses it, with a counter of its own
for each use; a guard on a node watches that node only. A node can be watched when its kind is *guardable*: Code, HTTP,
Timer, If, Switch, Agent, Edit Fields, Postgres, GitHub and Artifact (not the trigger, the output or a tool node). A
*stall* guard on an Agent node therefore stops that node while the rest of the action waits.

**Counters.** Per scope and run the engine counts `runs` (entries: the rounds of a looping stage), `passes` and `errors`
(actions in it left by On Pass / On Error), the last action's status and the time since the entry; per guard,
`guard.runs` (times it fired). They are never reset within a run; a new start is a new run. A node in the branch of a [For Each](execution-nodes.md#for-each) is entered once for every item, and `runs` counts every entry (the loop node itself: one for the start and one for every finished item), so a guard on the node can step in after n items (not covered by a test of its own). A [Repeat](execution-nodes.md#repeat) ([ADR-122](../architecture/adr/122-repeat-rounds-the-progress-rule-and-the-limit.md)) is the same: a guard on the Repeat node sees one entry for the start and one for every finished round, so `runs` at least *n* steps in during round *n* (tested: a guard with `runs` at least 3 and the consequence *Abort* ends a Repeat at the third entry); the rule for the marginal gain is in the node and deterministic, and the judgement of an agent whether more rounds are worth it is a guard with *Run an action*. A guard that fires in the middle of a loop and hands the run over ([ADR-110](../architecture/adr/110-guard-handover-and-questions-are-not-answered-by-tools.md)) cannot go on in the loop: the state of a loop is not kept. A called pipeline counts per
call. The counters are kept with the execution (`guard_state`) and shown in its flow.

## The Guards page (the library)

*Pipeline* → **Guards** lists every guard of the library as cards or as rows (a switch remembers the choice), like the pages of
actions and pipelines ([ADR-069](../architecture/adr/069-management-pages.md)). A card shows the name, two chips (what fires it:
"Every 1 minute", "On entered"; the consequence: "Pause the run") and a third chip that says where the guard stands between draft and
published (*Draft*, *v3 published*, *Draft has changes*), the condition in words ("Time without progress is at least
15 minutes") and **Used in N places**. The search finds a guard by its name, its description or its trigger and condition; the
order is by name or by how often it is used.

- **New guard** opens an empty definition in the guard editor (its name is typed first; nothing is stored until you save). There are no
  shipped templates.
- A **click** selects a guard and shows its details on the right; a **double click**, the **pencil** and **Enter** open it in the
  **guard editor**. The arrow keys move through the list. On a narrow screen the details rise from the bottom.
- The **detail panel** has four tabs: **Overview** (what fires it, the condition as a sentence, the consequence, the guard's own
  action with a link to it, what happens if that action fails, the escalation steps, the description), **Usage** (where it is
  attached: the pipeline or the action definition as a link, and what it watches there; a switched-off attachment says *Off*, one
  whose guard nobody published says *Not published*), **Versions** (see below) and
  **Preview** (for how many running scopes the condition holds right now, the same sentence as under the editor's condition).
- **Delete** (the bin) is refused while the guard is attached anywhere: the bin says why ("Detach it first: it is used
  in 2 places"). Detach it in the pipelines first. Its own action stays (an action definition like any other).
- A definition has no on/off of its own: only where it is attached it is switched on or off.

### Draft and published versions ([ADR-081](../architecture/adr/081-guard-versions.md))

A guard has a **draft** and numbered **published versions**, like a pipeline, an action or an agent. Only the **published version** applies where
the guard is attached.

- A **new guard is a draft and watches nothing** until you publish it. You can attach it before; the attachment is inactive (the window says
  *Not published yet*, the Usage tab *Not published*).
- **Save** in the guard window (*Save draft*) saves the **draft**. It changes nothing for executions.
- **Publish** makes the draft a new version; executions that **start from then on** use it. An execution that is already running **keeps the
  version it started with**: a save, a publication or a rollback does not reach it.
- **Discard draft** throws the changes away: the draft is the published version again. **Publish again** (Versions tab) makes a new version with the
  content of an earlier one; the history stays and the draft is not touched.
- **Switching a guard on or off where it is attached is not part of a version.** It acts **at once**, also on running executions, and needs no
  publication, so a guard can be switched off in an emergency. Attaching and detaching are not versions either.
- The **Versions** tab of the panel has *Publish* on top (with a note where the draft stands), the versions newest first (*In use* marks the
  published one), *Show* (the Overview draws that version read-only, with a way back to the draft) and *Publish again*. The chip in the guard window
  opens a small popup with *Publish* and *Discard draft* when there is something to do; a changed form is saved as the draft first.
- An execution names the version in its history: "Health guard v3" fired at ... An execution that started before versions existed shows no
  version.

## Attaching a guard

In the pipeline editor every **Guard** entry opens the small popup **Add a guard** for that scope:

- the **+** menu of the canvas → *Guard*: the pipeline;
- the **+** of a stage → *Guard*: that stage;
- the menu of an action node (right click or **…**) → *Guard*, or **Add guard** in the *Guards* section of the action's
  settings: that action.

In the **action editor** (an action definition) the same entries exist: the **+** menu of the canvas → *Guard*: the whole
action; the menu of a node (Code, HTTP, Agent, …) → *Guard*, or **Add guard** in its settings: that node. The trigger and
the output have no such entry.

The popup has two buttons, **Attach guard** on the left and **New guard** (the primary one) on the right; they wrap under
each other when the popup is too narrow. Opened from a **stage header or a card** (which the popup would cover next to each
other) the two buttons are **stacked**, one above the other; from the canvas "+", the shield or the settings they sit side by side. **New guard** opens the guard editor for a new definition that is attached
there when you save it, and **Attach guard** opens the **attach dialog**. **Attach guard** is disabled with the note
*No other guard to attach.* when every guard of the library is attached there already. Below, *Attached here* lists the
guards of that scope, with their switch and Detach.

The attach dialog has one field, a **combobox**: it lists the guards that are not attached to that scope yet; typing
narrows the list by name first, then by description and what the guard does ("hea" finds *Health guard* and
*Health agent*); arrow keys move through it, Enter takes the highlighted one (and does not submit), Escape closes the list
and only then the dialog. **Attach** is there once one is chosen; the popup comes back with the guard under *Attached here*.

## The shield

A scope with at least one guard attached shows **one shield**: the pipeline's (in an action editor: the action's) next to
the **+** at the top right of the canvas, a stage's in its header next to its **+**, an action's or a node's as a bare icon
in the top right corner of its card. The shield is the quiet icon button of the catalog: no frame, a 24 px hit area. Its
tooltip says how many guards are configured there ("2 guards configured"; it never says *active*: guards act only
while a run goes). A click opens the popup of that scope's guards:

| In the popup | What it does |
|--------------|--------------|
| The switch | Switches the guard on or off **there** (off acts at once on running executions; on at the next start) |
| The name | Opens the definition in the guard editor; a guard that is off is muted and struck through |
| × (Detach) | Takes the guard off that scope; the definition stays in the library |
| *In the action* (an action's card in a pipeline) | The guards that sit **inside** the action's definition, on the whole action or on one of its nodes, by name with what they watch; no switch and no Detach (they belong to the action); a name opens the guard; **Open the action** opens the action editor |

The card of an action in a pipeline counts the guards inside its definition as well ("3 guards configured": its own and
the ones in the action), so a stall guard on an Agent node shows up in the pipeline too.

**Guards inside an action are shown in the pipeline but detached in the action.** A guard that sits inside an action belongs to that
action and watches it in every pipeline that uses it, so a pipeline cannot switch or detach it. The popup of the card and the *Guards*
section of its window (under "In the action "<name>"") list it, say so in one line and link to the action ("Open the action"); there the
shield of the action editor detaches it. *Add guard* on the card still attaches a guard to this placement only.

Arrow keys move between the controls of the popup, Escape closes it and returns to the shield. A guard is never a node
of the canvas; deleting a stage or an action detaches the guards attached to it (their definitions stay).

## Guard actions

A guard that *runs its action* (consequence *Run the guard's action*) runs a **guard action**. An action is made for pipelines or for
guards when it is created (the window of the Actions page asks for the type; ADR-067), and the two never mix:

- the **Actions** page has two tabs, *Pipeline actions* and *Guard actions*; a guard action shows a **Guard** chip next to *Draft*;
- a stage offers only pipeline actions, the guard editor only guard actions (*New* there makes a guard action);
- the type changes in the same window as the name (the pencil), unless the action is used on the other side: a pipeline action that a
  stage uses cannot become a guard action and the other way round, and neither can one that holds a node of a kind the other type may
  not use. The window says where it is used;
- a node kind can be for guards only (the SQLite node, card #102): it appears only in the "+" menu of a guard action and the server
  refuses it in a pipeline action.

Everything else is the same: a guard action is edited in the action editor like any action.

### The inputs of a guard action ([ADR-177](../architecture/adr/177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md))

A guard action declares its inputs on its Trigger like any action. The guard has no list of inputs of its own: **each place where the guard is
attached** keeps the values for them (`input_values` of the attachment, `{input name: text}`, the shape of an action node's mapping). The
inputs are those of the action the guard's **published** version runs (`runs_action_id` of the guard; for a guard never published, the
draft's), in the version of that action that runs. A value is a text of up to the content length (100,000 characters by default) and may hold references: `${card.*}`,
`${var.*}`, `${now}` and the nodes of the pipeline or action that holds the place (`${node:NAME.output}`, stored by the node's id).
`${input.*}` and `${loop.*}` are values of the action that runs: only a guard on a **node** of an action may map them. A secret is never
mapped. The mapping is set when attaching or later with `PUT /api/v1/guard-attachments/{id}/inputs`; like attaching it acts at once and is
no version, and a run keeps the mapping it started with. The change log of the guard and of the holder names the inputs that changed, never
their values. When the guard fires, the engine binds the values in the guard's copy of the run's context with the rules of a placement
(`bind_inputs`: the default for an input without a value, the type, a long value read whole from the run's files) and the action reads them
as `${input.NAME}`; an input that cannot be bound is a failure of the action, so the guard's fallback applies, and the firing names the
input. The firing keeps `inputs` (name, type, length, the first 300 characters, `cut` when longer). The pipeline and the action editor map the
values (ADR-177 §5.7): the attach dialog shows the rows once a guard that needs them is chosen, and the entry *Inputs* of the guard's row in
the shield popup opens the dialog *Guard inputs – NAME*, which saves each change with the same `PUT`. Both draw the `input_values` setting
of the action kind (`MappingControl`) with the scope of the place: a field off a node says `data-reference-scope="guard"`, so its suggestions
offer no `${input.*}` or `${loop.*}` and the explorer copies such an entry instead of inserting it. The sentence under the rows on an empty
required input names `published_fallback` of the guard: the fallback of its published version, which a run freezes (`null` for a guard
never published), not the draft's `fallback`. On the Guards page (ADR-177 §5.8) the *Logic* section of the guard window lists the inputs of
the chosen action (the version that runs, read with `GET /api/v1/actions/{id}/contract`), and the tab *Usage* says per place whether its
values give every required input one and whether it holds values the action does not take (the state, not the values: those are in the
dialog and in the Mapping tab). The Mapping tab of both editors draws a value that reads a node as a line to the watched node, stage frame
or action card and offers each input of the guard's action as a place in its picker (ADR-169, addendum of 2026-12-12); a guard on a whole
pipeline or action has no card and is mapped in the dialog only. The check of the graph that holds a place warns `guard_input_not_given`,
`guard_input_unknown` and `guard_inputs_unused` and checks the references of the values like a node setting; publishing the guard's action
with other inputs, and publishing a guard that now runs another action, name the places that no longer fit (`findings` of the publish
answer). In the editor of a guard action the values the guard gives (`${var.guard_*}`, the list of `GET /api/rules/schemas/guard`) are a
root *Guard values* of the Mapping Explorer and are not `variable_unknown`. Not built, by decision: `${input.*}` and `${loop.*}` on a graph
scope, *Ask the user* as the fallback of a guard action, a guard on an If or Switch on the line of a pipeline, sample guard values in a dry
run of the guard action by itself, and fail closed for a crash of the guard's action (it stays fail open).

## Reading data in a guard action

A guard action can read data of the application: the **SQLite** node (a plain query) and the **SQLite Tool** (an agent asks) read the
views `v_guard_runs`, `v_guard_steps`, `v_guard_tool_calls`, `v_guard_artifacts`, `v_guard_lanes`, `v_guard_agent_turns`, `v_guard_agent_calls` and
`v_guard_decisions`, read-only (ADR-068, ADR-130; the views and examples are in [execution-nodes](execution-nodes.md#sqlite-node-guard-actions-only)). Both exist only in guard actions.
A query can read only what a view gives, whatever names it uses: a `WITH` that has the name of a view is refused with a message (name your own `WITH` otherwise, for example `calls`), and a table is never
reachable through an alias, `main.`, `sqlite_master`, `json_each` or a function (card #431).

**Two kinds of view for a running agent.** The agent's rounds are written while it works (the Trace shows them too), so a guard can read them before the step ends.
- **Health** (data source *Application data*): `v_guard_agent_turns` (per round: times, duration, tries and the status of the last one, error yes or no, finish reason, calls and failed
  calls, tokens, the first 500 characters of what the model wrote) and `v_guard_agent_calls` (per call: tool, tool node, `args_key` the fingerprint of the arguments, the size of the
  result, failed, cut, duration). **No argument and no result of any tool**: a health guard does not need the content of the agent's work.
- **Content** (data source *Application data with the content of agents*, shown in the node as *Outside agent text*): `v_guard_outside_agent_content` adds the full text of the model, the arguments and results of the calls and the
  output of the agent step. This is **text from outside**: a tool result can try to steer an agent that reads it, and that cannot be ruled out. Choose this source only in an action that must
  see the content (a guard that checks whether the agent fulfilled its task needs the output), never as a habit. Secrets are masked and the entries are cut as in the step's detail.
- Neither source reaches a table: the views are the only door (the database holds credentials, sessions and settings).

**A guard's own history.** `v_guard_decisions` lists the earlier decisions of the guards in this execution (number, time, guard, scope, event, consequence, outcome, the facts as text and the
reason; the last 100). A guard that checks every five minutes can send its earlier answers with its next question. For a guard
whose own action **passed** the history also holds what the action answered (`reason`: the output of its last node that wrote anything, secrets masked, kept up to 2000 characters, the
view shows the first 500; `reason_cut` is 1 when it is longer): a guard that always judged "I need more information" can see that. A failing action keeps its reason in `detail` as before.
The entry of the guard on the card's History shows the start of that answer ("It answered: ...").

## The guard editor

The window's title is **Guard – NAME**: the name is renamed in place (click it, or Enter or Space on it; Enter keeps,
Escape leaves only the field; a guard needs a name, an empty one is refused with a hint). Under the title it says in how
many places the guard is used: **only the published version applies** there (a save is a draft; see *Draft and published versions* above), and, for
a guard nobody published, that it watches nothing yet. Beside it the **mark of the draft** (*Draft*, *v3 published*) opens the popup *Publish* /
*Discard draft*. There is no Name row: a guard is defined in this editor (*New guard* opens it blank).

The form is a manifest (`ui/forms/guard.yaml`, [ADR-062](../architecture/adr/062-configuration-windows-as-data.md)) drawn by
`form-view.js`: on a wide window **Trigger** and **Then** side by side, **Condition** across the whole width, **Escalation steps**
and **Logic** side by side; on a narrow window one column. *Held for* and *Quiet after firing* are folded behind **More
options**. A typical guard needs 850 × 746 px (it was 1024 × 1216). The help of a part is in the (i) after its name.

**Settings**

| Part | What it says |
|------|--------------|
| Can watch | **Not in the editor**: the kinds of scope a definition may be attached to (`scope_types`) stay in the data, the API and the checks, a new definition may watch all five scopes (pipeline, stage, action, definition, node; definitions made before the action scopes were widened by migration 0049) |
| Trigger | **On an event**: entered, an action passed, an action erred, left, the run fails. The flow **waits** for the guard and goes on as it decides. **Every few seconds**: check every N seconds while the scope runs (at least the minimum interval), fire once the condition has held for *held for* seconds, then stay quiet for *quiet after firing* seconds; the running action keeps running meanwhile and is stopped if the guard pauses or aborts |
| Condition | The rule builder (the same one as the retention rules) over the facts below; an empty condition never fires |
| Escalation steps | "From firing k on, every N rounds (or N seconds)": counted from the guard's last firing. Without steps it fires whenever the condition holds |
| Firing | *Every time* (the default): whenever the condition holds and the escalation steps allow it. *First time only*: once in a run (a run that goes on after an answer is a new run). In the section *Then* of the form |
| Then | The consequence. *Notify* shows a short success box on the open pages ("Rule "Stall guard" was executed") that leads to the execution; the run goes on, and the box of the guard is the only one of that run (the box of its ending is not sent too); a dry run shows none ([ADR-145](../architecture/adr/145-the-action-notify-tells-that-a-rule-was-executed.md)). *Ask the user* pauses the run and writes a yes/no question on the card (no action of its own, ADR-110): *Approve* starts a new run that goes on after the last completed node (a time-based guard that stopped a running node runs that node again), *Reject* starts nothing; the guard asks again by its own settings. For *Run the guard's action*: what follows when its action fails |
| Preview | How many running scopes the condition holds for right now, over the places it is attached to (no trigger, escalation or cap applied) |

**Logic** (a section of the form). The guard's own action, for the consequence *Run the guard's action*: choose an action definition, or
**New** (an empty action definition named after the guard), and **Edit**, which saves the guard first and opens the
action in the action editor (its *Back to …* returns to the guard). With another consequence the part says that the
guard runs no action of its own and offers **Run an action when it fires**.

### Facts a condition can test

| Field | Meaning |
|-------|---------|
| Rounds of the scope (`runs`) | Entries of the scope in this run |
| Time in the scope (`elapsed`) | Seconds since the scope was entered |
| Time without progress (`idle`) | Seconds since the last step of the run or heartbeat (or the entry, if later) |
| Errors / Passes | Actions in the scope left by On Error / On Pass |
| Times this guard fired (`guard.runs`) | Its firings on this scope in this run |
| Last action (`last_status`) | passed, erred, none yet |
| Cost (`cost`) | Only when a node reports a cost (none does yet): a condition on it never fires today |
| Result field (`var.NAME`) | A numeric run variable, e.g. one an Execute Command node declares and sets (`"vars": {"gain": 0.02}`) |
| Agent rounds / Tool calls of the agents / Failed tool calls (`agent.turns`, `agent.tool_calls`, `agent.tool_errors`) | What the agents of the execution have done so far |
| Same tool call in a row (`agent.repeat`) | How often the last tool call was made with the **same arguments** in a row (the end of the streak) |
| Same tool in a row (`agent.same_tool`) | How often the last **tool** was called in a row, whatever its arguments |
| Same call in the run (`agent.repeat_total`) | The highest number of **identical calls** (same tool, same arguments) in the whole run, with other calls in between (the same file read eight times) |
| Tokens of the agents (`agent.tokens`) | The tokens the agent step has used so far |
| Time since the last agent activity (`agent.idle`) | Seconds since an agent last started or finished a round or a tool call |
| Time since the last tool call (`agent.since_tool_call`) | Seconds since a tool call last started or finished |
| Artifacts in lane (`lane.ID`) | How many artifacts are in a lane (0 for an empty one); the editor offers the lanes **by title** and stores the lane's id, so a rename does not break the guard. Through the API `lane.<id>` or `lane.<title>` is saved as the id; an unknown lane is 422 with the lane names. Looked up only when a condition names a lane |

A fact that is missing makes every condition on it false: an execution without an agent has no `agent.*` facts (they exist once an agent has
done something), so a condition on one never fires there. The `agent.*` facts come from the **runtime telemetry** of the application, kept in
memory per execution (`engine/telemetry.py`): the agent loop tells what happens (`agent.turn`, `agent.tool_call` with a fingerprint of the
arguments, never the arguments), the application hands it to the event bus and to the telemetry. They are the numbers of a running agent. The rounds themselves are
also written to the database while the agent works (`v_guard_agent_turns`, ADR-130); the facts are still the ones from memory and are lost at a restart (they could be rebuilt from the rounds).

### Consequences

| Consequence | What happens |
|-------------|--------------|
| Pause the run | The run stops with the reason (`Paused by guard …`) and stays where it is; start it again to resume |
| Abort the run | The run fails with the reason (`Aborted by guard …`); a running action is stopped |
| Continue | Only recorded |
| Run the guard's action | Its own action runs with the facts as `${var.guard_runs}`, `guard_idle`, `guard_elapsed`, `guard_errors`, `guard_passes`, `guard_last_status`, `guard_firing`, `guard_name` (Execute Command nodes read them in `context.json`); its declared inputs as `${input.NAME}`, filled where the guard is attached (see *The inputs of a guard action*; an input that cannot be bound fails the action); ending at On Pass of its Output continues, ending at its On Fail does the fallback (*If its action fails*). It works on a copy of the run's context, its steps are not steps of the execution, and nothing watches it. Saving a guard with this consequence and no action makes an empty one; the *Logic* part chooses, makes and opens it |

## Writing a guard: three examples

*New guard* opens the editor blank; these are three definitions to write there (attach each where it should watch). There are no shipped
templates: a guard is what you define.

| Example | Can watch | Trigger | Condition | Then |
|----------|-------|---------|-----------|------|
| **Stall guard** | action, stage, pipeline | every 60 s, quiet 10 min after firing | time without progress ≥ 15 min | pause |
| **Runtime guard** | action, stage, pipeline | every 60 s | time in the scope ≥ 1 h | abort |
| **Health guard** | stage | entered | rounds ≥ 5, steps: from firing 1 every 5 rounds, from firing 2 every 3 rounds | run its action; if it fails: pause |

A guard that judges by a guard action (the Health guard) needs an action of purpose *guard*: for example an **agent** *Judge progress*
(its prompt asks for one JSON object `{"gain": 0..1, "improving": …, "reason": …}`) and a **Code** node *Marginal gain* that reads the
judgement from `context.json`, declares and sets the result field `gain`, and passes only when `gain ≥ 0.05`. Too little gain fails the action,
and the fallback pauses the run.

### Judging the health of an agent: the examples

*Healthy* is for you to define: a rule, a guard action, or both.

| Unhealthy when | As a condition |
|---|---|
| Nothing happened for **5 minutes** | `agent.idle` at least 5 minutes |
| The agent asks for the **same README 10 times** in a row | `agent.repeat` at least 10 |
| The agent reads the **same file 6 times** in a run, with other calls in between | `agent.repeat_total` at least 6 (`agent.repeat` stays 1) |
| The agent opens **ten different websites** with one tool | not unhealthy: `agent.same_tool` is 10, `agent.repeat` is 1 |
| Too many tool calls fail | `agent.tool_errors` at least 5 (and, if you like, `agent.tool_calls` at least 20) |
| The pipeline runs but the **backlog is empty** | Artifacts in lane *Backlog* equals 0 (`lane.<id of Backlog>`) |
| Any of these | a group *any* of the conditions; *all* for a combination |

A guard of rules only (pauses the run at 5 minutes of quiet or 10 identical calls) and a guard with a guard action (when quiet, a call repeated 5 times or 5 failed calls, the action judges: a **SQLite** node reads the recent tool calls
of the execution from `v_guard_tool_calls`, an agent judges them, an Execute Command node turns the verdict into pass or fail; *unhealthy* aborts the run)
are both written by hand. In the guard's action the facts are variables with the dots written as underscores (`${var.guard_agent_idle}`,
`${var.guard_agent_repeat}`, `${var.guard_agent_repeat_total}`, `${var.guard_lane_backlog}`) and `${var.guard_execution}` / `${var.guard_task}` name the execution and the artifact, so a SQLite
node can ask `WHERE execution_id = ?1` with the value `${var.guard_execution}`. A guard action that passes means *healthy*; one that fails with a
reason means *unhealthy*, and the guard's fallback (abort or pause) follows; in a pipeline the error output of the node can take the run
somewhere else.

## Heartbeat

An external agent or tool that works for a long time inside one action (and therefore records no steps) can say that it
still makes progress: `POST /api/v1/executions/{execution_id}/heartbeat` with an optional `{"note": "…"}` (200
characters), or the MCP tool `heartbeat(execution_id, note?)`. It restarts the stall clock (`idle`) of the running
execution. At most one per `OPENARTIFACT_HEARTBEAT_MIN_SPACING_SECONDS` (default 1 s; closer: 429); 404 for an unknown
execution, 409 when it is not running. The last heartbeat and a count are kept with the execution, not in the activity.

## Limits and safety

| Limit | Default | Setting |
|-------|---------|---------|
| Shortest interval | 30 s (shorter is refused with 422) | `OPENARTIFACT_GUARD_MIN_INTERVAL_SECONDS` |
| Firings per guard, scope and run | 20 (the cap is recorded once) | `OPENARTIFACT_GUARD_MAX_FIRINGS` |
| Time a guard may take (condition and its action) | 600 s; then the flow goes on | `OPENARTIFACT_GUARD_TIMEOUT_SECONDS` |
| Guards attached per pipeline | 100 | — |
| Guards in the library | 1000 | — |
| Escalation steps | 10 | — |

- **Fail open:** a guard that raises or times out is recorded as failed and the flow goes on.
- No guards on guards; a guard's own action does not trigger guards.
- A running execution keeps the guards it started with (the definitions and where they are attached); switching an
  attachment off acts at once.
- An event guard with its own action holds up the flow while the action runs.
- After a restart nothing is running, so nothing is watched; the counters of the interrupted execution stay with it.

## Where you see what guards did

- **History** of the artifact: one entry per firing under *Executions*, with a shield: "**Health guard** fired at Draft:
  paused the run (round 8, 14 min without progress)". A guard that failed, reached its cap or has a consequence that is
  not available yet says so.
- The **flow view** of the execution lists the firings under its header; `GET /api/v1/artifacts/{ref}/executions/{id}/flow`
  returns them with the counters in `guards`.
- The activity API (`GET /api/v1/artifacts/{ref}/activity`, MCP `list_activity`) returns them as kind `guard` with the
  facts.


**The shield in the flow of an execution.** *Open flow* shows the shield on every stage, action or node a guard watches, in the same place as in
the editor. It is **green and pulsing** while a guard is watching the place right now (the run is running, the place is being worked on and a
guard there is switched on) and **grey** otherwise (guards switched off, the place not running, the run over). Hover it: "2 guards, 1 active",
their names and the guards that fired in this run.

## API

| Method and path | What |
|-----------------|------|
| `GET /api/v1/guards?pipeline_id=` | The library: each definition with `used_by` and its `attachments` (with `pipeline_id`: only the guards attached to that pipeline) |
| `POST /api/v1/guards` | Create a definition (`name`, `description?`, `scope_types?`, `trigger`, `when`, `consequence`, `fallback`, `escalation`, `fire`, `action_id`) |
| `GET`, `PATCH`, `DELETE /api/v1/guards/{id}` | Read, change (acts on every place it is attached to), delete (`409` while attached; its action stays) |
| `GET /api/v1/guard-attachments?pipeline_id=` | Where guards are attached: `pipeline_id` is any graph that holds scopes (a pipeline or an action definition); `inner=true` adds the attachments inside the action definitions a pipeline uses. Each row has `graph_id`, `holder_kind`, `holder_name`, `scope_type`, `scope_id`, `scope_name`, `input_values` |
| `POST /api/v1/guard-attachments` | Attach: `guard_id`, `graph_id` (the pipeline or action definition that holds the scope; `pipeline_id` is the old name), `scope_type` (`pipeline`, `stage`, `action` of a pipeline; `definition`, `node` of an action definition), `scope_id` (left out for `pipeline` and `definition`), `enabled?`, `input_values?`; `422` for a scope the guard may not watch or that is not part of the pipeline, `409` when it is attached there already |
| `PUT /api/v1/guard-attachments/{id}/enabled` | `{"enabled": false}` switches it off there |
| `PUT /api/v1/guard-attachments/{id}/inputs` | `{"input_values": {"history": "${node:Summarise.output}"}}`: the values this place gives the inputs of the guard's action (see *The inputs of a guard action* above) |
| `DELETE /api/v1/guard-attachments/{id}` | Detach |
| `POST /api/v1/executions/{id}/heartbeat` | The heartbeat |
| `GET /api/rules/schemas/guard` | The fields, operators and consequences, and `variables`: the values the guard's action reads as `${var.guard_*}` |

The browser API (`/api/guards`, `/api/guard-attachments`) has the same routes and `POST /api/guards/preview`
(`guard_id`, `when`). MCP tools: `list_guards(pipeline?)` (the definitions with their attachments and their `input_values`, read-only),
`set_guard_enabled(guard, enabled, pipeline?)` (switches an attachment: its id, or the guard's name when it is attached
in one place), `heartbeat(execution_id, note?)`.

```json
{"name": "Stall guard", "scope_types": ["pipeline", "stage", "action"],
 "trigger": {"type": "interval", "every_seconds": 60, "for_seconds": 0, "cooldown_seconds": 600},
 "when": {"type": "group", "mode": "all", "items": [{"type": "condition", "field": "idle", "op": "at_least", "value": 900}]},
 "consequence": "pause"}
```

```json
{"guard_id": "…", "pipeline_id": "…", "scope_type": "action", "scope_id": "…"}
```
