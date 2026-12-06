# ADR-112: The error kind of a node result, and the agent setting *On limit*

- **Status:** Accepted
- **Date:** 2026-11-28
- **Amended by:** [ADR-120](120-lists-are-arrays-in-data.md), [ADR-123](123-the-workbench-of-a-card.md)
- **Relates to:** [ADR-072](072-result-contract.md) (the result contract), [ADR-061](061-what-a-failure-does.md) (*If the node fails*), [ADR-073](073-retry-on-fail.md)
  (retry), [ADR-085](085-answer-format-of-an-agent.md) (the answer format and its one repair), [ADR-040](040-agent-tools.md) (the loop and its limits),
  [ADR-060](060-guards.md) (the guard views), [ADR-087](087-mock-data-for-the-dry-run.md) (the mock of a node), [ADR-102](102-secrets-only-through-credentials.md) (no secret in a text)

## 1. Context

A failed node says why in `reason`, a sentence for people. A condition that must tell one failure from another had to search that text, and the text changes with
its wording and its language. Every node has one On Fail output, and the owner does not want it bloated:

> "Kann das nicht ein Wert sein, den wir im On-Fail mitgeben, so dass man danach mit einem If abprüfen kann? [...] Dann müssen wir nicht die Nodes mit zusätzlichen Outs
> aufblähen und wir könnten das auch unabhängig von einem Agent machen. [...] Hier würde ich quasi wieder auf einen einheitlichen Output-Vertrag, diesen kanonischen,
> verweisen, dass wir über On-Pass und On-Error Werte haben, womit ich solche Zustände abfragen kann, um dann via If oder Switch darauf reagieren zu können."

On a used-up budget:

> "Wir könnten dann hier darauf reagieren, dass wir dann vermutlich ein On-Fail-Out haben an der Action, welche diese Grenze überschritten hat. [...] Und auch sowas wie
> Budget Exhausted im Sinne von Zeit oder Token oder beides. [...] Der User [kann] sagen: ich baue mir einen eigenen Counter oder Guard [...]. Das obliegt dem User, sehe ich
> nicht in meiner Verantwortung für die Software."

## 2. Decision

- **`error_kind` is a field of the core of every node result** (ADR-072), in the step, in the run context and in the API: a keyword of one small list, empty on a success,
  never empty on a failure. `${(Node).error_kind}` (also `${node.NAME.error_kind}` and `${node:ID.error_kind}`) reads it as text, so an If, a Switch, a Set and a guard
  compare it like any text. A context stored before this ADR has no such field: the reference gives the empty text and never fails. There is **no further output** on a
  node: the one On Fail output stays.
- **The list is one module** (`engine/error_kinds.py`) and is kept small and stable. The keywords are not translated; their labels are in the language files
  (`error_kinds.<keyword>`), served with their English description by `GET /api/error-kinds`. A new keyword is added only for a failure that exists and fits none.
  Read from the failure sites of the code (the card's draft list had `file_not_found`, which no node has: there is no file node; a file, a data source or a card that
  is not there is `not_found`; `cancelled` was left out because no node fails by being cancelled: the run stops, and the step gets no result):

  | Keyword | A failure of this kind |
  |---|---|
  | `result_missing` | an agent did not report its result: it answered in text although its answer format asks for the report tool, or the model wrote no text |
  | `result_invalid` | the reported result does not fit the answer format, also after the one correction (ADR-085) |
  | `script_failed` | a command or script ran and reported failure: a non-zero exit code, or the result protocol said `ok: false` |
  | `invalid_input` | a setting or a value the node was given cannot be used: empty, malformed, out of range, a reference that does not resolve, a statement that is not valid |
  | `credentials_missing` | a secret or credential the node needs is not set or cannot be read |
  | `permission_denied` | not allowed: HTTP 401 or 403, a switched-off kind or switch, a read-only data source, a refused login |
  | `not_found` | what the node was pointed at is not there: a data source, a card, an object, HTTP 404 or 410 |
  | `refused` | the service or the application said no for another reason: another HTTP 4xx, a SQL error, an address the node may not reach, an archived card |
  | `unavailable` | the service could not be reached or failed on its side: no connection, a network error, HTTP 5xx, 408 or 429 |
  | `timeout` | a time limit of the node or of its request was reached |
  | `budget_tokens`, `budget_time`, `iterations_limit`, `stalled` | an agent reached its token budget, the time of its node, its limit of rounds, or made no progress; only with *On limit: Fail* |
  | `unknown` | a failure that fits no other keyword; also what a failure gets that names none |

