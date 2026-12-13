# ADR-139: The prompts of an agent step are files of its node

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) (addendum 2: the step bound of a prompt file is the size of a value kept whole, 960 Ki characters by default, instead of 256 Ki)  
**Implemented in:** `openartifact/engine/agent_prompt_files.py`, `openartifact/engine/run_files.py` (`paths_read`), `openartifact/engine/runner.py` (`_keep_files`), `openartifact/graph/nodes/agent.yaml` (`result_files`), `openartifact/static/js/editor/reference-completion.js`, `tests/test_agent_prompt_files.py`  
**Affected chapters:** [handbook: agents and prompts](../../handbook/agents-and-prompts.md), [agents guide](../../guides/agents.md)

This builds on the files of an execution ([ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md)) and on the result
contract ([ADR-072](072-result-contract.md)). Neither ADR is changed.

## 1. Context

A node after an agent could read its answer, its model and its tokens, but not the prompts the agent was given. A checking agent needs
both: "this is the output of agent X, this was its prompt; did it work by its rules?". The step already stores the prompts as they
were sent (after the references were filled in, secrets masked): `detail["system_prompt"]` and `detail["user_prompt"]`. The question is
how a later node reads them.

## 2. Options and measurements

**A. Two keys in the `data` of the node** (`${node.NAME.data.user_prompt}`). Measured with a user prompt of 100 000 characters (the
input of the agent holds the card's text; the prompt of a card can be that long):

- The step grows by about 100 000 bytes: `detail` is 201 692 bytes (the prompt is in `user_prompt` and again in the value of its
  input), `data` is 208 bytes today and 100 278 with the key.
- The run context holds at most 64 KiB (ADR-033). The newest result is never dropped, so the context was 100 569 bytes while the
  agent was the newest node; when the next node was recorded, the context had to shrink and the **whole `data` of the agent** was
  dropped (`model`, `usage` and `iterations` with it). A later node then failed with "node has no data". A prompt of about 40 KiB
  already pushes the outputs of other nodes out of the context.
- The `data` column of a step is not counted by the limit *Limit for the data of all executions* (`storage_run_data_mib` counts
  output, detail and context). The copy would have been stored and never measured.
- Tests that compare the whole `data` of an agent step would have changed.

**B. Read the keys from the stored `detail` when a reference is resolved.** The resolver works on the run context and knows nothing of
the database. The context is also rebuilt from text after a wait for an approval or an answer and for the copy a guard's action gets, so
a side table in memory would be lost there. This needs a prefetch before each node and a re-read at every resume: a large change in
the engine for one feature.

**C. Files of the node.** An agent already leaves a file (`output.md`, only for an answer longer than the run context keeps). Files live
in the carrier of the execution, outside the 64 KiB of the context; a reference to a file, the manifest list `result_files` that the
editor offers, the check of references, the marking of a file read by an agent as data, and the removal with the execution all exist.

## 3. Decision

Option C.

1. **Two files**, `system_prompt.md` and `user_prompt.md`, read as `${node:NAME.file:system_prompt.md}` and
   `${node:NAME.file:user_prompt.md}` (the editor shows the node's name). Both are in `result_files` of the Agent manifest, so the editor
   offers them and the check of references accepts exactly these names (any other name is still an error that names the files).
2. **The text is what the step stored**: filled in and masked as the rest of the detail, then cut at the user's *step output* limit with
   the same note as every long text of the detail (`[truncated: n characters left out]`).
3. **A file is made only when a setting of another node refers to it** (`run_files.paths_read`, looked up once per execution). A step
   nobody reads keeps its data and its reason, and puts nothing into the carrier. When a file is made, the step lists its name, size and
   checksum in `data["files"]` and `detail["files"]` after the file of the answer, never the text.
4. **No file for what is not there**: a node without a system prompt makes no `system_prompt.md`; the reference fails with the names of the
   files the node did return. A node that did not pass makes no files (ADR-119).
5. **Only the internal runtime.** Claude Code and OpenCode leave none of these files.
6. **Content from outside.** The user prompt carries the text of the card. A file read by an agent is put between the two lines that say
   it is data and not instructions (`mark_files`, ADR-119); the entries of an agent's files in the reference menu carry the same
   hint as the lists of outside kinds (`OUTSIDE_KINDS`, one flag, one hint line).
7. **A node that runs again replaces its files** (the carrier keeps one set per node), so a loop does not grow them.

## 4. Consequences

- The run context, the `data` of agent steps and the existing tests of their data do not change.
- The files are stored in `run_files` (compressed) until the execution ends. That table is not counted by `storage_run_data_mib` (it
  holds files of running executions only) and is removed with the execution, at its end and by the sweep at start.
- A checking agent reads a prompt through an input of its own, a Code node through its Input files and may cut a section out of the
  text; the application needs nothing more for that (handbook: *An agent checks another agent*).
- The size of one file is the step output limit (256 KiB characters at most). It never exceeds the 1 MiB a file may have except for
  text made only of four-byte characters; the carrier's limit per execution applies as for any file.
- A file is not made for a step that failed or for a dry run that did not run the agent.
