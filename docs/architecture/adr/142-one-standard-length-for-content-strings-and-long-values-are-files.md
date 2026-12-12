# ADR-142: A content string may have the standard length, and what does not fit the run is a file

**Status:** Accepted  
**Date:** 2026-12-06  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-080](080-hand-over-tool.md) (the length of a text and of a list entry), [ADR-083](083-inputs-and-outputs-of-actions.md) (the length of a text input and output; an output that does not fit is a file), [ADR-085](085-answer-format-of-an-agent.md) (the length of a text field; a text that does not fit the document is a file)  
**Amended by:** [ADR-146](146-a-long-text-is-handed-over-as-text.md) (a reference to a text in a file gives the text), [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) (the standard length and the whole value become settings a user can raise)  
**Implemented in:** `openartifact/graph/field_schema.py` (`MAX_TEXT_CHARS`, `MAX_ITEM_CHARS`, `MAX_EXTRA_CHARS`, `document_problem`, `validate(max_bytes=None)`), `openartifact/engine/long_values.py` (`spill`, `marker`, `spilled_path`), `openartifact/agents/answer_format.py`, `openartifact/agents/loop.py` (`conclude_answer`), `openartifact/engine/agent_output.py`, `openartifact/engine/context.py` (`INPUTS_LIMIT_BYTES`, the check of a marker in `resolve`), `openartifact/engine/runner.py` (`_place_result`), `openartifact/graph/nodes/*.yaml`, `openartifact/graph/node_types.py`, `openartifact/agents/schemas.py`, `openartifact/graph/artifact_changes.py`, `tests/test_field_schema.py`, `tests/test_answer_format.py`, `tests/test_action_contract.py`, `tests/test_run_context.py`  
**Affected chapters:** [execution nodes](../../guides/execution-nodes.md), [handbook: agents and prompts](../../handbook/agents-and-prompts.md), arc42 [5.6 Execution engine internals](../arc42/05-building-block-view/05.06-execution-engine-internals.md)

## 1. Context

A run of an agent pipeline failed with `output 'system_promt': 'system_promt' is longer than 8000 characters`. Two earlier runs had failed the same way on an input.
The limit sat in the one module that checks typed values (`field_schema.py`): the answer format of an agent, the Hand Over Tool, and the
inputs and outputs of an action all read it. It was set when those fields were made, before the system had one length for content: a card text,
a comment and an input of the assistant take 100,000 characters (`BODY_MAX_LENGTH`). So a text that a person could write anywhere else failed a step
for its length, and the message was shown only in the list of executions.

What stands behind such a limit is not the length. A run keeps 64 KiB of context for everything (ADR-033), 4 KiB of the output of a node, 32 KiB of variables.
A long text must not push the results of the earlier nodes out of it.

## 2. Decision

**The standard.** A string that holds content (a text, markdown, JSON, a prompt, a script) may have up to **100,000 characters**. One constant, `BODY_MAX_LENGTH`
(`schemas_common.py`); the answer-format and typed-value limits (`MAX_TEXT_CHARS`, `MAX_ITEM_CHARS`, `MAX_EXTRA_CHARS`) and the default of the node settings of the
types `lines` and `code` are that constant. A text over it is refused with a message that names the field and the limit. The answer that a provider can write is limited by
the provider, not by this length.

**What does not fit the run is a file, never a failure for its size and never cut.** The same rule as Edit Fields (ADR-140), with one function for both places
(`engine/long_values.spill`):

- **The document.** What an agent reports through its answer format, and what an action or pipeline hands back as outputs, is held to one size for the whole document:
  16 KiB (`DEFAULT_DOCUMENT_BYTES`), the figure the Hand Over Tool already had. A document within it stays as it is. A document over it gives up its longest
  texts and lists, one by one, until the rest fits (a short text is never taken out: its marker would be longer).
