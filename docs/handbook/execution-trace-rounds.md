---
id: execution-trace-rounds
title: The rounds of an agent in the trace
summary: The register Trace of the flow page, which shows the rounds of an Agent node newest first, what each line of a round is, the estimated split of a request, the live pill, search and filter, and the limits of what is kept.
order: 1820
since: 0.1.0
tags: [trace, rounds, agent, tool calls, tokens, prompt estimated, live, search, filter]
---

# The rounds of an agent in the trace

An Agent node does not make one request: it asks its model, runs the tools the model asked for, asks again, and so on until the model answers ([The loop of an agent](agents-loop.md)). The register **Trace** (its title is **Execution Trace**) shows that loop round by round. It is the one place where you see what the agent really did. [What the execution shows of an agent](agents-run.md) lists what the finished step holds; this page is about reading the trace itself.

## Where it is

Open the flow of the execution ([The page of one execution](executions-detail.md)) and select an Agent node. The panel then has a third register, **Trace**; for any other kind of node it is hidden. While the agent works, the rounds appear as they happen. After the step ended, the trace is read from the step.

## The header

| Part | What it shows |
|------|---------------|
| **Live** | A pill while the agent works, and a switch: pressing it pauses the trace, pressing it again goes back to Live. See *Live and Paused* below. |
| The numbers | `3 rounds · 5 calls · 1 failed · 1,234 tokens · cached 80 (40%) · 12 s`: the rounds, the tool calls, how many calls failed (only if any did), the tokens, the cached tokens of the provider with their share (only if the provider told), and the time. |
| **Prompts** | The **System prompt** and the **User prompt** as they were sent, folded, once at the top. |
| Search | A field `Search…` (`Search the rounds (tools, errors)`): a round stays when its text, a tool name, a node name, an error, an argument or a result contains it. |
| Filter | `Which rounds`: **All events**, **Only errors** (a round or a call failed) or **Only tool calls**. |

## Live and Paused

While the agent works, the trace is **Live**: every round appears at the top as it happens. The hover text of the pill is `Live: new rounds appear at the top as they happen. Click to pause.`

The trace **pauses** when you press the pill, and on its own as soon as you do something in it: scroll the panel, open or close a round, open the **Arguments** or **Result** of a call or the **Prompts**, type in the search, change the filter or press **Show more rounds**. Paused, the trace stays exactly as it was: no new rounds, nothing moves, `Round N` does not count on, and what you opened, searched or filtered stays as you left it. Only the trace of the selected agent node pauses; the canvas, the states of the nodes and the rest of the page go on.

The pill counts what came since: `Paused · 3 new rounds`. Its hover text is `Paused: the trace stays as it is. Click to go back to Live and see the newest round.` Scrolling back to the top does not go back to Live; only pressing the pill does. Then the trace reads the stored rounds again, so nothing that came during the pause is missing, and shows the newest round at the top.

If the agent ends while the trace is paused, the trace stays as it is and the pill says `Finished · resume to see the end`; pressing it shows the finished trace. A pause belongs to one agent node: another node keeps its own, and selecting another node and coming back shows the paused trace again. Showing another pass of the node ends the pause.

## The rounds

The rounds are listed **newest first**: the latest three are shown, **Show more rounds** adds twenty at a time, and the **first round** stays at the bottom as an anchor because it holds the request. A round is a folded row; the one that works and one that failed are open by default. The row says `Round 2` (or `Final answer (REASON)` when a limit made the agent answer without tools, see [The loop of an agent](agents-loop.md)), the first three tools it called (`+2` for more), and at the right `asking the model…`, `request failed` or `1,234 tokens` and the time when it was a second or more.

Inside a round the lines are, in this order:

1. **Model request**, with the time of day and a second line: the model, the tokens of this request and `cached N` when the provider said so. If a request needed several tries, a line each: `Try 1 · HTTP 429 · ERROR · 2 s`. Before the answer comes it says `Waiting for the model's answer…`.
2. The text the model wrote, as plain text.
3. `request failed: REASON` when the request failed.
4. For every tool call a line with a mark, the name of the tool (`get_artifact ×3` for identical calls after one another) and under it the tool node and the time. Folded blocks **Arguments** and **Result** hold what was sent and what came back, as data, never rendered; a result that was cut says `cut`. A call that came back says `Result returned to the agent`.
5. When the agent made the same call again and again, the line the system added for the model: `Note of the system to the model: this exact call was made 3 times in this run; the result has not changed.`
6. **Final answer** when the round ended the run of the agent with no call.

## The request line: Prompt, estimated

Every request sends the whole conversation again, so it grows round by round. Under **Model request** the line `Prompt, estimated: fixed ~1,200 · tools ~800 · history ~300 · results ~2,500 (1 cut)` splits the prompt of that request:

| Part | What it counts |
|------|----------------|
| `fixed` | The system prompt and the first user message: the same in every request. |
| `tools` | The descriptions of the tools offered to the model. |
| `history` | What the model and the loop said since: answers, calls, notes. |
| `results` | What the tools returned, as the model read it; `(N cut)` says how many of them were cut or shortened. |

These are **estimates** from the messages that were sent (about four characters make a token), marked `~`, next to the numbers the provider reported. They hold only numbers, never a text of the conversation. Use them to see what grows: a `results` that doubles every round is the cost of a tool that returns too much.

## What is kept and what is cut

- Every round is written when it is made, so a stop or a restart in the middle loses nothing that was made.
- Texts are **masked** for the secrets of the node before they are written: a secret value shows as `***` ([What the trace keeps and hides](execution-trace-limits.md)).
- Every entry (the text of the model, an argument, a result, a prompt) is cut at the longest stored output of a step (960 Ki characters by default, the size of a value kept whole, or your lower limit); the text then ends in `[truncated: N characters left out]`.
- All rounds of one execution together keep at most **8 MiB**. A round that does not fit any more is kept with its numbers only (tokens, times, names, errors) and says `The text and the calls of this round were not kept: the limit for the rounds of this execution was reached`.

## Messages

| Message | Meaning |
|---------|---------|
| `Loading the rounds…` | The step is being read. |
| `The rounds could not be loaded.` | The step could not be read. Select the node again. |
| `No rounds yet. The agent has not asked the model yet.` | The agent works and has not made its first request. |
| `No rounds were recorded.` | The step has no rounds (an agent that failed before its first request). |
| `No round matches.` | The search or filter leaves nothing. |

## As data

The rounds of a working agent are `GET /api/tasks/ID/executions/EXECUTION/agent-turns?node_id=NODE&after=N` (the rounds above `N`); the finished step has them as `detail.turns` ([Reading the steps of an execution](execution-trace-steps.md)). The live events `agent.turn` and `agent.tool_call` carry names, counts, states and times, never an argument or a result.

## Related pages

- [What the execution shows of an agent](agents-run.md) and [When a request fails](llm-providers-errors.md).
- [Following a failure](execution-trace-find.md).
