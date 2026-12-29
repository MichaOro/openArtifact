---
id: releases
title: Releases
summary: What each version of OpenArtifact brought, one entry per version with the new features, changes, security and performance improvements and the notes for an update.
order: 90
since: 0.1.0
tags: [releases, updates]
---

# Releases

This page lists what each version of OpenArtifact brought: what is new, what changed, what became safer or faster, and what to do when you update. The assistant reads it with the tool `check_updates` to tell you what happened between the version you run and the newest one. Version 0.1.0 is the first release, so it is the first entry; the entries of later versions are added by the owner with each release.

## How an entry is written

Every version has **one section**. Its heading is a level-2 heading with the version and the date of the release, and below it come these lists, in this order, each only when there is something to say:

```text
## 1.2.0 (2027-03-01)

### New
- One line for each new feature.

### Changed
- One line for each change of behaviour.

### Security
- One line for each security fix.

### Performance
- One line for each improvement of speed or memory.

### Update notes
- What to do when updating, for example a setting to check.
```

The heading must be exactly `## <version> (<yyyy-mm-dd>)` with a version such as `1.2.0` (no `-rc1` or other suffix). A list has one `- ` line for each item; a long item goes on in an indented line. The newest entry comes first. A test reads this page and fails when a hand edit breaks the shape, because a heading that does not parse is not found by the assistant.

## 0.8.0 (2026-12-28)

### New
- agents: accept owner/name as the repository of an external agent
- agents: an external run brings the target into its branch and the agent resolves the conflicts (ADR-183, increment 3, package B)
- agents: an external run sees the target of its branch with its history (ADR-183, increment 3, package A)
- agents: base branch, branch and target from the run
- agents: Claude Code runs through a provider that is maintained in the application
- agents: external agents through the operator's own gateway, OpenAI-compatible for OpenCode and a bearer token for Claude Code
- agents: external agents with a branch lifecycle and a model relay, declared Code values, Mapping inputs
- agents: keep the CLI's error event and its last events in the step
- agents: keep the end of a failed CLI's output in the step
- agents: no turn limit for an external agent unless its author sets one
- agents: OpenCode uses a provider maintained in the application through the relay
- agents: the Agent node offers Missing branch only with a Branch and Bring in target only with a Target (ADR-183, ADR-153)
- agents: the bridge in the job from 127.0.0.1 to the relay's socket (ADR-184)
- agents: the provider is the first choice of an external agent
- board: the structure facts of the board in one module, the lane filters of the card list and the archive size at first paint
- code: declared input and output values and files
- code: let input and output values hold a list of objects or an object
- code: read declared output variables and rows for files
- deploy: the volume relay-socket, read-write in the application and named to the runner (ADR-184)
- editor: from the run in the settings of an agent node
- editor: Model source offers a maintained provider for Claude Code
- editor: rows for the input files, the output files and the variables
- editor: the kind OpenCode Zen in the providers dialog, with its fixed address shown read-only (ADR-184, increment 6)
- editor: the Model source of an external agent, with a maintained provider for OpenCode
- engine: free time formats for ${now}, named date and a checked set of codes
- graph: a condition of shown_when may say that the other setting is set (ADR-153, update 2026-12-13)
- loops: an item that did not reach a node of the collect text collects nothing
- mapping: draw a typed input reference in agent prompts too
- mapping: keep the labels apart
- mapping: map declared Code values and files in the Mapping tab
- mapping: offer the declared inputs of a Trigger as sources
- performance waves 1 and 2, the privacy headers, branch pruning once in main, and five fixes
- privacy: a registry of stored keys, a wipe, and the reaction to a lost session
- privacy: a stream that closed for good while the session is valid opens again
- privacy: a wipe removes every own key that is not a preference; the restore guard has a time limit
- privacy: the server tells the browser to keep nothing and ends a stream whose session was revoked
- providers: a provider states the interfaces it offers (migration 0112, ADR-184)
- providers: find the Anthropic Messages interface in the connection test
- providers: the provider dialog has a section Interfaces (ADR-184)
- providers: the provider kind OpenCode Zen, OpenCode's own service, for OpenCode only (ADR-184, increment 6)
- relay: run tokens and a guarded stream for the relay of model calls
- relay: the relay of model calls on a Unix socket, with its limits and settings
- relay: the step of an external agent shows what its run used of the relay (ADR-184, increment 7)
- runner: an agent job asks for the relay with a flag and the runner mounts its volume read-only (ADR-184)
- static: ModuleGraph lazy edges, chunk closures and chunk budgets
- static: ModuleGraph tells lazy import() edges from static ones, and chunks get budgets
- ui: one-row settings in the runtime card and a repository from the run
- validation: one module for the names of declared values, letters of both cases
- workbench: make the file name of Add safe and say what was changed