- **The file.** A text becomes the file `answer_NAME.md` (answer format) or `output_NAME.md` (output of an action), a list `…​.json`, of the node: the agent node, or the action
  or pipeline node that placed it. Later nodes read it as `${node:ID.file:PATH}` or `${node:NAME.file:PATH}` (ADR-119). The names have a prefix so that a field called
  `output`, `system_prompt` or `user_prompt` never meets the files an agent node leaves anyway (`output.md`, the prompts).
- **The marker.** In the data the field holds `{"spilled_to_file": "answer_NAME.md", "characters": N}`. The step of an agent says so in its note and lists name, size and checksum of
  the file in `data.files` and `detail.files`; an action shows the same in its data. The text itself is in no step and in no context.
- **A reference tells where the text is.** `${node.NAME.data.field}` or `${node:ID.data.name}` that reaches a marker does not put the marker into a text as if it were the content:
  it fails with the name of the file and the reference that reads it. A reader who gets a value that fits reads it as before.
  *Changed by [ADR-146](146-a-long-text-is-handed-over-as-text.md): such a reference is the whole text, read back from the file by the system; `.file:` stays for files.*
- **Inputs.** The inputs a caller hands to an action or pipeline are values that cannot be dropped like the result of an older node; they are held to `INPUTS_LIMIT_BYTES` (512 KiB)
  together and are not part of the 64 KiB that the context counts, since counting them would make every older result vanish. A call over that fails and names the size.
- A file that would pass the limits of the files of an execution (ADR-119) fails the step with that reason.

**The inventory.** What was limited, and what is decided for it:

| Limit | Where | Decision |
|---|---|---|
| Text field of an answer format, 8,000 characters | `field_schema.MAX_TEXT_CHARS` | **100,000.** Over the document size it is a file. |
| Entry of a list, 500 characters; 50 entries | `MAX_ITEM_CHARS`, `MAX_LIST_ITEMS` | Entry **100,000**; the count stays (it is a count). A list over the document size is a file. |
| Description of a field 300, a choice value 60, a name 32, 30 fields, 20 choices | `field_schema` | Keep: labels and counts, not content. |
| Default of an input and value of an output, 2,000 characters; a mapped input value | `MAX_EXTRA_CHARS`, `node_types._mapping` | **100,000** (they carry prompts and references to them). |
| Text input and text output of an action or pipeline, 8,000 | `field_schema.coerce` | **100,000.** Outputs over the document size are files; inputs together at most 512 KiB. |
| Size of an answer-format document 16 KiB; of a Hand Over Tool 1 to 64 KiB | `DEFAULT_DOCUMENT_BYTES`, `max_bytes` | Keep as the bound of the document: it protects the context. The answer format leaves the long texts in files. The Hand Over Tool has no file form yet: a document over its size is still refused, with the size (follow-up). |
| Settings of the types `lines` and `code`, 20,000 (prompts of an agent node, code and queries, lists, Edit Fields rows, the text of an artifact change, GitHub comment and body, ...) | `node_types._DEFAULT_MAX_LENGTH`, `nodes/*.yaml` | **100,000.** |
| Prompts and input defaults of a stored agent, 20,000 | `agents/schemas.PROMPT_MAX_CHARS` | **100,000.** |
| The body written by an artifact change, 20,000 | `artifact_changes.MAX_BODY_CHARS` | **100,000**, as long as a card body. |
| Settings of the type `text` (one line), 2,000 and less | `node_types` | Keep: names, addresses, titles. |
| Descriptions of tools 1,000, tool parameters 5,000, secret names 2,000, tool lists and input files 10,000 | `nodes/*.yaml` | Keep: configuration, and the tool parameters go to the model with every request. |
| Output of a node in the context, 4 KiB; the file `output.md` of an agent answer | `NODE_OUTPUT_LIMIT_BYTES`, `agent_output.py` | Keep: the context. A longer answer is already a file. |
| Variables, 100 per node and 32 KiB together; Edit Fields | `MAX_VARS`, `VARS_LIMIT_BYTES` | Keep: the context. Edit Fields leaves what does not fit in a file (ADR-140). |
| The whole context 64 KiB; the card a run holds 40 KiB | `CONTEXT_LIMIT_BYTES`, `CARD_LIMIT_BYTES` | Keep: the size of a run. A card over 40 KiB is not started, with a message (never cut). *Changed by the addendum of 2026-12-12: the card is held beside the context and may be 2 MiB, so every card a user can save runs; it is read again before each node (ADR-064, addendum 2026-12-12) and a run whose card grew past 2 MiB fails before its next node with the same message.* |
| `data` of a Code or Script node, 16,384 characters as JSON | `MAX_DATA_JSON_CHARS` | Keep: it is data in the context; the node returns a file for a long text (follow-up: say so in the message). *Done 2026-12-12: the Code node fails with the message of the Script node and no longer drops the data without a word.* |
| Comparison values of a condition, 500 | `engine/conditions.py` | Keep: a value compared, not content. |
| Result of a tool handed to a model, 16 KiB; a page of a GitHub read, 8,000 characters (continued by `offset`) | `TOOL_ANSWER_LIMIT_BYTES`, `github_read` | Keep: protects the request to the model; a part continues. |
| Prompts of an external agent, the text of a question to a person, the stored message of an assistant session | `external_runner`, `resume.ENTRY_MAX_CHARS`, `assistant/store.TEXT_MAX` | Keep: another system's limit, or a stored copy that is cut with a visible marker. *Changed by the addendum of 2026-12-12: a result carried by a question or a handover is never cut (`ENTRY_MAX_CHARS` is 512 Ki characters and the new run restores the whole result from its execution), and a stored message of the assistant holds 100,000 characters.* |
| Cards, comments, the input of the assistant | `BODY_MAX_LENGTH` | Already the standard. |

