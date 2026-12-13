# ADR-170: The tool result limit of an agent is 100000 characters unless set, has no upper limit, and nothing else cuts a result below it

**Status:** Accepted (by the owner's decision of 2026-12-09)  
**Date:** 2026-12-09  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-040](040-agent-tools.md) (the default of *Tool result limit* was 12000 characters and the step kept a result up to 16 KiB), [ADR-130](130-agent-rounds-written-while-they-run.md) (a result "is never above 16 KiB anyway")  
**Amended by:** —  
**Implemented in:** `agents/schemas.py` (`AGENT_TOOL_RESULT_DEFAULT`, `AgentConfig.tool_result_chars`), `agents/tools.py` (`Toolbox.set_result_limit`, `BYTES_PER_CHAR`), `agents/runtime.py`, `agents/loop.py`, `assistant/session.py` (`loop_settings`), `graph/nodes/agent.yaml`, `graph/node_types.py` (the message of a number with one bound), `static/js/agents/editor-page.js`, `static/js/agents/version-view.js`, `static/js/components/settings-group.js`, the dictionaries `en.json` and `de.json`  
**Affected chapters:** handbook pages *Agents and prompts* and *Agent tools and calls*, guide [agents](../../guides/agents.md), the node reference of the Agent node

## 1. Context

The agent setting *Tool result limit* (`tool_result_chars`, group *Execution limits*) says how many characters of one tool result the model reads. It was 500 to 100000 with the default 12000. The owner decided that an agent must be able to read as much as it asks for: **default 100000, no upper limit, the minimum 500 stays.** Whoever enters 1 million gets 1 million; others may lower it.

The number in the setting is only one of several places that cut a tool result, and the others were all smaller than 100000. They are, in the order a result passes them:

1. **The box of the node** (`agents/tools.py`, `Toolbox.call`, `record`): every result is cut at `TOOL_RESULT_LIMIT_BYTES` (16 KiB, UTF-8) with the note `[cut: the result is longer than 16 KiB]`, **before** the loop sees it. No setting could make the model read more than 16 KiB, however large the number was.
2. **The view for the model** (`agents/context_window.py`, `as_read` and `shape_messages`): a result is cut at `tool_result_chars` characters with the note `[cut for the model: n more characters ...]`; the results of the rounds before the last two are shortened to 1500, and the final request after a limit to 3000 and 600.
3. **The step** (`agents/loop.py`, `persist`, `call_data`): the round is handed to the store with each result as the model read it (`as_read`), `result_cut`, and `result_chars` for the length of what the box kept.
4. **The store** (`engine/agent_turns.py`, `fit`): each text of a round is cut at the step output limit of the user (`entry_chars`; at most 256 KiB characters, the same limit as the step's other texts, `engine/storage.py`, `engine/runner.py`) with the note `[truncated: n characters left out]`; the rounds of one execution together are limited to `RUN_BYTES` (8 MiB), and a round that does not fit is written with its numbers only and `omitted: "run_limit"`. The API (`tasks/service.py`, `expand`) and the trace page show what is stored; neither cuts again.

The same constants (`TOOL_RESULT_MIN`, `TOOL_RESULT_MAX`, `TOOL_RESULT_DEFAULT` = 500, 100000, 12000) were also the bounds of `max_chars` of the tools that read a card body or a file *in parts* (`api/board_tools.py`, `assistant/tools_cards.py`, `assistant/long_text.py`). That is another meaning of the numbers: a part must fit in one answer of the assistant (16 KiB, `assistant/frame.py`). The assistant also runs the turn loop (`agents/loop.py`) with settings that have no `tool_result_chars`, so it took the default of the agent.

The GitHub node's local read already shows a file up to 100,000 bytes (ADR-166, `agents/github_local.py`); with the 16 KiB cut of the box a model never saw it.

## 2. Decision

- **The agent's default is 100000 characters** (`AGENT_TOOL_RESULT_DEFAULT`), a setting that is not set means this number. **There is no upper limit** in the agent (`AgentConfig`), in the node setting (`agent.yaml`: `minimum: 500`, no `maximum`) and in the editor (the input has no `max`; the placeholder is 100000). The minimum of 500 stays everywhere.
- **The box follows the limit of the node.** The node's runtime (`run_node`) tells the toolbox the limit of the node (`Toolbox.set_result_limit`): the box keeps `characters x 4` bytes (`BYTES_PER_CHAR`: the most a character takes in UTF-8), **never less than 16 KiB**. So the cut that decides is the one for the model, in characters, with its own note; the box's cut only guards the size and says `[cut: the result is longer than n bytes]` when a result is longer than even that. A box that is not told keeps 16 KiB.
- **The assistant keeps its own limit.** `assistant/session.py` (`loop_settings`) gives the loop `tool_result_chars = 12000` explicitly, and its box is not told anything (16 KiB), so the frame of a long text (`assistant/frame.py`, `FRAME_ROOM`) stays tied to 16 KiB. The tools that read a card body in parts keep `TOOL_RESULT_MIN`, `TOOL_RESULT_MAX` and `TOOL_RESULT_DEFAULT` as before (500, 100000, 12000): the agent has its own constants.
- **What stays.** Older results are shortened to 1500 characters (`OLDER_RESULT_CHARS`), and the final request after a limit reads 3000 and 600 characters (`WRAP_UP_RESULT_CHARS`); both are a measure to keep a request answerable, not a limit of the setting, and they never exceed the limit of the node (`min(...)`). The token budget counts what the requests really used, so a large result is stopped by the budget, as before.
- **What the step stores.** A result is stored as the model read it: whole up to the limit of the node, with `result_chars` for the length the box kept, and, where it was cut for the model, the model's note and `result_cut`. The store's own cut (the user's step output limit, 256 KiB characters at most) now matters for a result longer than that: it is cut with `[truncated: n characters left out]` and `cut: true`, as every other long text of a round. The limit of 8 MiB of rounds of one execution is unchanged.
- **Old data.** An agent whose published version stores a number keeps it, also 12000. An agent that does not set it reads 100000 from now on; the version dialog and the editor say so (placeholder and *Defaults apply* text).

## 3. Consequences

- A tool that returns up to 100000 characters is read whole by default. This is more tokens per request, and every later request of the run carries the result for the last two rounds (older ones are shortened to 1500 characters). The token budget and the iteration limit are the guards; an agent that should read less sets a lower number.
- **Storage.** Every result is stored in `run_agent_turns` up to the step output limit. With the default a round with several results of 100000 characters is some 100 to 400 KB; the 8 MiB of one execution then hold about 80 such results before a later round is written with its numbers only and `omitted: "run_limit"` (the trace says so). A value of 1 million lets one result take up to 256 KiB characters in the table (the rest is cut with the note), up to 4 MB in the memory of the run while the box holds it, and the full text (not cut by the store) in the request to the model, which the model's context window may refuse; that is a request error handled as any other (`wrap_up` or failing the step). It does not crash the run, the store or the trace page: the store cuts, a page shows a result in a folded block, and the API sends what is stored. The owner accepts this cost.
- **Memory.** While the run is going the step's detail and the conversation hold the result once each, up to the limit of the box (four bytes per character of the limit). A value of 1 million may hold some 4 MB per result.
- The GitHub node's local read (100,000 bytes) and the other tools now reach the model with their own limits; the HTTP tool's *Max characters* and the search tools keep theirs.
- A node setting or an agent with a number below the minimum is still refused; the message of a number with one bound reads `must be at least 500` (it read `must be 500 to None`).
- Not decided: a limit on the memory or the table per execution beyond the existing 8 MiB; a setting for the older rounds' 1500 characters.
