# ADR-110: A guard that asks the user, and questions that no tool answers

- **Status:** Accepted
- **Date:** 2026-11-28
- **Relates to:** [ADR-060](060-guards.md) (guards, §2.5 consequences), [ADR-103](103-questions-to-the-user.md) (questions to the user),
  [ADR-105](105-yes-no-question-resumes-the-pipeline.md) (the yes/no question and the block that carries on), [ADR-040](040-agent-tools.md)
  (tools of an agent), [ADR-079](079-openartifact-mcp-tool.md) (the board tools of an agent)
- **Card:** #187

## 1. Context

A guard watches a run (ADR-060). Its consequences until now were *pause*, *abort*, *continue* and *run the guard's action*; *hand over* was declared and shown
as work in progress. The owner wants a guard that, at a limit (rounds, time, errors ...), does nothing but **ask the user whether to go on**: no action, no
logic, no agent, no MCP or API call, just a question with the history at hand. Because the run is paused meanwhile, the user can read the trace and decide.

The owner's decisions (card #187, 2026-11-28):

> "Wenn ein Guard ein Handover hat und dann einen generischen Text schreibt, der sich ergibt aus der Bedingung [...] und der User approved dies, dann wird der Lauf an
> der Stelle fortgeführt, wo der Agent gestoppt hat, mit der nächsten Node. Das kann eine Action sein, das kann auch eine Node in einer Action sein. [...] Beim
> Rejecten findet keine weitere Verarbeitung statt. Der Stopp des Agents wird dadurch im Endeffekt quittiert."

> "Mein Guard ist ein Wächter über die gesamte Laufzeit [...] dann findet genau dann die nächste Frage bzw. Kontrolle statt, wenn diese wieder dran ist, nach dem
> Approven. Das Approven sagt ja letztendlich nur: setze den Lauf fort."

> "Rückfragen an den User können nur durch den Benutzer selbst beantwortet werden. Ein MCP kann dies nicht. [...] Wenn wir MCP, entweder das Open Artifact MCP
> oder ein HTTP MCP, darf keine Fragen beantworten. Eine von einem User ausgeführte API darf Fragen beantworten. Eine HTTP Request Node, die den Endpunkt
> anspricht, darf Fragen beantworten und der User auf der Benutzeroberfläche auch. Es ist also nur für Toolcodes gesperrt."

## 2. Decision

### 2.1 The consequence

- The consequence `handover` (shown as **Ask the user**; the stored key stays `handover`) is available. It **pauses** the run as `pause` does (the run ends *stopped*, no
  new status) and writes a **yes/no question** on the card (kind `question`, author = the guard by its name, author kind `run`) with a generic text from what made the
  guard fire: `Guard "Max rounds" stopped the run at Review: round 10. Go on?` The question carries the block of ADR-105 (`kind: "after"`, see 2.2).
- It runs **no action** and keeps **no counter of its own**. The guard remains a watcher over the whole run: when it asks again is decided by its own settings (the
  trigger, the condition, the escalation steps, the cap of firings). The new run after an approval is a new run with new counters, so the guard asks again after its rule
  holds again from there (for example "round 10" counts from the approved place).
- Only one question of a guard stays open: a second stop of the same guard while its question is unanswered pauses the run without writing another one.
- A **dry run** asks nothing: the run pauses and its note and the guard's firing say it *would have asked the user*.
- Where nothing follows (a guard on the pipeline's `leave` after the last stage) there is nothing to go on with: the guard does not ask and the run ends. Inside a **called
  pipeline** a run cannot be taken up again (a start can only name the top pipeline, as in ADR-105): the guard then only pauses, and says so.

### 2.2 Where an approval goes on

The block of the question names where the run goes on, by this rule (``engine/runner.py``, ``_GuardHooks._position``):

1. A node of the action's definition has **completed**: the new run goes on **after the last completed node**, leaving by the port it left by.
2. The action has **passed** (the guard fired at the end of the action, definition or stage): the new run starts with the **next action**, or the **next stage**.
3. No node of the action completed yet (the guard fired when the action or stage was entered): the action starts **from its trigger**.
4. A node that was still **running** when the guard fired (a time-based guard) has **no result**: it cannot be skipped without losing its result, so it is stopped and **runs
   again**. The owner's "mit der nächsten Node" is met in the sense of "the next node after the last completed one".

The new run behaves as if everything before had already run: the results that later nodes refer to (and the variables) are put back, marked `restored` (the references that are
spelled out, as in ADR-105; the completed node's own result is carried too). **Approve** starts that run; **Reject** stores the answer on the card and starts nothing (the
response of the answer route has `run: null`); the stopped run stays as it is.

### 2.3 Questions are not answered by a tool

A question is answered by the person in the application, by a user's API call or by an HTTP Request **node** of a pipeline, **never by a tool of an agent**:

- The MCP tool `answer_question` is **removed** (the MCP reads the open questions with `list_open_questions` and cannot answer them); it is no longer one of the agent's board
  tools. This **reverses** the statement of ADR-103 and ADR-105 that MCP answers as its own channel.
- The requests that the engine makes for an agent's **HTTP Request Tool** and **MCP Client Tool** carry the header `X-OpenArtifact-Origin: agent-tool`, put on **after**
  everything the model's parameters could set (a header of that name from the model or the configuration is replaced). The server refuses to answer a question when the header is
  there: **403 `not_answerable_by_tool`**. An HTTP Request *node* and a user's script do not send it.

What this does not cover, honestly: a **Code Tool** that runs its own program (a `curl` with a token the code can read), a foreign program, and a person who sends the header on purpose
(that only restricts that person's own request). It is a guard against an agent answering for the person by mistake or by an injected instruction, not a defence against code
that may run anything. Whoever gives an agent a Code Tool and a token gives it that power.

## 3. Consequences

- The `handover_tool` kind (the *Hand Over Tool*, ADR-080) has nothing to do with this: it lets an agent hand over a result as a document.
- Existing yes/no questions (a block without `kind`) work as before; the block of a handover is new.
- Tests: `tests/test_guard_handover.py`, `tests/e2e/test_guard_handover.py`; the tests that expected an MCP answer (`test_questions.py`, `test_approval.py`) changed with this decision.
- Not built: the notification consequence (card #93).
