---
id: lazy-agent
title: Catching a lazy agent
summary: How to check that an agent got its input and did real work, repeat it a few times when it did not, and stop with a clear message instead of a silent "nothing found".
order: 60
since: 0.1.0
tags: [agents, loops, guards]
---

# Catching a lazy agent

An agent can answer without having worked, and the answer looks like a checked one: "no findings", "everything is fine". This page builds a small pipeline that does not trust such an answer. It asks two questions after every run of the agent:

1. **Did the agent get its input?** An agent that never saw the text it was to read will still answer.
2. **Did the agent work?** An agent that made one request and no tool call has not looked at anything.

The pipeline repeats the agent a few times when the second answer is no, and ends with a message you can read when it never works. The example summarises a card with the help of a tool that reads issues. Every example on this page was run by a test with a **fake model** (a small server that answers from a script), and the outputs printed here are the real ones. A real model makes the same kinds of steps; only its answers differ.

Before you start you need a provider with a model (see [Agents and LLM providers](../guides/agents.md)), a tool node the agent can use (the example uses a **GitHub** node that reads issues; any tool node does), and the nodes **Repeat**, **If** and **Artifact** from the `+` menu. For the loop in detail see the [guide to execution nodes](../guides/execution-nodes.md) and the architecture record of the [Repeat node](../architecture/adr/122-repeat-rounds-the-progress-rule-and-the-limit.md).

## 1. The problem: two stories

**The input that never arrived.** An agent was to look for gaps in a long ticket (an "Epic"). A run with a model that is a pool of changing models answered "no findings", after one tool call. The ticket was never in its prompt: the agent saw a repository and nothing else, and it said what looked fitting. A stronger model, asked later, said honestly that it could not find the ticket. The cause was the prompt, not only the laziness of a model. A prompt is what the model sees. If the text is not in it, the model does not have it, and nothing tells it to stop.

**The shallow answer.** In another run the same kind of agent needed 23 iterations and 55 tool calls and ran into its time limit of 900 seconds (the former default; an agent has no time limit now unless you set one). A good run is a long one. A run with 2 iterations and one tool call, the same task, is not a smaller version of it: it is a run that looked at almost nothing and then wrote a confident answer.

Both are cheap to catch, because the step of an agent says how hard it worked. The two checks below use that.

## 2. Check 1: put the input into the prompt, and say what to do when it is not there

An agent has a **prompt**, and it has **inputs**. The prompt of an agent reads its inputs with `${input.NAME}`; the card is given to the agent in the node of the action, in the setting **Inputs**. Both parts have to be there, and the prompt has to use the input.

The agent in this example is called **Summarise**. It has one required input, `card`. Its **User prompt** is:

```text setting=prompt.user_prompt
Summarise the card between the markers in three sentences. Use the tool to read every issue it names.
If there is nothing between the markers, answer with one line that starts with "CARD MISSING:" and say what you did not receive. Do not guess.

--- CARD START ---
${input.card}
--- CARD END ---
```

The markers show the model where the text begins and ends, and make an empty text visible to it. The sentence about `CARD MISSING:` gives it a way out that is not a guess.

In the settings of the **Summarise** node of the action, the field **Inputs** gives the input its value. `${card.text}` is the whole card as one text (its number, title and body):

```text setting=agent.inputs
card = ${card.text}
```

Now the pipeline can look at the answer. Put an **If** after the agent and name it **Input arrived**. It has one condition of the type **String**. The left value is

```text setting=arrived.left
${(Summarise).output}
```

the operator is `starts with` and the right value is

```text setting=arrived.right
CARD MISSING:
```

Connect **Pass** to an **Artifact** node (operation **Add comment**) and that to the **On Fail** input of the Output node. Switch **On Fail** on in the Output node first. The comment says:

```text setting=missing.text
The agent did not get the card. Its answer: ${(Summarise).output}
```

A repetition does not help here (the same prompt would give the same answer), so the pipeline stops at once and says why. Connect **Not pass** to the next check. An If has only these two ways out: whatever does not pass leaves by **Not pass**, and a value that its type cannot read (a text under **Number**) is an error of the node, not a "no" (see section 7).

If you forget the pieces, the editor tells you when you save the node. A required input that is not mapped:

```text expected=warn-unmapped
required input 'card' is not mapped
```

An input that is mapped while the prompt does not use it (this is the story of the missing Epic: the card was mapped, the prompt never read it):

```text expected=warn-unused
Input card is mapped but no prompt uses it: the agent does not receive it
```

Both show as a warning on the node. Read them. A missing input that is mapped but empty is a different case: the agent gets empty text between the markers and, with the prompt above, answers `CARD MISSING:`.

## 3. Check 2: did the agent work?

The step of an Agent node keeps what it did in its `data`:

| Field | What it is |
|-------|------------|
| `iterations` | The number of requests to the model. A run that made one tool call and wrote its answer has 2. |
| `attempts` | The number of tries of requests (a request that was retried counts again). |
| `tools` | A list with one entry per tool node that was used: `name`, `calls` (how often the agent called it) and `errors`. The field is **missing** when the agent used no tool at all. |
| `finish_reason` | Why the last answer ended (`stop` is the normal end). |
| `usage` | The tokens used. |

The most robust check is `iterations`. It is always there, it counts every turn of the agent, and a lazy run has the lowest value. Build the check as an **If** named **Worked** with one condition of the type **Number**. The left value is:

```text setting=worked.left
${(Summarise).data.iterations}
```

the operator is `>=` and the right value is

```text setting=worked.right
3
```

The number is your choice (section 5). `3` here means: at least two rounds of tool calls and a final answer. The type **Number** reads both values as numbers (`10` is greater than `9`; it is no text comparison). Type `${` in the field and pick the node and the field from the list, or write the form above by hand: `(Summarise)` is the name of the node.

The same check on the tool calls reads like this:

```text setting=worked-calls.left
${(Summarise).data.tools.0.calls}
```

`tools` is a list and `0` is the first entry of it (the count starts at 0), so this is how often the **first** tool node was called. It works only when a tool was used (see the first error in section 7) and counts only that one tool node. `iterations` is the simpler check. Use `tools.0.calls` when you want to count calls of a specific tool.

Connect **Pass** of **Worked** to the Output node (**On Pass**). Connect **Not pass** back to the Repeat node, as the next section says.

### The Repeat node: another try, a few times

A **Repeat** node starts the branch again and again until the branch leaves it by another way or a limit is reached. Put it between the trigger and the agent:

1. Trigger to the input **Start** of the Repeat node, named **Rounds**.
2. The output **Run round** to the agent.
3. **Not pass** of **Worked** to the input **Next round** (at the bottom of the Repeat node). That ends a round and starts the next one.
4. The output **Limit reached** to an **Artifact** node (**Add comment**) and that to **On Fail** of the Output node.

Set **Most rounds** to `3`. The Repeat node does not judge anything: the If is what leaves the loop, on **Pass**.

The comment at **Limit reached** is the clear message instead of a silent "no gaps":

```text setting=limit.text
The agent did not do enough work in any round. Its last answer is not to be trusted: ${(Summarise).output}
```

Without a connection at **Limit reached** the Repeat node fails with a message of its own (section 7). With a connection it leaves by a normal exit and you decide what follows: a comment and a failure, as here, or something else.

## 4. A run, step by step

The card is `#1 Release plan` with the body `Check issues 1 and 2.` The fake model answers the first round at once, with no tool call, and does its work in the second round (two tool calls and an answer).

The first round. The step of **Summarise** shows (the model gave one answer, no tool was called, so there is no `tools`):

```json expected=round1-agent
{"finish_reason": "stop", "iterations": 1}
```

**Input arrived** says Not pass (the answer `No findings` does not start with `CARD MISSING:`). **Worked** reads the value and compares it:

```json expected=round1-worked
{"condition": false, "conditions": [{"path": "items[0]", "type": "number", "operator": ">=", "left": "1", "right": "3", "result": false, "error": null}]}
```

The condition is false, so the walk goes back to the Repeat node, which starts round 2. The step of the Repeat node carries the round number (`round` 2 in the history). In the second round the agent works:

```json expected=round2-agent
{"finish_reason": "stop", "iterations": 3, "tools": [{"name": "GitHub", "calls": 2, "errors": 0}]}
```

(The entry in `tools` also has the `node` id of the tool node.) The check:

```json expected=round2-worked
{"condition": true, "conditions": [{"path": "items[0]", "type": "number", "operator": ">=", "left": "3", "right": "3", "result": true, "error": null}]}
```

The Output node ends the run on **On Pass**. The card has no comment: nothing was wrong.

The prompt that the model received contained the card between the markers. The step of the agent keeps it (open the step, section Prompt):

```text expected=prompt-sent
Summarise the card between the markers in three sentences. Use the tool to read every issue it names.
If there is nothing between the markers, answer with one line that starts with "CARD MISSING:" and say what you did not receive. Do not guess.

--- CARD START ---
#1 Release plan

Check issues 1 and 2.
--- CARD END ---
```

When the agent works in **no** round, the Repeat node leaves by **Limit reached** after the last round. Its step says why:

```text expected=limit-reason
Repeat 'Rounds' stopped after 3 rounds (stop reason: max_rounds): the limit of 3 rounds is reached
```

and the card gets the comment:

```text expected=limit-comment
The agent did not do enough work in any round. Its last answer is not to be trusted: No findings
```

The run ends **failed**, which is what you want to see on the board: not a silent success.

## 5. When the protection helps, and when it does not