### Changed
- agents: the German help of the Agent node's Repository says owner/repository, as the English one does
- agents: the texts of the Agent node's setting for a missing branch keep the rule for node texts (ADR-183)
- api: deleting a card, an artifact or one execution drops the cached storage status
- api: deleting executions by hand drops the cached storage status
- board: a card is drawn again when the chips or buttons of another distribution answer differently
- board: a change of one card in place waits for the events that came before it
- board: a folded lane keeps the strip the server drew until the first list of cards is drawn
- board: a lane read that answers first is applied until the newer read answers
- board: a lane read that answers late does not undo a newer lane change
- board: a reconnect no longer clears the card memo, and a flush waiting for a frame moves to the timer when the tab hides
- board: an older lane read that answers after a newer one does not undo it
- board: only board.lanes events of the stream count against a lane read
- board: reading a card for a live event no longer applies the waiting frame early
- board: setWatched and setOpenQuestions catch up and write into the board's card again, as on develop
- board: setWatched and setOpenQuestions read the flag the board knows when the waiting event carries none
- board: the counts of the lanes stay as the server drew them until the first list of cards is drawn
- board: the lanes of the first HTML do not overwrite newer lanes, and the lane read at the stream's open is not held back
- board: the page draws the strip icons of a folded lane at first paint
- board: the settings of the lane headers that answer before the lanes do not draw the default
- board: the stream handler reads a card only after the events that came before it took effect
- cache: drop the storage status when the retention rules delete executions, and state the CLI install bound
- cache: state the retention-cleanup bound and test the flight identity check
- ci: pin the one uv release 0.13.13 in ci.yml and audit.yml
- ci: the full run is green again, and develop is the integration branch (ADR-187)
- compression: the ETag turns weak only when the answer is compressed; ADR-188 names the middleware slot limit
- editor: an action added while the one before is still being saved goes beside it, not on it
- editor: an Undo in the Mapping tab waits for the save of a setting typed just before it
- editor: an Undo in the Mapping tab waits for the save of a setting typed just before it
- editor: close the Add setting menu when the settings are drawn again
- editor: every write of a setting is tracked in the one save path, and a read waits for all of them
- editor: keep the node menu inside the window
- editor: remove an optional fields setting with its bin
- editor: show the edge menu only on hover or selection
- editor: steps of the Mapping tab take effect in the order they were asked for
- editor: the contracts batch leaves out a definition of the other kind than its node claims
- editor: the contracts batch leaves out a definition whose contract it cannot make
- editor: the contracts batch leaves out a definition whose contract it cannot make
- editor: the number in the address of an execution is encoded
- events: an event stream stays open when its session check raises, and ends after three failures in a row
- execution: an event that draws the live Trace again leaves the focus in its search
- execution: the flow page reads the run again when an agent works that it shows as not started
- execution: the Trace of an external agent step shows the empty state instead of throwing
- execution: the Trace of an external agent step shows the empty state instead of throwing
- forms: a form drawn again gives the focus back to the control that had it, not to the first one of its field
- guards: do not shadow the uuid import with the loop variable of the lane titles
- i18n: the dictionary is a deferred classic script, so no module waits for it at its top level
- i18n: the dictionary script is fetched at high priority
- i18n: the page tests expect the fetchpriority of the dictionary script
- integrate the open fixes (#71 #76 #78 #80 #81 #82 #83 #84 #86 #87 #88 #89 #91 #92 #94)
- js: the dictionary global and the node catalogue pass the storage scan of the privacy client
- mapping: give the shown label an opaque surface
- mapping: keep the labels above the lines
- mapping: keep the mapping tab's DOM contract for the label overlay
- nodes: bring back the warning about the text of a file in the help of the Code node's Input files
- nodes: the German help of the Code node's Input values names the type List or object, as the English one does
- nodes: the manifest says which kinds run a shell command
- nodes: the manifest says which kinds run a shell command
- perf: the wire section charges the board's runs read and the executions list to the right pages
- privacy: an unhandled error under /static leaves as no-store
- privacy: only the logout route clears the cache, and only a current-build file is public under /static
- privacy: remove the old localStorage copies, scan every spelling of fetch, say what the restore guard does not do
- privacy: the sign-in redirect keeps only the path, streams keep no-transform, and the session endpoint text says what exists
- providers: detect the Messages interface for OpenRouter too
- release: Release Please cuts the release from main, not from the default branch develop
- release: Release Please cuts the release from main, not from the default branch develop
- runtime: a job ended for its memory says so also when Docker's OOMKilled has not come
- runtime: the entry counts the kills of the OOM killer, so a job ended for its memory says so when Docker's flag has not come
- settings: a form is not drawn under a person, whatever arrives
- settings: a form that waits is not drawn while the focus moves inside it
- settings: a reader takes its own failure off the shared banner when it recovers, and the storage failure is shown again when the personal failure that replaced it recovers
- settings: a row of the runtimes drawn again keeps the focus and its tooltip
- settings: a storage failure does not take the banner from another reader, and a test waits for the events it is about
- settings: a storage status that arrives does not draw a form under a person who is typing
- settings: an event that arrives inside a save is held and the server is read again, not dropped
- settings: drop the storage status after the run limits are refreshed, not before
- settings: the assistant panel is not drawn under a person who has edited and not saved
- settings: the run limits are not drawn under a person who has typed and not saved
- settings: the Storage context follows its events without the database section, the banner keeps another reader's failure, a limit field takes the context's most
- settings: the Storage form gets its limits when the tab is shown, also when the layout hides the database section
- shell: a STOP change between the first HTML and the event stream reaches the page
- shell: the route and budget goldens, the node test and the replay of the stream's first frame follow the stop mark
- static: a dictionary under the build of an earlier release is served, not a 404
- static: a generated file under another build leaves as no-store, the constant is NO_STORE
- static: the import() scan skips strings and comments, and the budget rules are stricter
- static: the mount answers no-store for everything but a real current-build file, as ADR-194 5.2 requires
- tasks: a read of the runs never replaces a run that changed after it was asked, and the race test pumps the page
- tasks: two label changes of one card that overlap are both kept
- test: import re and Route in the first-paint test that the train's move of Held left out
- tests: the card.NAME expectation names now:date
- tests: the handbook lists the settings of the relay, the search test reads the running version
- tests: the handbook search test reads the running version
- tests: the quota test waits for the end of the run to forget its question
- tests: the SQL counter counts only the statements of its own block
- tests: type what five tests build and read (mypy strict)
- tests: wait for the focus of the picker before the card is focused
- the four races the CI history left open: editor adds, card labels, run_started, flow page
- tools: the quick run chooses the goldens that hash a changed locale file, template or sampled static file
- tools: the quick run chooses the shell golden for an English text or a template, as it does the other two goldens
- ui: say when the runtimes cannot be read, name the server-drawn sort mark, guard a phone width
- web: keep the key order in the node catalogue and the first answers in the HTML
- web: restore the doc comment of the export writes in http.js
- web: the catalogue and the first answers in the HTML keep the order of their keys

### Security
- sign-in returns to the card a link named
- the sign-in target is built without URLSearchParams.size

### Performance
- agents: providers as rows without the model tables, models on demand
- board: draw only what changed, once per frame, without forced reflow
- editor: node kinds come from a cached catalogue and a small overlay
- editor: read the contracts of a graph in one request (ADR-083)
- editor: the pipeline and action editors read the providers when an agent inspector first draws, not at start
- executions: ask for the first page of rows before the parts of the page have loaded
- i18n: the dictionary is one cached file per language, not part of every page
- integrate the open performance and privacy changes (#51 #54 #55 #56 #57 #58 #59)
- integrate the open performance and privacy changes (#61 #62 #63 #65 #66 #67 #68 #69 #74 #79)
- pages: the small first answers of the board, the lists, the guards page and Settings > Personal come with the HTML
- settings: a tab of the personal settings loads its data when it is first shown
- settings: keep the storage and runtimes status in a TtlCache and ask for storage once
- shell: the STOP banner, the missed notifications and the startup findings come with the first HTML
- static: serve fingerprinted files before the middleware stack, precompressed, and gzip pages and JSON
- static: serve static files before the middleware stack, precompressed; gzip pages and JSON
- tasks: count the statements of the board's card lists for 3 and for 30 cards, and cut the per-card text work of the preview
- tasks: the board asks for its runs together with its cards and again when the event stream opens
- tasks: the board asks for its runs together with its cards and again when the event stream opens
- tasks: the board reads its runs as summary rows
- ui: render what the server knows at first paint, not after the script
- ui: render what the server knows at first paint, not after the script

## 0.7.0 (2026-12-13)

### New
- agents: a fallback model of an agent, overridable per node
- agents: a GitHub MCP node keeps copies for the run, closes them with it and shows what it read locally
- agents: a GitHub MCP node may hold one repository
- agents: a Hand Over Tool leaves a long text or list in a file of its node
- agents: a list field that comes as a text is read as a list
- agents: a search budget per token for the GitHub MCP node
- agents: answer file reads and code searches from the local copy of a repository
- agents: fetch and unpack the archive of a repository into a throw-away copy of the run
- agents: several JSON lists in a row are read as one list, and the refusal says how to send a list
- agents: the agent loop switches to the fallback model
- agents: the editor takes a tool result limit above 100000 and shows 100000 as the default
- agents: the GitHub MCP node reads owner and repository tolerantly
- agents: the GitHub tool answers code reads from the local copy and the rest from GitHub
- agents: the local read of a file shows up to 100,000 bytes
- agents: the step shows which model answered and why the fallback was used
- agents: the tool result limit defaults to 100000 characters and has no upper limit
- archive: the archive uses the list bar with filters, orders and server paging
- artifact: the Artifact node archives and deletes a card
- assistant: refuse to set an Artifact node to delete a card
- assistant: the graph tools describe the rules of a Switch and how to keep their connections
- board: the list of cards says per card whether the acting person watches it
- board: watch, pin and the bin in one icon row in the card's corner
- check: a finding says which reference it is about
- check: a guard action reads the guard values without a variable_unknown warning
- check: warn about a branch port without a connection and a branch node nothing leads to
- check: warn about stages the line does not reach and about merges, note the loops
- dry-run: a mock carries the text files of its node
- editor: a detour that keeps company with a free line is tried on the grid
- editor: a node whose action declares no outputs says where to declare them
- editor: a router on a grid for the detours of the mapping lines
- editor: an action or pipeline node has a place for each input it declares
- editor: an anchor, a drag and a picker make a mapping in the Mapping tab
- editor: an If and a Switch between the actions of a stage
- editor: derive the places of a node that take a reference from its settings
- editor: derive the rows, conditions, changes and output fields of a node as places
- editor: edit and move a mapping with the picker
- editor: keep what the check says of each reference, and when it is out of date
- editor: map into the rows, conditions, changes, files and Output fields of a node
- editor: map into the rules of a Switch and draw Else as an ordinary output
- editor: mark a place that takes a file only while the value chosen is no file
- editor: name a field that a mapping creates from the node and the value
- editor: plan the edit and the move of a mapping
- editor: pointing at a mapping line dims the others, frames its two cards and lets its label take the pointer
- editor: put a reference into a place of a setting, appended and never overwriting
- editor: put a reference into a row, a condition, a change or a new field
- editor: replace a reference where it stands
- editor: say what choosing a value for a row, a part or a new field would write
- editor: selecting a card in the Mapping tab shows its lines, counters and a list of who gives to whom
- editor: the detours of the Mapping tab hug the cards they go round
- editor: the lines of the Mapping tab run round the cards
- editor: the lines of the mapping take the grid where the channels have no room
- editor: the Mapping explorer and the suggestions of a guard action list the guard values
- editor: the Mapping tab asks the check and lets its verdict win
- editor: the Mapping tab draws what a guard's place gives the inputs of its action
- editor: the Mapping tab says when a reference names an output an action does not declare
- editor: the picker of the Mapping tab offers a guard's inputs as places, closes #642
- editor: the pipeline editor has the Definition and Mapping tabs
- editor: the Switch window lists its rules with names, a fallback and the case switch
- editor: the values, the result and the position of the mapping picker as a pure model
- editor: write a new mapping through the save path with one entry of the history
- engine: a Timer of a pipeline waits, shows the wait and leaves its output open
- engine: an optional input that reads a node that has not run yet takes its default
- engine: card_waits can mark a queued continuation and end a waiting (migration 0111, ADR-182)
- engine: replay the path of a run through a branch node between the stages
- engine: replay the path through an If or a Switch of a stage
- engine: run an If or a Switch between the actions of a stage
- engine: the Artifact node gets Children, Start processing and Wake parent (ADR-182)
- engine: the node Wait for children parks a card and a wake continues it
- engine: the size of a value kept whole and the Build Context default reach the engine
- engine: the store keeps whole the latest output of every node a reference names
- engine: the stored output of a step follows the size of a value, and a mock may be as large
- engine: the table card_waits and its one owner (migration 0110)
- engine: walk the line between the stages through an If or a Switch
- graph: let an If and a Switch sit between the actions of a stage
- graph: let an If and a Switch sit on the line between the stages
- graph: the Timer may stand in a stage and on the line between the stages
- guards: a question carries the results a guard's mapping names
- guards: an attachment keeps the values for the inputs of its guard's action and a run freezes them (migration 0108)
- guards: checks and versions see what a guard's places map (ADR-177 P5)
- guards: one list of the guard values, used by run_body and served with the guard schema
- guards: the engine binds the inputs of a guard action from the place's mapping
- guards: the Guards page shows what a guard's action takes and what each place gives
- guards: the History and the flow page show what a guard's action was given
- guards: the inputs of a guard's action are mapped in the pipeline and action editors
- guards: the mapping of a guard action's inputs is set when attaching, replaced by PUT .../inputs and served with runs_action_id
- guards: the read model of a guard names the fallback of its published version
- limits: the run limits name the saved texts longer than the standard length
- limits: the server reads the content length in effect instead of 100,000
- limits: the sizes a user sets are stored, frozen, checked and read from one place
- management: the four management pages filter, order and show tags with the list bar on the server
- management: toolbar in two groups over entries and panel, remembered order, every tag in the Overview
- mapping tab, waiting for children, flow nodes in pipelines, artifact node, guard inputs, sizes from one place
- mapping: judge each reference of the graph from the data the editor has
- mapping: list the values the explorer offers as facts for the verdicts
- mapping: mark a broken reference at its node and draw a line that does not fit another way
- mapping: say in plain words what is wrong with a reference and what to do
- markdown: a link to a file of a card's Workbench stays in the application
- runtime: the runner takes the largest sizes a user can set
- settings: the column Sizes of the Execution tab
- settings: the content length is the first field of the column Sizes
- switch: the Switch routes by a list of rules with named outputs and a fallback
- tags: a pool of tags per management page, the tags of an element and the lists filtered and ordered on the server
- tags: the building blocks of the tags in the browser: the shared pool, the tag choice, the management of a page's tags, the tags of a row and the list bar with its filters as data
- tags: the Properties windows of pipelines and actions choose their tags from the page's pool instead of a text
- tags: the search of the management lists finds what each page found in the browser before
- tasks: a card that waits for its children shows it on the board, in its window and in its history (ADR-182)
- tasks: a child wakes the card above it and a parked card goes on (ADR-182)
- tasks: a parked card whose children are all done goes on without a wake in both settings of Go on (ADR-182)
- tasks: filter, search, order and page the archive on the server
- web: the browser holds a text to the content length stored now
- workbench: a third source persisted for a file the user detached from its execution (migration 0109)
- workbench: copy a link to a file, open the Workbench on it, a notice when it is gone
- workbench: persist a file of a run or every file of an execution, kept when the execution is deleted
- workbench: the window persists a file or every file of an execution and shows the group Persisted

### Changed
- agents: a copy that could not be made does not use up one of the three of a run
- agents: a JSON list with unescaped quotes in an entry is read by its entry borders
- agents: a list written as broken JSON is refused with the place of the break
- agents: an exhausted search budget tells the agent not to repeat the call
- agents: find_files follows Tools to include and is not a tool the server lacks
- agents: the prompt fields of the agent editor hold what the schema allows
- api: a request body and the inputs of a call hold ten texts of the standard length
- artifact-fields: read the content length at call time, no two-way dependency with engine
- assistant: a message of the model or of a tool is stored up to the standard length
- assistant: place an If added to a stage inside the frame of the stage
- board: the parent a card leaves reads its progress again
- card-dialog: a rail higher than the window scrolls in a dialog of at most 90 % of the window again
- card-dialog: a rail with more entries never gets a lower dialog than one with fewer
- check: graph reads the guard values without a module-level import of guards
- dry-run: a mock that names the file of a long text without holding it says so
- editor: a node whose inputs are written in its window says so in the Mapping tab
- editor: close the picker and redraw the Mapping tab when a placed contract changes
- editor: only a label beside its line takes the pointer; a label under a neighbour's hit stroke is its own line's
- editor: stand the sheet of the mapping picker beside the sidebar
- editor: the Hand Over Tool's manifest names the setting whose fields are its data
- editor: the lines of the Mapping tab are routed the same in every load, and a run keeps off the lines it would run beside
- editor: the value of a text field and a mapped input value take the standard length in the editor and the node
- engine: ${card.*} is the card as it is when a node starts
- engine: a branch node on the line between the stages is read by its id
- engine: a card whose children are all done passes the node Wait for children at every wake too (ADR-182)
- engine: a reference never delivers a removal mark or a cut text as the value
- engine: a reference reads the data and the output the context shed to fit its limit
- engine: a reference to the output of a node is the whole output, whatever its size
- engine: a required input of an action with a default takes it for a node that has not run yet
- engine: a result carried by a question or a handover is never cut by the carrying
- engine: a result line of a Code node over 8 KiB is read, and data over its limit fails the node
- engine: data of a Code and a Script node takes texts of the standard length
- engine: Edit Fields keeps every field as its own variable and a long value is read whole behind its marker
- engine: Edit Fields keeps every variable as data and leaves a long Mapping field in a file
- engine: every reader of a result reads what a reference reads, and a stored context gets its shed data back
- engine: Get comments reads a comment of the standard length whole by default
- engine: GitHub texts are whole in lists, files, diffs and the assistant's reads continue by offset
- engine: lists, For Each, Join List and Build Context take texts of the standard length
- engine: SQL results, web tool answers, tool descriptions and commit messages follow the standard length
- engine: the Artifact and Card nodes find the earlier visit of their node by its id
- engine: the card of a run may be as long as a card can be saved
- engine: the context file of a Code node has the data a node left in a file, whole
- engine: the file of a spilled text is loaded although the context shed the data of its node
- engine: the first row of a result is kept whole whatever the byte limit says
- engine: the output of an agent with an answer format is the whole answer, and an input that arrives cut says so
- engine: the Workbench list and the last answer of an external agent follow the standard length
- execution: Paused freezes the Trace of a working agent, Live catches up
- fields: a text field of an artifact may have the standard length of a content string
- github: the text of one issue, pull request, release, review or comment is kept whole
- guards: the help of Logic names On Fail and "If its action fails"
- guards: the inputs of a guard's action are bound within the sizes of its run
- mapping: keep the data keys of an agent out of the table of connection kinds
- nodes: the texts of the artifact, GitHub and Switch settings keep the rules of the node texts
- nodes: the texts of Wait for children keep the text rule of the node kinds
- nodes: Wait for children offers no Retry on fail, like the other flow nodes
- storage: classify page_tags and page_tag_links as visible data (ADR-084)
- tags: a name typed in the management of the tags survives the answer of the pool's load
- tasks: a continuation refused for good ends the waiting once and says why (ADR-182)
- tasks: a stage of the archive filter is found by its published name and by its name in the draft
- tasks: saves of different fields of one card that overlap no longer take each other's field away
- tasks: the wake service keeps a wake at a shutdown, never raises, ends a waiting no run can honour and goes on when every child is done (ADR-182)
- tasks: Wake Parent cannot fail the run of the child by a read before the wake service (ADR-182)
- tools: read the written size of a setting through getattr
- web: a refused content text is said once, by the line under its field
- workbench: the origin line of a persisted file wraps instead of cutting off its time

### Performance
- editor: no grid while a card is dragged, one full drawing at the drop
- editor: the router keeps the path of a line whose shape did not change and tests every other point

### Update notes
- switch: the old Switch format (value, case_1 to case_6, case_operator_1 to case_operator_6) is no longer read. The check and the run refuse such a node with "Old Switch format is no longer supported: set the rules again"; saving the rules clears it.

## 0.6.0 (2026-12-06)

### New
- editor: the code field has line numbers, grows with its lines and checks syntax with an underline on the position
- engine: a content text may have 100,000 characters, and what does not fit the run is a file
- execution: show why a node failed at the node, and why the run failed at the top
- faster loading, failure display, notifications, syntax check, and time-balanced CI blocks
- graph: a code text can be checked for syntax errors in the sandbox, as the node's language says
- notifications: temporary notifications: service, event, API and MCP tool, shell display, personal settings, first trigger
- rules: the action Notify tells that a rule was executed (lane, board, retention, guard)
- tasks: the board's list carries the first words of a long card text instead of the whole text

### Changed
- ci: spread the test files over the blocks by their measured run time
- editor: every setting that takes references shows the names of nodes and sends their ids
- editor: the default and the value of a field take as many characters as the server allows
- engine: the engine hands out no limits, the syntax check reads them from the app state
- engine: the step of an Output whose values cannot be worked out says why it failed
- graph: a node written by the name its card shows is stored and read with its id
- ui: the open rule of the retention list fits a narrow screen with the list of actions

### Performance
- board: the lanes that hold cards show quiet placeholders and the board is busy until the cards are drawn
- board: the start asks for the card list with the preview
- board: the start sends its requests together and the stream's first open does not load again
- editor: the editor is busy until its graph is drawn
- editor: the graph is asked for with the node kinds and drawn before the contracts have come
- web: cache the static files for ever under a URL that carries the build
- web: the pages name the modules they import so the browser fetches them as one set

## 0.5.0 (2026-12-06)

### New
- assistant: a message keeps the prompt and completion tokens of its round and the round event carries them
- assistant: a small pure counter that climbs a number in steps of its order of magnitude
- assistant: clear the history from a trash button that shows its words on hover
- assistant: one route deletes every finished session with its transcript
- assistant: the chat model sums the tokens of a question and gives the live number
- assistant: the panel shows the tokens of a question, live beside Working and under the last answer
- assistant: the session writes its rounds while the loop works, through a sink of its own behind TurnSink
- assistant: the transcript carries the prompt and completion tokens of each round
- ci: the release scans the pushed image, signs its digest and publishes only after both
- deploy: a fixed bridge name for the agents network as an opt-in example, and host rules in the security guide
- deploy: the list of hosts agent jobs may reach, and the script that turns it into the proxy's configuration
- deploy: the optional compose profile egress, an internal network with one proxy as the way out of agent jobs
- edit-fields: a type for each field of the Mapping mode and the values of a Mapping node as data
- edit-fields: the help of the fields setting names the type of a row
- editor: a connection under a card is pale there and out of reach, hover, bar and click belong to the free part
- editor: the Mapping mode of the Edit Fields window is a list of rows with a type choice
- editor: the rows of an Edit Fields mapping get move arrows on a small or touch screen
- editor: the type select of the Mapping rows has no Default entry and shows the type a row without one gets
- editor: typed rows of the Mapping mode in the names the editor offers, and the rows of the text as a list
- events: the assistant's round event reaches the browser
- external: agent and install jobs on the agent network get the egress proxy, and the runner refuses a proxy on a network that is not internal
- run lifecycle hardening, assistant and editor usability, core test tier, agent egress profile
- security: count the refused sign-ins and show the count at /api/security-events/refusals
- security: the interactive API page can be switched off with OPENARTIFACT_DOCS_ENABLED
- tasks: a card can be created pinned and a pipeline's needed fields can be read before the card exists
- tasks: the create dialog offers parent, pipeline, stage, action, fields, pin and Workbench files
- tools: check the relations, statuses and update sections of the ADRs

### Changed
- api: keep the fields of the emergency stop state in the openapi document
- ci: ci.yml and audit.yml install the uv release that the image ships
- ci: the job that calls the release grants the token of identity the signing job asks for
- ci: the release page does not wait for the result of a job that may fail
- ci: the release page is made for the tag the workflow is given
- ci: the release reads the tag as a quoted variable and accepts a plain version only
- config: refuse to start without a token when not listening on loopback
- database: a connection that is thrown away after a cancel gives its open write back
- engine: a resume that has committed gives its run its job also when the caller is cancelled or the answer cannot be read
- engine: a resumed run gets its job even when the news of its resume fails
- engine: a run decides at its last step whether to apply its end action by whether its end was saved
- engine: a stop takes the job it took, not the end action of an earlier run of the card that is still finishing
- engine: a stop that takes the job of a paused run in its last steps gives the place of the card back
- engine: a stop whose closing write fails for good logs an error that names the card
- engine: a stopped parked run does not free its place before its cancelled job ends
- engine: a verdict of an interval guard that comes while the run ends does not cancel its job
- engine: a wake-up does not try an entry again that was gone, so a queue row that stays cannot keep it spinning under the lock
- engine: a wake-up that ends at the queue row of an execution that is neither queued nor waiting logs one error and leaves the row
- engine: let a parked job go on as soon as its release is committed, before the news of it goes out
- engine: read the answer of a committed stop on its own so that a locked database does not repeat the stop
- engine: the emergency stop goes on after a failed stop and a stop is tried again on a locked database
- engine: the emergency stop skips a run whose end is saved instead of cutting its last steps short
- engine: the end action of a run is an EndAction with the same words on the wire and in the activity log
- engine: the end actions are kept by open execution, so the service no longer checks the database after it asked for an end action
- engine: the end actions know which executions are open and defer says whether the run's end will take the entry
- engine: the error of an entry that cannot be cleared does not claim a state the entry may not have
- engine: the flag of the stop gate is read-only and the quota gate hands out its weights as a read-only view
- engine: the result of a start from the queue is a WakeOutcome, and the wake loop ends in assert_never
- engine: the shutdown waits for the last steps of a run that has ended and the waker starts nothing once it is closing
- engine: the waker removes the queue row of an ended execution instead of stopping at it
- engine: wake the queue after a stop gave back the place of a job it took in its last steps
- handbook: the cover page names the running version and the page of Edit Fields starts with the release that brings it
- nodes: the texts of the Edit Fields modes keep the short text rule
- runtime: the runner warns at its start when the memory ceiling cuts the floor of an agent job

### Update notes
- config: an installation that listens on a non-loopback address without OPENARTIFACT_API_TOKEN no longer starts; set a token or OPENARTIFACT_ALLOW_OPEN_NETWORK=true.

## 0.4.1 (2026-12-05)

### Changed
- artifacts: the service applies the end action at once when the run ended before its entry was made
- board: the window with all the children of a card shows the accordion of a child that has children of its own
- docs: the timeline page escapes a quotation mark in a title attribute too
- engine: a card removed while the queue is read is not written back, a wait that is being written is not dropped
- engine: a failed run gives back its place in the quota before its card is free
- engine: a guard action no longer writes the error kind of the run or ends with its question
- engine: a host with an @ is not written to the log or the answer of a failed lookup
- engine: a job leaves its end action to a stop only when the stop took it, and a lost waiting run applies its own
- engine: a Postgres connection URL with an unencoded @ in the password is refused
- engine: a run aborted by the shutdown forgets its end action instead of applying it
- engine: a run that stops its own card is refused with 409 before anything is marked
- engine: a run that waits for the quota keeps the question its agent asked
- engine: a start that has committed always gets its job, also when its caller is cancelled
- engine: a stop checks the starts on their way again after it looked for a queued start
- engine: a stop marks the card before its first await, and nothing begins the card until the stop is over
- engine: a stop of a card that is already being stopped answers 409 before it marks anything
- engine: a wake-up that is cancelled while a waiting run goes on gives back the place it took
- engine: an interval guard cancels the job that walks its own run, not the job the card has by then
- engine: reading the quota at start does not wake the queue, the first wake-up is the queue watch
- engine: the first action of a start does not take the place of a run that waits mid-pipeline
- engine: the guard state of an execution is written one at a time and taken when its write is at its turn
- engine: the recovery at start reads the queue into the mirror before the first request is served
- engine: the shutdown also cancels the job of a start that committed meanwhile and refuses new starts
- engine: the stop gate keeps a value it was told over an older read of the database
- examples: the example distribution requires the released minor 0.4
- i18n: a language code that is not one reads no file
- runtime: an agent job gets 2048 MiB of memory at least, OpenCode is told its heap, and a job killed for its memory names the settings

## 0.4.0 (2026-12-05)

### New
- ci: the page of releases is filled from the changelog on the release pull request
- core: the application is a core and a distribution 0 that registers into it

### Changed
- core: a page-region template that cannot be read refuses its distribution; review fixes
- core: alembic check names distribution 0 as the host when it works out the foreign tables
- core: draw a foreign part that fails while a page is drawn empty, with one finding
- core: the board tools of the MCP server are a private attribute of the application, not an attribute of app.state
- core: the board tools of the MCP server live on the application, not in a weak cache that keeps every finished application alive
- core: the layout file arranges only arrangeable slots
- core: the migration run and the start check name the host, and a broken foreign chain is one sentence
- core: the parts' guard objects are private attributes of the application, not entries of app.state
- image: the start ends with exit code 2 when the migration stops with its sentence

## 0.3.0 (2026-12-04)

### New
- If node on a condition tree, ${now}, decimal separator, test tiers and quick run

## 0.2.0 (2026-12-03)

### New
- agents: a note after a call made again and again in a run, repeat_hint_after (card #436)
- agents: add keenable search tool node
- agents: an answer longer than the run context keeps is also the file output.md of the node
- agents: no time limit by default, and a reserve for the answer when one is set (card #433)
- agents: the HTTP Request tool opens the pages the agent names and only reads
- agents: the runtime is part of the agent definition (ADR-116 addendum 2)
- agents: write the rounds of an agent step while it works (card #430)
- assistant: a message can carry the user's confirmation of a start for its own run (card #275)
- assistant: a stored tool name that is no longer a tool is ignored and reported; tests of the tool toggles (card 286)
- assistant: board tools channel assistant, store reopen and close_running, public loop settings (card #268)
- assistant: card tools in the assistant channel with the write budget, a bulk limit of ten, the dry-run rule and no start or stop tools (card #261)
- assistant: every OpenArtifact tool names its area and the options carry it
- assistant: every tool names its provider and the options route returns it
- assistant: get_comment reads a long comment in parts, list_comments and get_artifact mark what is cut
- assistant: get_ui_context, the screen on request, framed and without credentials (card #289)
- assistant: GET/PUT /api/settings/assistant on the browser API and the form manifest, with tests (card #257)
- assistant: GitHub token select in Personal settings and the limit hint in the window, closes #290
- assistant: read tools for the change log, agents and guards; tests and ADR-125 addendum (card #269)
- assistant: read-only GitHub tools with an optional assigned token and a limit notice, closes #290
- assistant: refused tool calls and write calls in the security events, with session id and requester
- assistant: set_agent_draft and set_guard_draft, draft tools that merge, log as assistant and never publish (card #270)
- assistant: six draft tools for graphs (create, add, update, delete node, connect, disconnect), never publishing, with the author in the change log, a write budget and a refusal of plaintext secrets (card #260)
- assistant: start_pipeline only with the user's confirmation held by the session, only the published version (card #271)
- assistant: the Assistant tab of Settings > Personal with provider, model, tools, write permission and limits (card #266)
- assistant: the chapter Releases and the read tool check_updates with a rule in the system prompt (card #284)
- assistant: the chat takes as long a text as a card body or a comment, and a text over the limit is never cut
- assistant: the chat view in the panel: messages, tool lines, Stop, the confirmation of a start and the states (card #275)
- assistant: the chips widget has groups and tooltips; the assistant form has two columns and a model select (card #266)
- assistant: the frame for text of others in the assistant channel, around board tools and graph tools (card #269)
- assistant: the history in the panel: list, paging, open, delete, status marks, Escape order (card #274)
- assistant: the lists the settings page chooses from, as a read route (card #265)
- assistant: the panel is the whole screen on a phone, with a keyboard-aware input and 44 px controls (card #276)
- assistant: the panel undocks into a floating window, movable by its title bar, state in sessionStorage (card 277)
- assistant: the pure model of the conversation history and the 404 rule for a stored id (card #274)
- assistant: the registry of the assistant's own tools and seven read tools for graphs, node types, the check and versions (card #259)
- assistant: the routes of the assistant, reachable from the application window only (card #262)
- assistant: the run of a session with a fake-model tested loop, allow-list toolbox, limits, stop, emergency stop, events (card #268)
- assistant: the setting assistant.config, the fixed system prompt and the definition a session freezes (card #257)
- assistant: the storage of assistant sessions, tables, migration 0094 and the store service (card #258, ADR-127)
- assistant: the system prompt answers the request as asked, without greeting, with the user's level of detail (card #278)
- assistant: the tool picker in the settings: group quick-choice boxes derived from the single tools, a box and a description per tool (card 286)
- board: the dragged card takes the shape of the lane under the pointer, a card or the number icon (card #223)
- board: the grouped view draws children of children as nested accordions, finds deep cards in a search and keeps one place per card (card #291)
- board: the grouped view's model nests children on every level, with a cycle guard and a depth limit (card #291)
- changes: agent writes are logged with names of the fields (card #254)
- changes: guard writes and attachments are logged on the guard and on its holder (card #254)
- changes: pipeline and action edits write the change log, and a version names the real channel (card #254)
- changes: the changes routes, the event definition.changed, ADR-124 and tests (card #253)
- changes: the table definition_changes, the recorder and the reader, author kind assistant (card #253)
- db: migration 0087 lets graph_nodes hold the Code node (kind script)
- editor: a dragged node settles on the edges and centre of other nodes, with a guide (card #248, stage 1)
- editor: a dragged node settles with equal gaps and marks them (card #248, stage 2)
- editor: nodes that share a name carry the action marker #1, #2 for every kind, not (1), (2) in the reference list (ADR-082 addendum 4)
- editor: snapSpacing, the pure calculation of equal gaps between nodes (card #248, stage 2)
- editor: the edge kind loop with the route back, drawn below the nodes into the bottom input Next item (card #238, stage B)
- editor: the mirror of body_of; the suggestions offer ${loop.*} only in the branch of a For Each (card #238, stage B)
- editor: the open editor loads a change of its draft made elsewhere, or offers Refresh while a window is open (card #255)
- editor: the reference suggestions offer output.md for an agent and its step shows the file
- editor: the setting in the agent editor and the note in the trace (card #436)
- editor: tools of an agent settle on edges and equal gaps like other nodes (card #297)
- engine: an agent node with an external runtime runs its prompt in the runner (ADR-116 addendum 2)
- engine: check the weighted quota before every action with an agent, the run waits and goes on
- engine: the files of an execution, kept for its later nodes and gone when it ends (ADR-119)
- engine: the weighted quota of executions as pure arithmetic, not applied yet (card #365)
- external agents, execution queue and quota, guard views, assistant tools
- flow: the count on the way back, Item n of m on the For Each card, the steps of the history in groups by item (card #238, stage B)
- for-each: the check before publishing knows the loops (card #238, stage A)
- for-each: the engine runs For Each as a branch with a back edge (card #238, stage A)
- for-each: the kind for_each, its manifest and migration 0090 with item_index (card #238, stage A)
- graph: a reference to one file of a node, ${node:ID.file:PATH} (ADR-119)
- graph: a setting can name a help document, and the Code field's help lists the allowed imports from the code (ADR-118)
- guards: keep the text of a guard action that passed with its firing and in v_guard_decisions
- guards: the fact agent.repeat_total, the most identical calls in a run (card #436)
- guards: views for the health of an agent, its content and the guards' decisions (card #430)
- handbook: GET/PUT /api/settings/handbook and POST /api/settings/handbook/sync, browser only, audited (card #283)
- handbook: the handbook folder in the package with a loader, a keyword search and two chapters (card #256)
- handbook: the handbook pages in the database with an FTS5 index, read by search_docs and read_doc (card #282)
- handbook: the Handbook section in Personal > Assistant: state, Update handbook, last result, repository and branch (card #283)
- handbook: the manual sync service: the archive of the branch with an ETag, read as a stream, checked whole, then replace_all (card #283)
- i18n: the texts of the loop display in English and German; e2e of For Each in the editor, the flow page and the history (card #238, stage B)
- keenable: the manifest offers recency and most results, the credential is optional
- lanes: drop clear_state and clear_labels, an empty "Put labels on the card" clears the labels (ADR-109 addendum 3)
- lanes: migration 0096 makes a lane's key its id and rewrites every stored key (card #263, stage 2)
- lanes: the key is the id in the code; guards name a lane by id and the editor shows the title (card #263, stage 2)
- lanes: the lane actions Reset the state and Clear all labels (ADR-109 addendum 3)
- lanes: the old key is no input any more, lanes are addressed by id or name (card #263, stage 1: interface)
- lanes: the web page addresses lanes by id (card #263, stage 1: page)
- lists: lists as the output of a node, Split List and Join List, list_max_items (card #237, stage A)
- lists: the interface of lists: three menu entries per list, a folded list in the step detail, Items per list on the Execution page (card #237, stage B)
- mcp: list_workbench and get_workbench_file, the Workbench of a card read over MCP and by the agent node (card #247)
- nodes: the Code node, Python without commands, with the result contract and a seam for files (ADR-118)
- queue: queue a start at a limit, wake at every end, cancel, 202 on every way
- queue: show queued executions in the list, the history and the card
- queue: status queued, table execution_queue and the notes of the places (migration 0099)
- queue: the state waiting as the second kind of entry of the queue, migration 0100
- quota: a weight may be 0 and then takes no place (card #435)
- quota: the kind of an action, the ledger of what is held and the numbers of a note
- repeat: Repeat gets its own loop icon from the catalogue instead of the provisional rerun arrow (card #239, stage B)
- repeat: Round n of m on the flow page, rounds as groups in the history with measures and stop reason, ${loop.round} in the menu, loop_max_rounds on the settings page (card #239, stage B)
- repeat: the check before publishing knows Repeat (card #239, stage A)
- repeat: the engine runs Repeat as a branch with a back edge, rounds, the progress rule and loop_max_rounds (card #239, stage A)
- repeat: the kind repeat, its manifest and migration 0091 with round (card #239, stage A)
- rules: several actions per card rule, the Labels matrix replaces add_labels, the action Remove a mark (ADR-071 addendum 8)
- rules: the card rule action Move card to lane with its loop guard (card #369)
- runtime: a script job kind with a stricter policy and a host that guards the script (ADR-118)
- script: input files for the Code node, opened under in/ and read only (ADR-119)
- script: the Code node takes the files a script wrote in its working directory (ADR-118)
- script: the Code node's step detail shows the files it made, with a shortened excerpt (ADR-118)
- settings: install, update and roll back the external CLIs through operator-only endpoints (ADR-116 addendum 2)
- settings: the assistant's tools as an accordion of provider and access with derived switches
- settings: the tool picker groups OpenArtifact's tools by area under Read and Write
- settings: the weighted quota and its weights as personal settings, not applied yet (card #365)
- start: findings of the start are stored, logged and acknowledged in the browser (card #295)
- tools: the read tools search_docs and read_doc over the handbook, framed as data (card #256)
- trace: show the text, the calls with their data and the prompts of an agent in the Trace (card #430)
- ui: an information-only window shows the start findings until acknowledged (card #295)
- ui: choose the runtime in the agent editor and install the CLIs under Settings, Run limits (ADR-116 addendum 2)
- ui: Move card to lane in the rules editor, the reason of a rule that is off, the new history and finding texts
- ui: one window with two sections for the executions the system ended and the start findings
- ui: the (i) of a field with a help document opens an overlay, the Code field's how-to (ADR-118)
- ui: the Changes tab next to Versions for pipelines, actions, guards and agents (card #267)
- ui: the guard entry on the card's history shows the start of its action's answer
- ui: the model of the one window for system notices (executions and start findings)
- ui: the page answers the assistant's request for the screen (card #289)
- ui: the state waiting in the executions list, the notes of the queue and the quota settings
- web: the assistant entry of the main navigation, a button after a divider and no page (card 273)
- web: the assistant panel of the shell, open per tab across pages, with a not-configured notice (card 273)
- workbench: one table with a folding group row per execution, the newest open (status badge, files and size, counts in the footer)
- workbench: Read can hand a file over under a fixed name (Hand over as), the check accepts it, two hints in the messages (card #249)
- workbench: rowsOf, the tree of an execution as flat table rows
- workbench: the explorer at the card, the limits and days in Personal settings, the tests of the node and its edges (card #241, stage B)
- workbench: the explorer lists the files as a table, one per execution, every row plainly clickable
- workbench: the node Workbench, the table workbench_files, the limits and the days after archiving (card #241, stage A)
- workbench: the table keeps files the user uploads, owned by the card (card #368, migration 0101)
- workbench: the window uploads text files, asks for another name when one is taken and removes an upload (card #368)
- workbench: upload a text file to the card, browser only, with the content check and the rename answer (card #368)

### Changed
- agents: Max characters of the HTTP Request tool stops at 16000 and Tool.limit_bytes is gone, the 16 KiB limit holds for every tool
- agents: the answer format and the Hand Over Tool keep text that looks like a reference; only tools whose arguments leave the run are refused (regression of 2d38465)
- agents: the Keenable tool always tells the model its mode, query and url (run #10 of card #227 called it 8 times with {})
- agents: the Keenable tool calls api.keenable.ai, the host api.keenable.com does not exist in DNS (run #11 of card #227)
- agents: the refusal of a foreign reference in a prompt names ${card.NAME} with single braces (the string was not an f-string); the handbook chapter quotes it
- agents: the secret fields of an external agent hold only a name (check secret_name, ADR-102)
- app: the application waits for its cancelled loops (cleaning, card sweep) before the database closes
- archive: a search for #123 finds the card with that number, not the cards that mention it
- archive: plain digits in the archive search find the card with that number and titles containing them, like the board (ADR-091)
- assistant: the assistant does not dry-run a draft; a published version still runs (finding 1 of card #272)
- assistant: the Assistant tab of Personal no longer takes the shell panel's attribute, so the panel binds and closes there (card 285)
- assistant: the delete icon of a conversation is a danger icon and turns red on hover
- assistant: the end of the application ends a running session while the database is open
- assistant: the Personal page loads the stylesheet of the chips (card #266)
- assistant: the undocked window keeps its background while dragged and shows no focus ring after a page change
- board: the header of an accordion counts the archived children when all children are archived, instead of 0 (ADR-095 add.5)
- check: a list a Code node returns in data is not judged by the check before publishing (ADR-120 addendum 2)
- credentials: the credential window shows the value field of the Keenable type
- css: a comment names card 295 without the hash (the colour test read it as a hex colour)
- css: card numbers in comments are written without '#', so the token rule does not read them as colours
- db: migration 0089 follows 0088, one head after the merge of cards #236 and #237
- db: the kind check of graph_nodes lets the Keenable Search node in
- editor: a stage chosen from the menu of a released line is made and connected
- editor: the bin of a removable setting sits in the label's row, clear of the text area's copy button (ADR-074 addendum)
- editor: the markers of equal gaps are dashed like the other guides, only their end ticks stay solid
- editor: the merged reference list offers the file entry of card #236 next to the list entries of card #237
- editor: the table of loop kinds of the editor knows repeat, as the server's LOOP_KINDS does (cards #238, #239)
- engine: a failed end action of a run leaves an activity entry on its card
- engine: the quota check also reads the action nodes of a called pipeline, with tests for the parked wait
- engine: the view of a node keeps the arrival of a For Each when the files of its settings are loaded (merge of cards #236 and #238)
- external: a key typed in the wrong place is not repeated on newer Python either (CI of PR #13)
- guards: old-revision databases get only the views that existed then; handbook examples follow the new field uploads of list_workbench (card #368)
- guards: the views are checked once when they are made, so a view of a table that is not there yet is left out (a database at an older revision)
- handbook: the Handbook section shows the fixed source as text, the repository and branch fields and their Save are gone (card #283)
- handbook: the source of the handbook is fixed in code, the settings and the PUT route are gone (card #283)
- http: a temporary name lookup failure is tried once more, a failed one names the host and the kind and is logged (all users of the guarded path)
- keenable: the tool speaks the service's documented interface (query, X-API-Key, keyless public endpoints, recency, publish date, exact read permission, service errors told to the model)
- nodes: shorter label and help of the repeat note of the agent (the text rule of the node texts, red in the CI of PR 14)
- nodes: the labels and help texts of the agent, HTTP tool and Tavily nodes keep the text rule
- nodes: the texts of Split List, Join List, Keenable Search, HTTP tool and Code follow the node text rule (English and German); the fixture and the guide follow
- sandbox-tests: the unreachable model server test waits for the CLI's own end of its retries
- security-log: the summary of dropped refusals again comes with any stored event of nobody known (a regression of the per-source budgets of card #288)
- settings: a limit set back to the default or switched off is saved again (card #365)
- settings: the count of a tool level keeps the room of three digits so the bars are equally long
- settings: the tool picker had a duplicated block from a faulty edit and did not load
- sqlite: a WITH named like a guard view reads nothing inside it; the views are read through a layer per connection (card #431)
- storage: a failed background cleaning pass is a finding in the system window (card #294)
- tasks: an archived child keeps counting as done when its lane at archiving meant done (parent progress, card #232 read 4 of 7)
- templates: a comment names card 295 without the hash (the colour test read it as a hex colour)
- tests and comments of the merged cards: the Personal tab list names the Assistant tab, the card action count names the Workbench entry, two comments no longer read like hex colours
- ui: a running visit counts up in the flow panel from the same clock as the header; durations show whole seconds only (floor)
- ui: shorter texts of the SQLite data source, no colour literal or card number read as colour in execution.css
- workbench: the download button of a file row is the shared small icon button (rounded square), not a circle

### Update notes

## 0.1.0 (2026-12-01)

### New
- Pipelines of nodes (stages, agents, guards, Code, HTTP, GitHub, Postgres, Artifact, If and Repeat) that run on cards of a board, with versions, a draft and a published state.
- Actions: reusable definitions that a pipeline calls as a node.
- Agents with a choice of providers and models, tools, limits and a state of their own, and external agents that run in a sandbox.
- Guards that check a card at an event, such as entering a lane, and decide whether it goes on.
- The assistant in the application, with tools to read and to draft pipelines, actions, agents and guards; it never publishes.
- An MCP server with the board tools, and a REST API for the board.
- The handbook: tested chapters you can read in the repository, and the assistant reads it from the database after you update it in Personal > Assistant.

### Changed
- First release: there is no earlier version to compare with.

### Security
- Credentials are stored encrypted and appear in pipelines only as references like `${secret:NAME}`.
- Code and external agents run in a sandbox with their own limits.
- Outgoing requests of the application go through a check that refuses private and metadata addresses.

### Performance
- Runs and the board update through events instead of polling.

### Update notes
- This is the first version: there is nothing to migrate. Later entries name the steps of an update here.