## 3. Consequences

- The goldens of the node types and of the OpenAPI document change (the length of a text and of a prompt).
- A pipeline that reads `${node.Agent.data.field}` keeps working while the field fits the document; when a long answer makes it a file the run fails at the reference with the
  name of the file, and the author reads the file instead. Nothing passes on a marker as if it were a text.
  *Changed by [ADR-146](146-a-long-text-is-handed-over-as-text.md): the reference reads the text back from the file.*
- The Hand Over Tool takes a text of up to 100,000 characters now but still holds its document to its size; a file form for it needs the files of the tool node and is not part of this decision.
- A text of the longest kind in a stored context is not dropped silently any more: an older context never held one.

## Addendum (2026-12-12): the audit of every limit on a content string

**Why.** A guard handover and a resume of a question lost a result without a word: a node result carried in the resume block was cut to 20,000 characters, its `data` was dropped, and a block over 100 KiB was refused (`ENTRY_MAX_CHARS`, `TOTAL_MAX_BYTES` of `engine/resume.py`; the owner met `... 'X' is longer than ...`). The first decision above left rows "Keep" that were not what they said: a cut is a loss, however visible its marker, when the whole value is nowhere else. The audit went through every limit on a string in `openartifact/` (Python, static scripts, templates) and sorted it:

- **A: content limited below 100,000 characters, or cut or dropped.** Fixed, below.
- **B: a bounded budget that already keeps the whole value elsewhere.** Unchanged; the table says where the whole value stays reachable.
- **C: not content** (names, ids, secrets, titles, previews, logs, the limit of another system). Unchanged.

**A, what changed (each with a test that fails on the old code).**