- **It catches lazy runs, not wrong answers.** An agent that calls three tools and then writes something false passes the check. The check says "it looked", never "it was right".
- **The number is your decision.** There is no right value. Run the agent a few times on a task you know, look at `iterations` of the good runs, and set the threshold a little below. A threshold that is too high repeats good runs (and costs money in every repeat); one that is too low lets lazy runs through.
- **A stronger model is the better fix; the check is the safety net.** If the same task is lazy again and again, change the model first.
- **A pool of changing models is unsuitable for analyses that have consequences.** A model name such as `free-pool` hands your request to whichever model is free, so one run is thorough and the next is shallow, with the same prompt. For a task whose answer you act on, choose a fixed model.
- **Every round costs.** A repeat runs the whole agent again. Keep **Most rounds** small (2 or 3) and the agent's own limits sensible.
- **A limit that is reached is not a failure of the agent.** With the default of the Agent node (**On limit** = `wrap_up`), an agent that reaches its time limit or its limit of iterations gets one more request without tools and writes its answer from what it found. The step then **passes** and carries a note. With **Max iterations** set to 2 for a test it reads:

```text expected=limit-note
Note: the limit of 2 iterations was reached: this answer was written without tools from what the agent had found by then and may be incomplete
```

  The note for a time limit that you set says `the time limit of 900 s was reached` (an agent has none by default) instead. Such a run has many iterations, so **Worked** lets it through. Read the note in the step (the `reason`), or set **On limit** to `fail` so the step fails with an error of its own instead.

## 6. Optional: ask for evidence

A model that has to say **what it checked** cannot say "nothing found" with an empty hand. Give the agent an **answer format** (see the [guide to agents](../guides/agents.md)) with two fields, `summary` (text) and `checked` (list), and tell the prompt to name every issue it read in `checked`. The fields become the `data` of the node, and `.length` gives the number of entries in a list. A third check then reads:

```text setting=evidence.left
${(Summarise).data.checked.length}
```

with the type **Number**, the operator `>=` and the value `1`. An agent that reports `checked` as an empty list is repeated like a lazy one:

```json expected=evidence-empty
{"condition": false, "conditions": [{"path": "items[0]", "type": "number", "operator": ">=", "left": "0", "right": "1", "result": false, "error": null}]}
```

The list is the agent's own report. It makes a lie harder, not impossible: it tells you what the agent says it did, next to the numbers of what it did.

## 7. Typical errors

### The If cannot read the value

Check by `tools.0.calls`, and the first round had no tool call:

```text expected=err-no-tools
Condition items[0]: ${(Summarise).data.tools.0.calls}: the data of node "Summarise" has no 'tools'
```

The If fails (an error of the node, not a "no"), and with **If the node fails** on **Stop the run**, the default, the run ends here. The field `tools` exists only when the agent used a tool, so the laziest run is the one that cannot be read. **Fix:** check `${(Summarise).data.iterations}` instead, or set **If the node fails** of the If to **Error output** and connect its **On Fail** to **Next round** of the Repeat node too, so that "cannot read" counts as "did not work".

### The Repeat node has no connection at "Limit reached"

```text expected=err-no-limit
Repeat 'Rounds' stopped after 3 rounds without leaving through its condition (stop reason: max_rounds): the limit of 3 rounds is reached. Connect its output 'Limit reached' to go on from here
```

The run fails, which is better than a silent end, but the message is only in the step. The check before publishing also warns about the missing connection (`loop_no_limit`). **Fix:** connect **Limit reached** as in section 3 and write the message you want on the card.

### The agent comes back with a time limit

The note of section 5: the step passed, but the answer was written without tools after a limit. **Fix:** a better prompt and a narrower task (fewer files, fewer issues per run), no **Time limit** (the default) or a higher one (the highest value is 1800) or **On limit** = `fail` if a cut-off run must not look like a good one.

### "Allow writes" is off

An agent that has to change something (create an issue, write a comment) cannot do it while the tool node has **Allow writes** off. The tool that changes something is not offered to the model, and the step says so:

```text expected=err-allow-writes
Note: Tool GitHub: create_issue not offered (it changes something and Allow writes is off)
```

The agent then writes an answer from what it could read, and it may be a confident one. **Fix:** switch **Allow writes** on in the tool node (only if the task needs it; a read-only agent is safer), or ask for a result the agent can give by reading.

### The input is mapped and the prompt does not use it

The warning is in section 2: `Input card is mapped but no prompt uses it: the agent does not receive it`. **Fix:** put `${input.card}` into the prompt, between markers.

## Where to read more

- [The Code node](code-node.md): another way to check or prepare a text between two nodes.
- [Agents and LLM providers](../guides/agents.md): inputs, the answer format, the limits of an agent.
- [Execution nodes](../guides/execution-nodes.md) and the [concepts guide](../guides/concepts.md): If, Repeat, references.
- [Guards](../guides/guards.md): a guard on the agent can step in on a run of the agent that you have not planned for.