- **Every failure site names its keyword.** `failed(reason, kind=...)` takes it as a required keyword; the runners that raise their own errors (`SqliteError`,
  `PostgresError`, `GithubError`) carry a `kind`; an HTTP status is mapped by `kind_for_http_status`, a PostgreSQL error by its SQLSTATE, a refused request of the
  application by its status. `NodeResult` itself makes a failure without a keyword `unknown` and clears the keyword of a pass. A test fails when a site makes a failed
  result without naming one (`tests/test_error_kinds.py`, a static check of `failed(` and `NodeResult("fail" ...)`), and mypy refuses a `failed(` without `kind=`.
- **An action** that ends as failed carries the keyword of the node that failed last in it (`walk.last_error_kind`); a failure of its inputs is `invalid_input`.
- **The step stores it** in `run_node_results.error_kind` (migration 0080: `ADD COLUMN`, not null, empty by default; the guard views are dropped first in both
  directions, the lesson of 0066 to 0072) and `v_guard_steps` has the column, so a guard action that reads the views with the SQLite node (ADR-068) can ask for it.
  The History and the flow show it as a quiet flag beside the name of a failed step (the label, the keyword as the tooltip).
- **The mock of a node** may name the keyword of the failure it simulates (`error_kind`, only with `outcome: fail`, one of the list), so a dry run reads the same
  `${(Node).error_kind}` a real failure would give; the editor has a select for it, the last result and a kept step carry it.
- **The editors help, never force.** `${(Node).error_kind}` is offered in the list of references; in an If the value a condition compares with, and in a Switch a case,
  offers the keywords (a native list joined to the field) when the text it is compared with is that reference. Free text stays possible.

### 2.1 The agent setting *On limit*

`on_limit` (select `wrap_up` | `fail`, optional, inherited from the agent like the other limits, in the group *Execution limits*; the agent's page has it in *Model & Limits*):

- **`wrap_up`** (not set: this is the default and today's behaviour, ADR-040): a limit that ends the loop (iterations, the time of the node, the token budget, no
  progress) makes the agent write its answer from what it found; the step passes with the note that it may be incomplete. Nothing changes for an existing node.
- **`fail`**: the step **fails** at the limit with the keyword of the limit (`iterations_limit`, `budget_time`, `budget_tokens`, `stalled`) and a reason that names it
  ("The token budget of 5000 tokens was reached"). **No final request is made**, so no further tokens are spent. A request that failed after tools had run is not a limit:
  it keeps today's behaviour (the last request from a shorter conversation) and, when that fails too, the step gets the keyword of the request (`unavailable`, `timeout`,
  `permission_denied` ...).

A request the provider refuses gets the keyword of its status (`kind_for_http_status`); the agent's own failures follow ADR-085: no valid result after the repair is
`result_invalid`, an answer in text instead of the report is `result_missing`.

## 3. Consequences

- A pipeline branches on why a node failed with one If or Switch on `${(Node).error_kind}`; no node has an extra output. What to do about a used-up budget (a counter, a
  guard that allows it three times) is the user's own pipeline.
- The list is a contract: a keyword is not renamed, and one is not removed while a pipeline can compare it. It is shown, not enforced: an If compares plain text, so a
  keyword that is not in the list simply never matches.
- The reason stays free text and is not the input of any condition the application makes itself.
- **Not built:** a total budget over several nodes (the owner's decision: a used-up budget is a keyword, the user counts); a fact `last error kind` in the guard's own
  facts (`guards/monitor.py` and the guard catalog: the view column is there for a guard action); nested result forms; an output "result missing".