| Limit | Was | Is |
|---|---|---|
| A result carried by a handover (ADR-110) or a question (ADR-105) | 20,000 characters per result, `data` dropped, the block refused over 100 KiB | The block names its source execution (`execution_id`) and, per entry, where the whole result is held (`held_in`); the new run restores output and data from the steps of that execution as a reference does (`_restore_whole_outputs`, [ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md)). A block holds up to 512 Ki characters an entry and 4 MiB; an entry that does not fit is carried by reference. When the source execution is deleted the block's own copy is used, and a step that misses data says so (`data_left_out`) |
| The card a run starts with (`CARD_LIMIT_BYTES`) | 40 KiB, a card over it was not started | 2 MiB, held beside the context (like the inputs): it no longer pushes node results out of the 64 KiB. The most a card can hold (100,000 characters of body, 1 MiB of artifact fields, references that multiply a field) is runnable; beyond 2 MiB it is refused with a message (a body that repeats a long field through references) |
| A text field of an artifact | 200 characters by default, 1,000 at most; 4 KiB for all values | 100,000 by default and at most; 1 MiB for all values (`artifact_fields/rules.py`). The editors take 100,000 characters in the field, in the *Set field* change and in a mapped input value |
| The value of the change *Set field* of an Artifact node | 2,000 characters | 100,000 (`artifact_changes.MAX_BODY_CHARS`); lanes, states, labels and numbers stay names |
| The body of one GitHub object (issue, pull request, release, review, comment, and what a write returns) | 8,000 characters, cut with a mark | Whole (GitHub holds 65,536 at most); a list of objects kept the cut of 8,000 and the patch of a file 4,000 *(whole too since the second pass below)* |
| A stored message of the model or of a tool in the assistant | 20,000 characters, cut with `[cut]`, and replayed cut | 100,000 |
| The result line of an Execute Command (Code) node | read from the last 8 KiB of the output; a longer line was no result, and its `data`, `vars` and `ok: false` were lost while the node passed. `data` over 16,384 characters was dropped without a word | read from the last 64 KiB; `data` over 16,384 characters fails the node with `The result of the code does not fit` (a node that fails anyway names it in its reason) |
| The first row of a SQLite or Postgres result | a row over the 48 KiB of the result was dropped: no row, only `truncated` | the first row is always kept whole (up to 1 Mi characters, 4 MiB for Postgres, a bigger one fails with a message); the byte limit cuts the rows after it |

**B, kept: the whole value stays reachable.**

