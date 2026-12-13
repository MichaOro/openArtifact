# ADR-172: A mock carries the text files of its node

**Status:** Accepted (by the owner's request of 2026-12-10)  
**Date:** 2026-12-10  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-087](087-mock-data-for-the-dry-run.md) (a mock was output, data and reason only), [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md) (the files of a node)  
**Amended by:** —  
**Implemented in:** `graph/mock.py` (`files`), `engine/dry_run.py` (`mocked`), `engine/agent_prompt_files.py` (`prompt_files_of`), `api/graphs.py` (`last-result`), `static/js/editor/mock-panel.js`, `mock-model.js`  
**Affected chapters:** handbook page *Dry run*

## 1. Context

A node hands over more than output and data: a Code node, an Edit Fields node, a Workbench node and an agent leave text files that a later node reads as `${node:ID.file:PATH}` (ADR-118, ADR-119), and an agent leaves its prompts as `system_prompt.md` and `user_prompt.md` (ADR-139). A mock stood in for the result but not for the files. A later node that read a file of a mocked node failed in the dry run ("returned no file ..."), so the flow and the mapping behind a mocked agent could not be tested; the only way was to switch the mock off and pay for a real run.

## 2. Decision

A mock has a fifth field, `files`: a list of `{path, content}`, with the rules of the files a node returns (ADR-118: a relative path in the node's folder, no duplicate, text only). They are at most 256 KiB together (apart from the 64 KiB of output, reason and data) and, like all of the mock, hold no secret. A dry run takes them into the carrier of the execution as the node's files, so `${node:ID.file:PATH}` reads them; the step lists them (path, size, checksum) and never shows the text. The list in `data.files` is the list of the files the mock carries, not a copy a run left in the data.

An agent whose mocked answer is longer than the run context keeps also has the file `output.md`, as in a real run (ADR-142).

**What the last run gives.** The files of a run are gone when its execution ends (ADR-119), so *Use the result of the last run* and *Keep as mock* can only take the files that outlive it: the **prompts of an agent step**, which its stored step keeps (`detail`). `last-result` returns them as `files`. The files of another node are typed or pasted in the editor. A long text of a result (a field that is `{"spilled_to_file": ..., "characters": ...}`) is such a file too: a mock taken from a run names it in its data but has not got it, so a reference to the text fails. The step of the mock says so in its note (which file, what to do); the author adds the file under *Files* or writes the text into the data.

**The editor.** The Mock tab has a section *Files*: a block for each file (path and text), *Add a file* and *Remove file*; every change is saved at once, as the rest of the tab.

No migration (the mock lives in the node's config under `_mock`), no new route; `last-result` and the node read gain a field.

## 3. Consequences

A mocked agent can feed a checking agent that reads its prompts, and a mocked Code node can feed a node that reads its files: the flow and the mapping after a mock are testable in a dry run. A mock that holds no file behaves as before. A mock taken from the last run of a non-agent node has no files, so the author adds them when a later node reads one; the message of the step names the files the node does have.
