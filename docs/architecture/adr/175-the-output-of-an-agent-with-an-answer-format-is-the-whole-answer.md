# ADR-175: The output of an agent with an answer format is the whole answer, and an input that arrives cut says so

**Status:** Accepted (by the owner's rule of 2026-12-11: the size of an answer must never influence the user when mapping)  
**Date:** 2026-12-11  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-146](146-a-long-text-is-handed-over-as-text.md) (what `output` shows of a text that was left in a file), [ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md) (the spilled field case)  
**Amended by:** [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) addendum 2 (a consumer the run bound cut reads the whole value from the step)  
**Implemented in:** `agents/answer_format.py` (`rendering`), `engine/long_values.py` (`whole`, `whole_text`), `agents/loop.py` (`conclude_answer`), `engine/dry_run.py` (`mocked`), `agents/render.py` (`cut_input_warnings`), `agents/runtime.py` and `engine/external_runner.py` (`prompt_warnings`); no migration, no route  
**Affected chapters:** handbook pages *The answer of an agent*, *Sizes and limits of data*, *Agents and prompts*

## 1. Context

ADR-174 made `${node:ID.output}` the whole output of a node. One case was left. An agent with an answer format reports a document; a field that does not fit the document limit (16 KiB, ADR-142) is left in a file of the node (`answer_NAME.md`, `answer_NAME.json`) and the document holds a marker `{"spilled_to_file": ..., "characters": N}`. `output` is the JSON text of the document, so `output` and `output.md` showed the marker and not the text. In the execution that led here the answer of the Gap Analysis agent had a list of 14,822 characters; the evaluator read `${node:ID.output}`, found an object where it expected a list, and rejected a correct answer three times. A second consumer, a long `body` of 16,658 characters, saw the same.

Second, a consumer that still receives a value that is cut (the run bound of ADR-174 was reached, so the reference reads the capped output with `[output truncated]`) or the marker said nothing about it: two approvals of the evaluator were given on a cut text.

## 2. Decision

**`output` and `output.md` of an agent with an answer format carry every field with its text.** `rendering(document, files)` writes a field that the document holds as a marker with the content of its file: a text as text, a list (file `answer_NAME.json`) as the list. Nothing else changes: the document, `data` (`${node:ID.data.FIELD}` still follows the spill, ADR-146, and the marker stays in the data), the files `answer_NAME.md` / `.json` and the note of the step are as before. The text is built from the document and the files before the result is recorded, so the step, the context, `${node:ID.output}`, `${node.NAME.output}` and `${node:ID.file:output.md}` all agree; the restore of ADR-174 (`_restore_whole_outputs`) reads the step and gets the text with no change of its own.

**The bounds do not change.** The step keeps the output up to its own limit (`RESULT_OUTPUT_LIMIT_CHARS`, 256 Ki characters, or the user's lower one), cut with the existing mark (ADR-084). A spilled field that makes `output` longer than that is cut there like any other long output; its file `answer_NAME.md` still holds the whole text, and so does `output.md` up to the size of a file (1 MiB, marked when cut). The whole output of a run in memory stays at the bound of ADR-174. The Code node's `context.json` is unchanged: it holds the capped 4 KiB of the output.

**A mock behaves as a run.** A mock of an agent (ADR-087, ADR-172) that was stored from such a run before this change holds the document with markers as `output` and the file as one of its files: the dry run writes the text of a held file into the output and `output.md` the same way (`whole_text`); a marker whose file the mock does not hold stays a marker, and the existing note says so.

**An input that arrives cut says so.** For every input of an agent (the internal one and an external one) that was mapped from the run, the step gets a note in `prompt_warnings` (and, so, in its note and in the detail) when the value holds the mark `[output truncated]`: `input `NAME` arrived cut at N characters`, or is the marker of a text left in a file: `input `NAME` arrived as the marker of a text left in the file PATH (N characters), not as the text`. A whole value has no note, and so does a default or an example value. The check reads the rendered value of the input, so it needs no new state; it does not stop the run (a cut text may be what the author wants) and it is not a publish check, because the size is known only at run time.

## 3. Consequences

- `${node:ID.output}` of an agent with an answer format is as long as the answer, as the answer of a free text agent already is (ADR-174). A document with a 250 KB field makes a 250 KB output in the step (cut at 256 Ki characters) and the same text once in memory beside the context. The row of the step grows by that, which is the size the step could hold before.
- Not done: the other kinds of node (a Code node's settings, a request) resolve their references the same way but have no named input; the hint is for the inputs of an agent. A mapping that puts the cut value into the middle of a longer text is found by the mark. A text that carries `[output truncated]` on its own line by itself, and not as the end of a cut output, is reported the same way.
- Alternatives weighed: a reference that reads `output` and reads the file when it finds a marker (a second place that decides, and `output` of the step would stay the marker); a note at publish time (the size is known only at run time).

**Replaced in part (2026-12-12, card #645, [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) addendum 2):** the case "a consumer that still receives a value that is cut (the run bound of ADR-174 was reached, so the reference reads the capped output ...)" is replaced: such a consumer reads the whole value from the step, or fails when it is whole nowhere; the hint `arrived cut` stays for a value that holds the mark itself. A reference never delivers a cut text or a mark as the value.
