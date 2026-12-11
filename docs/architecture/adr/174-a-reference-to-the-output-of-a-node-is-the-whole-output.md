# ADR-174: A reference to the output of a node is the whole output

**Status:** Accepted (by the owner's decision of 2026-12-11)  
**Date:** 2026-12-11  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-033](033-run-context.md) (what a reference to `output` reads), [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md) (the file `output.md` of an agent, addendum 1)  
**Amended by:** [ADR-175](175-the-output-of-an-agent-with-an-answer-format-is-the-whole-answer.md) (a field of an answer format that was left in a file is part of the output)  
**Implemented in:** `engine/context.py` (`RunContext.keep_whole`, `whole_output`, `copy`, `cap_restored`, `resolve`, `RunView.file_text`, `FULL_OUTPUT_LIMIT_CHARS`), `engine/runner.py` (`_restore_whole_outputs`, the guard's copy of the context), `engine/resume.py` (`_trim`, `_put`), `agents/loop.py` (the note about 4 KiB is gone), `engine/agent_output.py` (the note of the file); no migration, no route  
**Affected chapters:** handbook pages *Sizes and limits of data*, *Variables and references*, *The context in expressions*, *The answer of an agent*, *Agents and prompts*, *The Code node*, guide *Execution nodes*

## 1. Context

The run context keeps at most 4 KiB of the output of a node (`NODE_OUTPUT_LIMIT_BYTES`, ADR-033), because the whole context is stored with the execution after every step and is at most 64 KiB. A reference `${node:ID.output}` was resolved from that stored context, so it gave the first 4 KiB and the mark `[output truncated]`. The step of the node kept the whole output (up to 256 Ki characters), and an agent's answer over 4 KiB was also left as the file `output.md` (ADR-119, addendum 1), so a user had to know the size of an answer in advance and choose between `.output` and `.file:output.md`.

In the execution that led to this decision an agent wrote an answer of 14,172 characters. The agent after it, an evaluator, read it through `${node:ID.output}`, saw the answer cut in the middle of its first list, judged it incomplete three rounds in a row, and the loop guard stopped the run. No later round could have passed.

The owner's decision: the size of an answer must not influence the user, neither when mapping nor in the process; the technical side stays as small as possible; the file stays as an optional hint and handover to the Workbench, but nobody has to switch between `.output` and `.file:` by size.

## 2. Decision

**A reference to `.output` is the whole output of the node** (`${node:ID.output}`, `${node.NAME.output}`, `${(Node name).output}`), as far as the step holds it: the stored output of a step is still cut at its own limit (256 Ki characters, or the user's lower one), visibly, with the mark of ADR-084. Everything that renders a reference reads it the same way: the inputs of an agent, the condition of an If or a Switch, a Code node's settings, an Edit Fields value, the fields of an Artifact node, a request of an HTTP node.

**The context that is stored stays small.** `RunContext` keeps the capped output in its entry (as before: `truncated`, the mark, the shrinking at `CONTEXT_LIMIT_BYTES`), and keeps the whole text **beside** the context, in memory: a dictionary by the key of the node, valid only as long as the entry it belongs to is the one the context holds. It is not part of `dumps`, not counted by `CONTEXT_LIMIT_BYTES` and never stored a second time, so the row of the execution does not grow. Nothing is read from the database at the moment a reference is resolved; the resolver stays synchronous and one place (`resolve`) decides for every kind of node.

**The contract of the Code node is unchanged.** The file `context.json` that a Code node reads is the stored context: `nodes[KEY].output` is the capped text, with `truncated` and the mark. A script that needs the whole output of a node takes it through a reference in its settings (an input file, or the data of an earlier node), not through the context file.

**The bound in memory.** All whole outputs of a run together are at most `FULL_OUTPUT_LIMIT_CHARS` (1 Mi characters, the bound of the stored outputs of an execution, ADR-084). Beyond it the oldest are let go and a reference to such a node reads the capped output with its mark, as the stored step of the oldest node is replaced by a note in the same case. A node that ran again, or fell out of the context, takes its whole output with it.

**When the context is read back from its stored text** the capped output is all it has, so the engine puts the whole outputs back:

- a run that goes on after a wait for the quota reads the stored context and fills the whole output of every node marked `truncated` from the latest step of that node in the same execution (`_restore_whole_outputs`); a step whose output the run already let go leaves the capped text;
- a guard's action works on a copy of the context (`RunContext.copy`) that carries the whole outputs;
- a question to a person carries the earlier results that later nodes refer to (ADR-105, `engine/resume.py`): it now carries the **whole** output of such a result, the new run holds it capped in its context and whole beside it. A carried result that is larger than `ENTRY_MAX_CHARS` loses its data and the end of its output as before, and its text now ends with the mark `[output truncated]`, so the cut is not silent.

**The file `output.md` is an optional handover.** An agent that passed and answered with more than 4 KiB still leaves the file `output.md`, shown in its step with name, size and checksum, to hand over to the Workbench (a Workbench node's content, a Code node's input files). A reference `${node:ID.file:output.md}` to an agent that passed works for **every** answer, whatever its length: where no stored file is left it is the output of the node. So a mapping does not depend on the size in either form. The note of the step says "the answer is also the file `output.md` of this node, to hand over as ..."; the note "the answer is longer than the 4 KiB the run context keeps: later nodes read its beginning" is gone because it is no longer true. The file of an agent that did not pass does not exist, and the reference says so.

**The rendered text is not cut.** The rule of card #209 stays: the fields of an artifact that are resolved through one another make a text of at most 64 KiB, and more is an error. A reference to the output of a node is not part of that rule (a long report is the point of this decision); a request or a setting that cannot take a long text refuses it with its own limit, as before.

## 3. Consequences

- A mapping never depends on whether an answer is below or above 4 KiB. The case above passes.
- The row of the execution and the 64 KiB of the context are not affected. The memory of a run grows by at most 1 Mi characters of text beside its context; a single reference of a very long output (up to 256 Ki characters) is rendered into one text, and a model or a request that cannot take it fails with its own, visible reason.
- A run that is stopped by a restart is not continued from a stored context (it ends as "Interrupted by restart"), so the places listed above are all places where a context is read back.
- Not done: the node *Build Context* still shows the capped output of the nodes it is asked for (it has its own size limit and mark); the context file of a Code node is not changed; the limit of 20,000 characters per carried result of a question (ADR-105) is not raised, so an answer of a node before a question that is larger than that is cut with the mark in the new run.
- Alternatives weighed: raising `NODE_OUTPUT_LIMIT_BYTES` (moves the cliff, grows the stored row of every step); the whole output in the stored entry (the row grows by up to 256 Ki characters for every node, and the 64 KiB limit has to drop the very text a reference wants); reading the stored step when a reference is resolved (an asynchronous read inside every renderer, a different answer for a guard's copy and for a run without an execution, and the stored outputs of old steps are replaced by a note when the execution passes its limit).

## 4. Addendum: the data a context sheds (card #591)

The limit of 64 KiB made the context shed more than the output: after the outputs, the **data** of the oldest nodes goes (`_fit`). A node that read its own result of the round before (`previous_body = ${node:ITS_ID.data.body}` in a pipeline that returns to the action) found `node "X" has no data` in the second round, only because the run had grown, which is the same kind of dependence on size as the 4 KiB cliff. The context now keeps what it sheds (the output and the data) beside itself, in memory and within the same bound of `FULL_OUTPUT_LIMIT_CHARS` that it already uses for whole outputs, and a reference reads it (`RunContext.whole_data`). The stored context stays as small as before. A node that the limit drops altogether is still gone ("has not run yet"); a context read back from its stored text (a guard's copy keeps it) has the shed data only if it was copied from the live one.

## 5. Addendum: the rule is kept by a test (card #629)

The rule behind sections 2 and 4 is one sentence: **what a reference reads is the value the node produced, never what a size limit left of it.** It is written in the module text of `engine/context.py` and kept by `tests/test_reference_size_independence.py`:

- a matrix of every form of reference (`.output` by id, by name and by label, `.data.FIELD`, `.data.FIELD.INDEX`, `.data.FIELD.length`, `.file:PATH`, `.file:output.md` of an agent, a node that reads its own result of the round before) against every size situation (an output over 4 KiB and over 256 KiB, a context over 64 KiB that sheds the output and then the data, an answer field above the document limit left in a file, several rounds of the same node, a guard's copy of the context). Every cell expects the value the node produced; the files are loaded the way the engine loads them for a node's settings;
- a test that lists every reader of `["data"]`, `["output"]`, `.get("data")` and `.get("output")` in `engine/` and `agents/` and classifies it (an accessor of the context, a reader that goes through `whole_output` / `whole_data`, the restore of a stored context, a reader that reads the stored text on purpose, a dictionary that is not a context entry). A new reader fails the test until it is added with its class, so it has to say how it avoids the size dependence;
- a context that is read back from its stored text is restored from the steps of the execution: besides the whole output (section 2) the engine now puts back the **data** that the stored context shed (`_restore_whole_outputs`, `RunContext.keep_shed_data`), so the run that goes on after a wait for the quota reads `.data.FIELD` as the run that did not wait.

The matrix found readers other than the resolver that still read the entry of the context directly, and they now read what a reference reads: the visit counter of the Artifact and the Card node (`RunContext.data_of`; it looked the entry up by the id of the node in a dictionary that holds the keys of the names, so it never found an earlier visit in a real run), the handed-over document and the nodes source of Build Context (`whole_data`, `whole_output`; section 3 said the latter stayed capped, it now reads the whole output and cuts it at its own item limit with its own mark), the hint for a Workbench Read and the dry-run marker in a reference error (`whole_data`), and the carrying of a question (`engine/resume.py` carries the data a context shed).

What stays size-dependent, by decision and listed in the test: the carried result of a question over `ENTRY_MAX_CHARS` loses its data (section 3, ADR-105), a spilled text is read from a file of the execution and the files end with it, so a reference to it after a question fails with the name of the file, and the context file of a Code node is the stored context (section 2).