| Limit | Where | The whole value stays |
|---|---|---|
| Output of a node in the context 4 KiB; the context 64 KiB (`_fit`) | `engine/context.py` | The step keeps the whole output (up to the user's step output limit, 256 Ki characters by default) and a reference reads it whole ([ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md), `FULL_OUTPUT_LIMIT_CHARS` beside the context and `_restore_whole_outputs` from the steps) |
| Data shed from the context | `keep_shed_data` | Held beside the context up to 1 Mi characters, restored from the steps |
| Variables, 32 KiB together; `data` of Code and Script, 16,384 characters | `VARS_LIMIT_BYTES`, `MAX_DATA_JSON_CHARS` | A node fails with the limit named (never cut); Edit Fields leaves a long text as a file of the node (ADR-140) and a Code or Script node returns a file |
| Inputs of one action, 512 KiB together *(8 MiB since the second pass below)* | `INPUTS_LIMIT_BYTES` | The action is not started, with a message that names the limit (never cut) |
| GitHub: `data` of a read 48 KiB, `data.content` of a file *(960 KiB, and `data.content` whole, since the second pass below)* | `DATA_LIMIT_BYTES` | The output holds the whole text of a file or a diff; a list says `truncated` and the whole object is one *Get* away |
| Get comments: 800 characters a comment, 3,500 in all (settings, at most 4,000) *(100,000 and 960 KiB since the second pass below)* | `artifact_runner.transcript` | The comments are on the card and the Comments part of an agent's input holds all of them (`comment_blocks`). The maximum of 4,000 of the two settings is below the standard length: the owner decides whether to raise it (it changes a setting and six pinned pages) |
| The tool result limit for the model, 16 KiB; a page of a read, 8,000 characters | `TOOL_RESULT_LIMIT_BYTES`, `github_read` | A tool continues by `offset`; the agent's own *Tool result limit* has no upper bound ([ADR-170](170-the-tool-result-limit-of-an-agent-is-100000-characters-and-has-no-upper-limit.md)) |
| Older results in the prompt of an agent turn (`OLDER_RESULT_CHARS`) | `agents/context_window.py` | The model reads a shortened result, the step shows what the tool returned (`agents/context_window.py`) |
| A stored output, 256 Ki characters a node and 1 Mi in all | `RESULT_OUTPUT_LIMIT_CHARS`, `RUN_OUTPUT_LIMIT_CHARS` | A budget of the history that the user can lower (`step_output_chars`); the oldest output is replaced by a visible note |
| The transcript of the rounds of an agent turn (`entry_chars`, 8 MiB in all) | `engine/agent_turns.py` | A log of what the model read, cut at the user's step output limit and said so ([ADR-170](170-the-tool-result-limit-of-an-agent-is-100000-characters-and-has-no-upper-limit.md)) |

**C, not content** (kept): names, labels, ids and titles (`NAME_MAX`, `LABEL_MAX`, `MAX_FIELD_NAME_CHARS`, `AUTHOR_MAX_LENGTH`, titles of GitHub objects 256 and names 255, the title of an assistant session); the limit of another system (a GitHub comment 65,536 characters, which a longer comment answers with a message that names it; a GitHub file 1,000,000 bytes; the prompt of an external agent 200,000); previews and logs (`OUTPUT_PREVIEW_CHARS`, `SAID_CHARS`, `EVENT_TEXT_CHARS`, `PREVIEW_CHARS`, `SHOWN_CHARS`, `HINT_LIMIT`, `REASON_MAX_CHARS`, `DETAIL_MAX_CHARS`, `ERROR_MAX`, `ARGUMENTS_MAX`); configuration lists (tool names and parameters, input files, secret names, the values compared by a condition); the transport bound `max_request_bytes` (1 MiB, below).

**Not changed, for a decision of the owner.**

- *(Decided in the second pass below: 8 MiB.)* The **request limit** of the application (`max_request_bytes`, 1 MiB by default, `413` over it) is lower than what one request may hold in content strings (a card body of 100,000 characters in UTF-8 is up to 300 KB, ten such fields are 1 MiB): it is documented in many places and pinned by tests, so it is an operator's setting and left as it is.
- A result line of the Code node that is longer than 64 KiB (data of 16,384 characters and `vars` of 32 KiB come to about 50 KiB) is still not read. The runtime image of a container runtime carries its own copy of the tail size and takes the larger one with its next build.
- *(Decided in the second pass below: raised.)* The **Get comments** maxima (see above) and the **inputs** of one action (512 KiB: thirty inputs of 100,000 characters in UTF-8 are more) are bounds that refuse with a message; raising them needs a decision about the memory of a run.
- The ledgers that name the old numbers (`docs/handbook/passing-data-limits.md` and the handbook pages of the nodes) are updated; a `data` of a Code node is still limited to 16,384 characters.

**Update (2026-12-12, card #630): `data` of a Code and a Script node.** The 16,384 characters were a content limit below the standard: a Code node that hands on a list of a few long entries (the open points of a gap analysis) failed. `MAX_DATA_JSON_CHARS` is now 1,048,576 characters (`FULL_OUTPUT_LIMIT_CHARS`, the whole output of a node), so several texts of the standard length fit; the result line of a Code node is read up to 2 MiB (`TAIL_BYTES`, also in `runtime/protocol.py`). Data that does not fit the run context is shed from it and read whole from the step (ADR-174, addendum 4), so the run context still stays small.

## Second pass (2026-12-12): the limits the audit left, checked again

**Why.** The audit above kept rows as "Keep" that still cut or refused content below the standard length, and it left two numbers to a decision of the owner. The owner's rule is binding: every string that holds content may be 100,000 characters, and a content value that is cut or dropped is a bug; a bounded in-memory budget is allowed only where the whole value stays reachable (shed from the context and read whole from the step, or a file). This pass checks every limit that is left against that rule and uses the pattern of ADR-174, addendum 4: `WHOLE_VALUE_LIMIT_BYTES` (983,040 bytes: the 1 Mi characters a run keeps whole beside its context, less 64 KiB of room) is the one bound of a value that is kept whole in `data` or in a text; the context sheds it and the step has it.

**Changed (each with a test that fails on the old code).**

| Limit | Was | Is |
|---|---|---|
| Split List, For Each, Join List: one item and a whole list (`lists.ITEM_MAX_BYTES`, `LIST_MAX_BYTES`); the settings *Longest item* and *Size limit* of Join List and For Each | 16 KiB an item, 32 KiB a list, 8 KiB and 16 KiB by default, 16 KiB and 32 KiB at most | 983,040 bytes everywhere, as default and maximum; the context keeps 32 KiB of a list (`KEPT_IN_CONTEXT_BYTES`) and a reference reads the whole list from the step. A text of 100,000 characters of any UTF-8 is joined and collected whole |
| Build Context: *Size limit* and *Longest item* | 8 KiB and 2 KiB by default, 32 KiB and 16 KiB at most | 983,040 bytes as default and maximum (token cost: the owner lowers it per node); the package of a card and a comment of 100,000 characters each is whole |
| Edit Fields: values kept as `data` (`DATA_COPY_LIMIT_BYTES`), a long field in the Mapping mode | 8 KiB; a Mapping field over the variables of the run (32 KiB) failed the node | 32 KiB (every set of variables is also data); a Mapping that does not fit the variables was first the file `json.json` of the node with **no variable**, as the JSON and Markdown modes did, and so `${var.short}` broke because another field got long. **Third pass (2026-12-12, [ADR-140](140-edit-fields-has-three-modes-and-large-content-is-a-file.md), third pass of 2026-12-12):** every field keeps its variable in every mode; a value too long for the variables is its own file of the node (`field_NAME.md`, `.json`, `text.md`) and the variable and `data.NAME` hold the standard marker, which every reader resolves to the whole value (`${var.NAME}`, `${node.NAME.data.NAME}`, conditions, agent and action inputs, the `context.json` of a Code node, a question and a handover) |
| Artifact, Get comments: *Characters per comment*, *Characters in total* (`COMMENT_CHARS`, `TRANSCRIPT_CHARS`) | 800 and 3,500 by default, 4,000 at most | 100,000 and 983,040, default and maximum; a lowered setting still cuts with a mark |
| Hand Over Tool: the document (`build_handover_tool`, `HandoverSink`) | 16 KiB by default, 64 KiB at most, with no file form: a longer text was refused | A text over the limit becomes a file of the tool's node (`answer_FIELD.md`, `.json`, ADR-146), the field holds the marker and the note of the step names the reference; a document that does not fit even so is refused with a message that says so |
| GitHub: a list (`body` 8,000, `patch` 4,000, `data` 48 KiB), `data.content` of a file, `data.diff`, the local read of a file (100,000 bytes), the commit message (1,020 characters) | cut with `…[cut]`, or the first 48 KiB, or refused | every text is whole, `data` holds 960 KiB and a list that is larger says how many items it left out (`truncated`, and a note); the local read shows a file of the copy whole (5 MiB at most, the limit of the copy); a commit message may have 100,000 characters |
| Assistant, GitHub reads (`github_get_issue`, `github_list_releases`) | the body of an issue cut at 2,000 characters, of a comment at 1,000, release notes at 4,000, with no way to the rest | the body, one comment (`comment` = 1 to 10) and the notes of a release come in parts of 8,000 characters with `offset` and `next_offset`; a list shows a preview and the length (`body_length`) |
| Postgres and SQLite node: rows kept (`RESULT_LIMIT_BYTES`) | 48 KiB | 960 KiB (data shed from the context, read whole from the step); more rows say `truncated` |
| Postgres and SQLite Tool: rows of an answer (`TOOL_ANSWER_LIMIT_BYTES`) | 15 KiB whatever the agent's *Tool result limit* was | as many rows as fit that limit (`ToolContext.result_limit`), ending at a row |
| HTTP Request Tool: *Max characters* | 500 to 16,000, a longer page cut | 500 to 100,000; a longer page comes in parts, `offset` continues where the answer says |
| Keenable Search: a page read, the answer of the tool | 12,000 characters, 15 KiB | 50,000 characters (the service's own length for a page, it says `truncated`), and the answer is as long as the *Tool result limit* of the agent lets it be |
| Tavily Search: *Result size limit* | 1 KiB to 12 KiB | 1 KiB to 400 KiB (the default 8 KiB stays: it is a choice of cost, the owner raises it to read a page whole) |
| Tool descriptions (HTTP, MCP, Execute Command, Postgres, SQLite, Hand Over, Keenable) | 1,000 characters | 100,000 (the text is a prompt) |
| The inputs of one action together (`INPUTS_LIMIT_BYTES`) | 512 KiB (one and a half texts of 100,000 characters of 4 bytes) | 8 MiB (twenty such texts); the operator moves it with `OPENARTIFACT_RUN_INPUTS_MAX_BYTES` (64 KiB to 256 MiB), the inputs live in memory as long as the run does |
| The request body of the API (`max_request_bytes`) | 1 MiB (two such texts) | 8 MiB (ten such texts of the widest UTF-8, 4 MB, with the JSON around them; JSON escaped by a client holds a quarter of that: the operator raises it up to 1 GiB). The request to the code runner (`MAX_REQUEST_BYTES`, the card, the inputs and what is put back) is 16 MiB and `CONTEXT_FILE_RESTORE_LIMIT_BYTES` 4 MiB, so a Code node reads every whole value a run keeps |
| The answer of an external coding agent (`LAST_LIMIT_BYTES`) | 4,500 bytes, cut with `result_truncated` | 1,500,000 bytes (a text of 100,000 characters, JSON-escaped, is 1.2 MB at most); the tail of the runner is 2 MiB |
| Workbench: the list of files (`LIST_MAX_BYTES`) | 32 KiB | 960 KiB, as every list |

**Kept, with the reason (each is a bounded budget whose whole value stays reachable, a limit of another system, or not content).**

| Limit | Why it stays |
|---|---|
| The variables of a run, 32 KiB together; `MAX_VARS` | A documented store that every node reads; a long value is a file in every mode of Edit Fields now, and a Code node returns a file |
| The run context (64 KiB), the output of a node in it (4 KiB), the whole outputs beside it (1 Mi characters) | The budget of the context itself; the step keeps the whole value, a reference reads it, the file context of a Code node puts it back (ADR-174). An older whole value is evicted when a run holds more than 1 Mi characters and is read from the step |
| The stored output of a step (256 Ki characters) and of an execution (1 Mi), the transcript of the rounds | Budgets of the history that the user can lower; the oldest output is replaced by a visible note |
| The answer of a provider and of an HTTP call (`http_response_limit_bytes`, 1 MiB by default), the response of an MCP server (4 MiB), the answer of a model (2 MiB) | The limit of another system and an operator's setting; the node says `truncated` or fails with a message |
| The assistant's `github_read_file` (8,000 characters a part), `list_comments` (4,000 a comment), `get_artifact` in parts | Each continues with `offset` or `get_comment` (verified by tests); the box of the assistant keeps 16 KiB |
| Texts of the screen of the assistant (`PER_TEXT` 4,000, `WIRE_TEXT` 20,000) | A preview of what is on the screen with `chars` and `truncated` and a note to read the object with its own tool. A card body and a comment continue by `offset`. See the open point below for the others |
| A single-line text setting (2,000) and the text of a condition (500) | The address of an HTTP node (2,000: a server refuses an address that long) and the template of a comparison value, which holds a reference or a short literal; a compared value that is filled in is not cut |
| The older results in the prompt of a turn (`OLDER_RESULT_CHARS`), the `said` column of the guard views (`SAID_CHARS`), the preview of an output in a list (`OUTPUT_PREVIEW_CHARS`) | Previews: the model calls the tool again, the step and the output endpoint have the whole text |
| Input files of a Code node (2 MiB), files of a node (1 MiB, 5 MiB), the files of an execution (50 MiB) | Operator settings of the file store, not content strings; a longer value is a file |
| `OA-GIT` (the changed files of a coding agent, 2,500 bytes), `shorten` of an unparsed line | The list of the first 50 file names; not content |

**Needs the owner.**

- **Build Context** now takes 960 KiB by default (a package of every comment of a card can be 250,000 tokens). It is the standard length, but a person who wants a cheap package sets *Size limit* lower per node; the default may be a smaller number if the owner prefers (a decision of cost, not of loss).
- **Mapping mode of Edit Fields** passes with a file where it failed before; a pipeline that relied on the failure now continues.
- **The whole-output budget** of a run is 1 Mi characters: a run that holds more evicts the oldest whole value from memory (it is read again from the step, a step that was shed by the user's *step output limit* has the visible note). Raising `FULL_OUTPUT_LIMIT_CHARS` costs memory for every run.
- **Open: the assistant's reads of agent prompts, guards, graph nodes and execution outputs** are framed and cut at 16 KiB with a visible note and **no way to the rest** (only card bodies, comments, GitHub files, issues and releases continue). A prompt of 100,000 characters cannot be read whole by the assistant. Paging every definition tool is a separate card.
- **A client that escapes JSON** (`json.dumps` default) sends a 4-byte character as 12 bytes: ten such texts are 12 MB and over the new default; the operator raises `OPENARTIFACT_MAX_REQUEST_BYTES` or the client sends UTF-8.

**Update (2026-12-12, card #643, [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md)):** the standard length (100,000 characters) and the whole value (`WHOLE_VALUE_LIMIT_BYTES`, 960 KiB) become the least of two settings a user can raise (`content_max_chars` up to 250,000, `value_max_kib` up to 2048 KiB), with the default of Build Context as a third; for now they are stored, frozen and checked, and the constants of this record still govern every place until the next work packages switch them. The runner's ceilings follow the largest values: the request to the code runner is 32 MiB (was 16 MiB), the tail that holds the result line 4 MiB (was 2 MiB; the application's copy is the protocol's constant now), the code of a job 250,000 characters.

**Addendum (2026-12-12, card #644, [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) addendum 1):** the whole value of this record (`WHOLE_VALUE_LIMIT_BYTES`, 960 KiB) and what follows from it (`FULL_OUTPUT_LIMIT_CHARS`, `CONTEXT_FILE_RESTORE_LIMIT_BYTES`, the `data` of a Code node) are the default of the setting *Size of a value kept whole* (960 to 2048 KiB) and every reader takes the size in effect; the run the size it froze. The default of Build Context of "Needs the owner" is now a setting of its own, *Default size of a Build Context package* (1 KiB to the size of a value, default 960 KiB): the owner chooses the cost per instance, a node still sets its own. The tables of this record keep their numbers, which are the defaults. The standard length is still the constant until card #632, WP3a.

**Addendum (2026-12-12, card #645, [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) addendum 2): the gap of the stored output is closed.**
The table *Kept* above lists "the stored output of a step (256 Ki characters) and of an execution (1 Mi)" as a budget whose whole value stays reachable,
and the whole outputs as "evicted ... and read from the step". Neither held for a whole value: a step kept 256 Ki characters of a value of 960 KiB (the
engine even cut the output before the run context recorded it, so a reference in the run read 256 Ki characters of it), and a value let go of from memory
was read as its capped text or not at all. Now the stored output of a step is the size of a value kept whole (W, 960 Ki characters by default) and of an
execution max(1 Mi, W + 64 KiB), frozen with the execution; the user's lower *Data storage* number is kept and then marked, and the Execution tab says
what it cuts. A value the run let go of from memory is put back from its step before a node reads it by reference. A mock (64 KiB, a gap this record did
not list) may hold a whole value and 64 KiB. Tests: `tests/test_size_limits_stored.py`.

