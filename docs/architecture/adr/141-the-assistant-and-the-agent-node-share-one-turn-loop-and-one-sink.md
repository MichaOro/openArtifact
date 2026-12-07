# ADR-141: The assistant and the agent node share one turn loop and one sink for their rounds

**Status:** Accepted  
**Date:** 2026-12-06  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-127](127-assistant-session-store.md) (section 4: the transcript of a session is written while the session runs, not when it has ended)  
**Amended by:** —  
**Implemented in:** steps 1 and 1b: `assistant/turn_log.py` (`SessionTurnLog`), `assistant/session.py`, `assistant/store.py`, migration 0105, `agents/loop.py` (`TurnSink`); step 2: `assistant/chat.js`, `assistant/chat-model.js`, `assistant/count-up.js`. Steps 3 to 5 are open (the loop, `TurnLog` and the node's sink are `agents/loop.py` and `engine/agent_turns.py`)  
**Affected chapters:** arc42 [5.9 The turn loop, the agent node and the assistant](../arc42/05-building-block-view/05.09-turn-loop-agent-node-and-assistant.md), [6.10 The rounds of an agent step and of an assistant session](../arc42/06-runtime-view/06.10-rounds-of-an-agent-step-and-an-assistant-session.md)

This builds on [ADR-040](040-agent-tools.md) (the turn loop), [ADR-112](112-error-kind-of-a-node-result.md) (limits and their error kinds),
[ADR-125](125-the-definition-of-the-assistant.md) (the definition of the assistant) and [ADR-130](130-agent-rounds-written-while-they-run.md) (the rounds of an agent
step, written while it works). No decision of ADR-125 or ADR-130 is changed.

## 1. Context

An agent node and the assistant ask a model, run the tools its answer calls and ask again. They already do this with **one loop**: `assistant/session.py` calls
`agents.loop.run_turns`, with the same request client (`agents/client.py`), the same toolbox type (`agents/tools.py`), the same board tools
(`agents/board_toolbox.py`) and the same reading of the limits (`agents.runtime.settings_of`). A limit that is reached, the time kept for the final answer, the note
on a call that repeats, the shortened view of the conversation and the count of tokens are therefore the same for both, and a change of the loop reaches both.

What is **not** shared, and why it matters:

- **The rounds.** A node hands every round to a sink while it works (`TurnSink`, kept by `engine/agent_turns.py` in `run_agent_turns`, ADR-130). The assistant hands none:
  it writes its messages when the loop has returned (`_record`, in the `finally` of `_supervise`). A page cannot read a running session's rounds, the tokens of a question
  are known only at its end, and a process that is killed during a run leaves the user's message and nothing else.
- **The settings.** The assistant's setting (`assistant/config.py`) has three limits of the loop with the bounds of an agent (iterations, token budget, total time) and the number of parallel
  sessions. Everything else the loop reads (request timeout, retries, temperature, maximum tokens, the length of a tool result the model reads, the repeat note, what a
  limit does) is not part of it, so the loop's defaults apply. The default total time (900 s) is the assistant's; an agent node has none. A new *behaviour* of the loop reaches the
  assistant by itself; a new *setting* of the loop does not, and nothing says whether that was meant.
- **The preparation of a run.** Resolving the provider's key, refusing a provider address without encryption, and masking the key everywhere are written twice
  (`agents/runtime.py` and the executor for a node; `assistant/session.py` for a session).
- **The events.** Both turn the loop's `signal` into bus events with a filter of their own (`engine/executors.py` `_agent_events`; `assistant/session.py` `_publish_turn`).

## 2. Considered options

- **A. The assistant as a hidden agent node of an execution.** One path, but a session would need a card, an execution, a history entry and a place in the quota,
  and `run_node` fills the user's text as a template (a `${...}` in a message would be resolved). ADR-127 section 4 rejected this for the run; the same reasons hold.
- **B. The assistant writes into `run_agent_turns`.** The table is keyed by an execution and removed with it (`ON DELETE CASCADE`), counted in the storage of executions
  and read by the guard views. A session has no execution; a made-up one would put sessions into the history, the storage numbers and the views.
- **C. One sink interface, one adapter per use (chosen).** The loop already depends on the interface only. Each use keeps its rounds where they belong; what both need
  (masking, cutting, the numbers of a round, one event) is written once or tested against one contract.
- **D. One settings class for both.** The node's settings have versions and per-node overrides (`AgentConfig`, `OVERRIDABLE`), the assistant's one instance setting does not.
  The differences are decisions of policy, not of shape, so only the *list of what the loop reads* is shared (2.5).

## 3. Decision

### 3.1 Layers

| Layer | Holds | Knows nothing of |
|-------|-------|------------------|
| **Core** (`openartifact/agents/`) | the turn loop with its limits, the final answer, the repeat note and the shortened view (`loop.py`, `context_window.py`); the request with its time limits and retries (`completion.py`, `client.py`); the toolbox (`tools.py`); the sink interface `TurnSink` and the `signal` callback | the database, the bus, executions, sessions |
| **Settings** | the bounds and defaults of the loop's settings (`agents/schemas.py`), `settings_of`, and one list that says for every setting the loop reads whether the assistant exposes it, fixes it or leaves the default | where a setting is stored |
| **Adapters** | the sink of a node (`TurnLog`, table `run_agent_turns`) and the sink of a session (messages and totals of `assistant_sessions` and `assistant_messages`); the event of a round of a node (`agent.turn`) and of a session (`assistant.turn`) | the loop's inside |
| **Specialisation** | the node: the pipeline's context, the filled prompts, the answer format, the tool nodes, hand-over, guards, `output.md`. The assistant: the allow-list, the sessions and their one-at-a-time rule, the screen context, the framing of text from others, the write budget, the confirmation of a start, the provider's limit notices, the fixed system prompt | each other |

The core imports nothing from the engine's stores or from the assistant. (Today it imports the result type `NodeResult` and the error kinds from `engine/`; they are values, not services, and stay.)

### 3.2 The sink is the seam

`TurnSink` is `async __call__(number, round)` and **never raises**. The attributes `stored` and `visit` belong to the node's adapter, not to the interface: the loop does not read them, only
`agents/runtime.py` does. A round is handed over **twice**: when the model has answered (text, tokens, the calls it asked for) and when the calls are done (their results); a round without calls is
written once. An adapter masks the round for the secrets of its use before anything is written, and cuts what it keeps at its own limits, saying so.

### 3.3 The assistant's sink

A new adapter (`assistant/turn_log.py`) keeps the rounds of a session while it runs:

- at the first write of a round it appends the assistant message (masked text, the round's total tokens, the calls by name) and adds the round's prompt and completion tokens to the totals of the session;
- at the second write it fills in the arguments and the outcome of the calls and appends one `tool` message per result, in the order of the calls;
- a round that failed (an error, no text, no call) writes no message, as today; the status and the error of the session are set when the run ends, as today.

The user's message is stored first, as today. The messages are the same ones the page reads now (`GET /api/assistant/sessions/{id}`), so the transcript of a finished session is the same as before,
with one difference: a tool result is stored as the model read it (cut at the tool result limit with its note), the same rule as for a node's rounds (ADR-130).
When the run ends, `_record` shrinks to closing the session (status, end time, error); the totals are not set again.
What a stop, the emergency stop or the end of the application cancels keeps every round written so far; a killed process keeps them too.

### 3.4 One event per round

`assistant.turn` already carries one event per request with the session, the round, its state, the tokens of the round and the total so far, and never a text or an argument. The round's prompt and completion tokens are added
to its keys, so the split of a question is known while it runs. The event is declared for the page (`browser`) when a page listens to it.

### 3.5 One list of the loop's settings

The names `settings_of` reads are listed once, each with its class for the assistant: *exposed* (a field of its setting), *fixed* (a constant of the assistant) or *default* (the loop's own). A test fails when
the loop reads a name that is not in the list, so a new setting of the loop is decided for the assistant at the moment it is made.

### 3.6 One preparation of a run

The key of the provider, the refusal of an unencrypted address and the masker are made by one function used by `run_node` and by the session run; the two callers keep their own error handling.

### 3.7 What stays apart

The guard views read `run_agent_turns` only and stay a feature of runs; the assistant has no guards. The Trace of a step and the chat of the assistant are different views of the same kind of data and stay different.
The emergency stop and the restart are owned by the engine for runs ([ADR-136](136-the-state-of-the-run-engine-has-one-owner-each.md)) and by the session run for a session; both keep their own registry and both end in a cancelled loop.

## 4. Steps

Each step runs and is tested on its own; the order is by need.

| # | Step | Size | Risk | Existing tests | Data |
|---|------|------|------|----------------|------|
| 1 | The assistant writes its rounds while it runs through `TurnSink` (3.2 to 3.4), `TurnSink` without `stored` and `visit` | medium | medium: the order of messages, a page that reads a half-finished transcript, writes to SQLite beside the tools' | the session, store and event tests keep their expectations; the shutdown and the secret tests also run against rows written live | none |
| 1b | Two nullable columns on `assistant_messages` for the prompt and completion tokens of a round | small | low | store tests | an older message has none and shows none |
| 2 | The page listens to `assistant.turn` | small | low | event contract and golden tests | none |
| 3 | One preparation of a run (3.6) | small | low | none changes | none |
| 4 | One list of the loop's settings and the test for it (3.5) | small | low | none changes | none |
| 5 | One shape for the events of a round (the common part of `agent.turn` and `assistant.turn`) | small | low | event tests | none |

## 5. Consequences

- A running session can be read round by round and counted while it works; what a stop or a crash interrupts is kept up to the last written round. This is a change of ADR-127 section 4, which said that a crash keeps only the user's message.
- The two uses keep separate stores on purpose. What they share is the loop, the interface of the sink, the numbers of a round and the list of settings, so a change in one of those is a change for both.
- Every round of a session costs one small insert and one update in SQLite, as for a node. A session runs one at a time and a round takes seconds, so the writes are noise.
- A page that reads a session while it runs sees a transcript that grows; a message that has calls but no results yet is a normal state.
- The assistant's default of 900 seconds stays as a number of its own until the list of settings (3.5) says otherwise; nothing here changes a limit.
- Not decided here: a second sink in one use (a log file, a stream), a stream instead of polling for the page, and a place for the assistant in the guards.

## Update (2026-12-06): the assistant writes its rounds while it runs (steps 1 and 1b)

Built as decided in 3.2 to 3.4. What the decision left open or what differs in detail:

- **The sink** is `SessionTurnLog` in `assistant/turn_log.py`; the node's `run_agent_turns` and its `TurnLog` are not reused (option B stays rejected). `TurnSink` is the call
  only; `stored` and `visit` moved to `StoredTurnSink` in `agents/runtime.py`, which is what `run_node` asks of the node's sink.
- **First write** of a round: the assistant message exists with the masked text, the round's tokens and the names of the calls it asked for (their arguments empty, `ok` true),
  and the prompt and completion tokens of the round are added to the totals of the session in the database (`store.add_tokens`: `tokens_in = tokens_in + n`, so no earlier read
  can lower them). A round with no text and no call writes no message but its tokens count. **Second write:** the calls are completed in place (`store.update_tool_calls`) and one
  `tool` message per result is appended in the order of the calls. A round cut off between the two keeps the results it has; a call that was asked for and never ran stays
  named with `ok` false and has no `tool` message. Each write is a transaction of its own.
- **Closing** the session (`_close`) sets status, end time and error only. `store.finish_session` takes no totals any more unless it is given some, and numbers it is given only
  raise the totals, never lower them. A message that continues a session adds to what the session already has.
- **A tool result is stored as the model read it:** the loop cuts it at its own limit (`tool_result_chars`, 12000 characters by default) with the note it got
  (`as_read`); the store's cut at 20000 characters then does not apply. A transcript therefore holds at most what the model saw, where it held up to 20000 characters before.
- **Secrets** are masked (`mask_text`) in the text, the arguments and every result before a write, as `_record` did at the end.
- **A failing write** is logged without content and ends the writing; the run goes on, and the session is closed with its status. A stop, the emergency stop and the end of the
  application cancel the loop, which hands the round it was in to the sink in its `finally` block, so the rounds are in the table before the session is closed as `stopped` or
  as `failed` ("Interrupted by restart"). A process that is killed leaves every round written until then; the next start closes the session as `failed` (`recover`).
- **Step 1b:** migration 0105 adds `prompt_tokens` and `completion_tokens` (nullable) to `assistant_messages` with `ADD COLUMN`. A message of before has none and shows none (no
  back-fill); the user's and the tool's messages have none. `GET /api/assistant/sessions/{id}` returns both on every message. `assistant.turn` carries `prompt_tokens` and
  `completion_tokens` of the round (`_TURN_KEYS`), still never a text or an argument.
- **The page** is not changed. `chat-model.js` reads a transcript that is still being written (a message whose calls have no results yet is a normal state); when a run was cut off
  and the user writes again, the calls without a result are dropped from the queue of results, so they do not take the result of a later call.
- Not changed: the settings and the loop, the order of the messages, the allow-list and the framing of text from others. Steps 2 to 5 are still open (step 2: see the next update).

## Update (2026-12-06): the page shows the tokens of a question (step 2)

- **The event reaches the browser:** `assistant.turn` is in the list of the page client (`static/js/tasks/events.js`) and flagged `browser` in the catalogue; `assistant.tool_call` and `assistant.notice` stay server-only.
  The panel (`assistant/chat.js`) takes the finished rounds of its own conversation from it. The transcript it polls stays the source: it gives the same sum, so a missed event
  (a lost connection, a page opened mid-run) costs nothing; the number shown is the higher of the two.
- **The number is the sum of a question:** all rounds since the last user message, input plus output (the cost the provider bills, including the input that every round sends again). Beside "Working" it
  is the live figure; when the run ends it moves under the last answer of the question with the same value (`item.usage` from `buildItems`), also for answers of the history. Where a
  round has no split (older rows, a provider that gave only a total) the total is shown without the tooltip "in: N out: M"; where it is 0 or unknown nothing is shown. There is no figure for all questions together.
  `GET /api/assistant/sessions/{id}` now returns `prompt_tokens` and `completion_tokens` on every message (null where there are none), as the update above said it did.
- **The climb:** `assistant/count-up.js` (pure) steps by the order of magnitude of the difference (ones to 99, tens in the hundreds, hundreds in the thousands), takes at most 800 ms, ends exactly on
  the real sum and is never above it; with `prefers-reduced-motion: reduce` the number jumps and does not pulse. The figure pulses lightly (opacity) while the question is worked on; the dots keep their own pulse.

## Update (2026-12-07): the events count only as a whole run

- **The rounds of the events are trusted only when they run unbroken from round 1** (the rounds of a question are numbered from 1 by the loop, a new question starts again at 1). With a round missing
  (a lost event, a page opened in the middle of a run) their sum is a part of the real sum and could beat the transcript for a moment, so the number comes from the transcript then. This corrects the
  sentence above that a missed event costs nothing: it costs at most the delay of the next read. Otherwise the number is still the higher of the two.
- **A round that finishes before the id of a new conversation is known** (the answer to the first question has not arrived) is kept by the panel and counted as soon as the id is known, so that this case loses no event.
