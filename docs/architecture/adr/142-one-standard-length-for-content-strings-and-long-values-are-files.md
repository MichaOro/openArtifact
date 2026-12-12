# ADR-142: A content string may have the standard length, and what does not fit the run is a file

**Status:** Accepted  
**Date:** 2026-12-06  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-080](080-hand-over-tool.md) (the length of a text and of a list entry), [ADR-083](083-inputs-and-outputs-of-actions.md) (the length of a text input and output; an output that does not fit is a file), [ADR-085](085-answer-format-of-an-agent.md) (the length of a text field; a text that does not fit the document is a file)  
**Amended by:** [ADR-146](146-a-long-text-is-handed-over-as-text.md) (a reference to a text in a file gives the text)  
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
| The body of one GitHub object (issue, pull request, release, review, comment, and what a write returns) | 8,000 characters, cut with a mark | Whole (GitHub holds 65,536 at most); a list of objects keeps the cut of 8,000 and the patch of a file 4,000 (a list is a survey, the whole text is one *Get* away) |
| A stored message of the model or of a tool in the assistant | 20,000 characters, cut with `[cut]`, and replayed cut | 100,000 |
| The result line of an Execute Command (Code) node | read from the last 8 KiB of the output; a longer line was no result, and its `data`, `vars` and `ok: false` were lost while the node passed. `data` over 16,384 characters was dropped without a word | read from the last 64 KiB; `data` over 16,384 characters fails the node with `The result of the code does not fit` (a node that fails anyway names it in its reason) |
| The first row of a SQLite or Postgres result | a row over the 48 KiB of the result was dropped: no row, only `truncated` | the first row is always kept whole (up to 1 Mi characters, 4 MiB for Postgres, a bigger one fails with a message); the byte limit cuts the rows after it |

**B, kept: the whole value stays reachable.**

| Limit | Where | The whole value stays |
|---|---|---|
| Output of a node in the context 4 KiB; the context 64 KiB (`_fit`) | `engine/context.py` | The step keeps the whole output (up to the user's step output limit, 256 Ki characters by default) and a reference reads it whole ([ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md), `FULL_OUTPUT_LIMIT_CHARS` beside the context and `_restore_whole_outputs` from the steps) |
| Data shed from the context | `keep_shed_data` | Held beside the context up to 1 Mi characters, restored from the steps |
| Variables, 32 KiB together; `data` of Code and Script, 16,384 characters | `VARS_LIMIT_BYTES`, `MAX_DATA_JSON_CHARS` | A node fails with the limit named (never cut); Edit Fields leaves a long text as a file of the node (ADR-140) and a Code or Script node returns a file |
| Inputs of one action, 512 KiB together | `INPUTS_LIMIT_BYTES` | The action is not started, with a message that names the limit (never cut) |
| GitHub: `data` of a read 48 KiB, `data.content` of a file | `DATA_LIMIT_BYTES` | The output holds the whole text of a file or a diff; a list says `truncated` and the whole object is one *Get* away |
| Get comments: 800 characters a comment, 3,500 in all (settings, at most 4,000) | `artifact_runner.transcript` | The comments are on the card and the Comments part of an agent's input holds all of them (`comment_blocks`). The maximum of 4,000 of the two settings is below the standard length: the owner decides whether to raise it (it changes a setting and six pinned pages) |
| The tool result limit for the model, 16 KiB; a page of a read, 8,000 characters | `TOOL_RESULT_LIMIT_BYTES`, `github_read` | A tool continues by `offset`; the agent's own *Tool result limit* has no upper bound ([ADR-170](170-the-tool-result-limit-of-an-agent-is-100000-characters-and-has-no-upper-limit.md)) |
| Older results in the prompt of an agent turn (`OLDER_RESULT_CHARS`) | `agents/context_window.py` | The model reads a shortened result, the step shows what the tool returned (`agents/context_window.py`) |
| A stored output, 256 Ki characters a node and 1 Mi in all | `RESULT_OUTPUT_LIMIT_CHARS`, `RUN_OUTPUT_LIMIT_CHARS` | A budget of the history that the user can lower (`step_output_chars`); the oldest output is replaced by a visible note |
| The transcript of the rounds of an agent turn (`entry_chars`, 8 MiB in all) | `engine/agent_turns.py` | A log of what the model read, cut at the user's step output limit and said so ([ADR-170](170-the-tool-result-limit-of-an-agent-is-100000-characters-and-has-no-upper-limit.md)) |

**C, not content** (kept): names, labels, ids and titles (`NAME_MAX`, `LABEL_MAX`, `MAX_FIELD_NAME_CHARS`, `AUTHOR_MAX_LENGTH`, titles of GitHub objects 256 and names 255, the title of an assistant session); the limit of another system (a GitHub comment 65,536 characters, which a longer comment answers with a message that names it; a GitHub file 1,000,000 bytes; the prompt of an external agent 200,000); previews and logs (`OUTPUT_PREVIEW_CHARS`, `SAID_CHARS`, `EVENT_TEXT_CHARS`, `PREVIEW_CHARS`, `SHOWN_CHARS`, `HINT_LIMIT`, `REASON_MAX_CHARS`, `DETAIL_MAX_CHARS`, `ERROR_MAX`, `ARGUMENTS_MAX`); configuration lists (tool names and parameters, input files, secret names, the values compared by a condition); the transport bound `max_request_bytes` (1 MiB, below).

**Not changed, for a decision of the owner.**

- The **request limit** of the application (`max_request_bytes`, 1 MiB by default, `413` over it) is lower than what one request may hold in content strings (a card body of 100,000 characters in UTF-8 is up to 300 KB, ten such fields are 1 MiB): it is documented in many places and pinned by tests, so it is an operator's setting and left as it is.
- A result line of the Code node that is longer than 64 KiB (data of 16,384 characters and `vars` of 32 KiB come to about 50 KiB) is still not read. The runtime image of a container runtime carries its own copy of the tail size and takes the larger one with its next build.
- The **Get comments** maxima (see above) and the **inputs** of one action (512 KiB: thirty inputs of 100,000 characters in UTF-8 are more) are bounds that refuse with a message; raising them needs a decision about the memory of a run.
- The ledgers that name the old numbers (`docs/handbook/passing-data-limits.md` and the handbook pages of the nodes) are updated; a `data` of a Code node is still limited to 16,384 characters.

**Update (2026-12-12, card #630): `data` of a Code and a Script node.** The 16,384 characters were a content limit below the standard: a Code node that hands on a list of a few long entries (the open points of a gap analysis) failed. `MAX_DATA_JSON_CHARS` is now 1,048,576 characters (`FULL_OUTPUT_LIMIT_CHARS`, the whole output of a node), so several texts of the standard length fit; the result line of a Code node is read up to 2 MiB (`TAIL_BYTES`, also in `runtime/protocol.py`). Data that does not fit the run context is shed from it and read whole from the step (ADR-174, addendum 4), so the run context still stays small.
