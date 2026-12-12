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
| The whole context 64 KiB; the card a run holds 40 KiB | `CONTEXT_LIMIT_BYTES`, `CARD_LIMIT_BYTES` | Keep: the size of a run. A card over 40 KiB is not started, with a message; a run whose card grew past it fails before its next node with the same message (never cut; ADR-064, addendum 2026-12-12). |
| `data` of a Code or Script node, 16,384 characters as JSON | `MAX_DATA_JSON_CHARS` | Keep: it is data in the context; the node returns a file for a long text (follow-up: say so in the message). |
| Comparison values of a condition, 500 | `engine/conditions.py` | Keep: a value compared, not content. |
| Result of a tool handed to a model, 16 KiB; a page of a GitHub read, 8,000 characters (continued by `offset`) | `TOOL_ANSWER_LIMIT_BYTES`, `github_read` | Keep: protects the request to the model; a part continues. |
| Prompts of an external agent, the text of a question to a person, the stored message of an assistant session | `external_runner`, `resume.ENTRY_MAX_CHARS`, `assistant/store.TEXT_MAX` | Keep: another system's limit, or a stored copy that is cut with a visible marker. |
| Cards, comments, the input of the assistant | `BODY_MAX_LENGTH` | Already the standard. |

## 3. Consequences

- The goldens of the node types and of the OpenAPI document change (the length of a text and of a prompt).
- A pipeline that reads `${node.Agent.data.field}` keeps working while the field fits the document; when a long answer makes it a file the run fails at the reference with the
  name of the file, and the author reads the file instead. Nothing passes on a marker as if it were a text.
  *Changed by [ADR-146](146-a-long-text-is-handed-over-as-text.md): the reference reads the text back from the file.*
- The Hand Over Tool takes a text of up to 100,000 characters now but still holds its document to its size; a file form for it needs the files of the tool node and is not part of this decision.
- A text of the longest kind in a stored context is not dropped silently any more: an older context never held one.
