# ADR-178: The sizes a user sets, read from one place

**Status:** Accepted (WP1 built: the sizes are stored, frozen and checked; WP2 built: the size of a value and the default of Build Context reach the engine and the Execution tab, addendum 1)  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-039](039-edit-fields-switch-rules-and-run-limits.md) (three more limits of an execution), [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md) (the standard length becomes the least of a setting), [ADR-113](113-execution-runtime-with-a-container-per-job.md) (the ceilings of the runner's protocol)  
**Amended by:** —  
**Relates to:** [ADR-084](084-data-storage.md) (the stored output of a step), [ADR-123](123-the-workbench-of-a-card.md) (limits of an execution the user sets), [ADR-131](131-core-distributions-slots-and-discovery.md) (a service and a middleware of distribution 0), [ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md) (the whole outputs a run keeps)  
**Implemented in:** `openartifact/engine/limits.py` (`RunLimits` with the three sizes and what follows from them, `check`, `LimitsSource`, `current`, `content_chars`, `whole_value_bytes`, `context_default_bytes`, `enter`, `frozen`, `InEffect`), `openartifact/api/settings.py` (`GET`/`PUT /api/settings/run-limits`), `openartifact/engine/runner.py` (`_execute`, `_GuardHooks.run_body`), `openartifact/app_services.py` (the service `size_limits`), `openartifact/http_stack.py` (the middleware `size-limits`), `openartifact/lifecycle.py` (`start_recover`, `stop_recover`), `openartifact/runtime/protocol.py` (`MAX_REQUEST_BYTES`, `TAIL_BYTES`, `MAX_CODE_CHARS`), `openartifact/engine/code_runner.py` (`TAIL_BYTES`); `tests/test_size_limits.py`, `tests/test_run_limits.py`; addendum 1: `openartifact/graph/node_types.py` (`_Size`), `openartifact/graph/manifest.py`, the readers of addendum 1, `openartifact/templates/regions/settings/execution_panel.html`, `openartifact/templates/components/settings_field.html`, `openartifact/static/js/settings/run-limits-panel.js`, `openartifact/static/js/settings/run-limits-model.js`, `tests/test_size_limits_value.py`, `tests/js/run-limits-model.test.mjs`, `tests/e2e/test_size_limits_column.py`  
**Affected chapters:** the API reference (generated from the OpenAPI document), [references-slots](../../reference/slots.md); the handbook pages `node-code` and `passing-data-limits` (the result line of a Code node is read up to 4 MiB); with addendum 1 the handbook pages `passing-data-limits`, `node-context`, `references-limits` and `operation-settings`, arc42 [8.11](../arc42/08-cross-cutting-concepts/08.11-content-strings-one-standard-length.md). The content length as a setting comes with card #632, WP3b.

## 1. Title

Which sizes of the application a user sets himself, where they are kept, which other numbers follow from them, which numbers stay
fixed, how every part of the code reads the value that is in effect, and what is checked when a size changes.

## 2. Context

Card #632: when the owner meets a limit, he wants to move it in the application instead of ordering a change; his example is the
package of Build Context, from 960 KiB to 1024 KiB. An inventory of every limit (card #632, step 1, accepted by the coordinator) found
about 195 constants and reduced what matters to a user to two sizes and one default:

- **The length of a content text, C** (`BODY_MAX_LENGTH`, 100,000 characters): about 45 places (card bodies, comments, prompts,
  settings of nodes, inputs and outputs, list entries, fields of an answer format), in Python, the node YAML, JavaScript and Jinja.
- **The size of a value a run keeps whole, W** (`context.WHOLE_VALUE_LIMIT_BYTES`, 983,040 bytes = 960 KiB): about 20 places
  (lists, Join List, For Each, Build Context, the comments an Artifact node fetches, rows of SQLite and Postgres, GitHub data, the data of
  a Code node).
- **The default size of a Build Context package** (960 KiB): it costs tokens, so it is worth a field of its own.

The owner's example does not fail at the default of Build Context but at the *maximum* of its setting, which is W
(`graph/nodes/context.yaml`, `maximum: 983040`). It is the field W that unlocks it.

## 3. Decision

### 3.1 Three sizes

| Field (`run.*`) | What | Unit | Default | Range |
|---|---|---|---|---|
| `content_max_chars` | the length of a content text | characters | 100,000 | 100,000 to 250,000 |
| `value_max_kib` | the size of a value a run keeps whole (a package, a list, collected text, the data of a node) | KiB | 960 | 960 to 2048 |
| `context_default_kib` | the default size of a Build Context package (a node still sets its own) | KiB | 960 | 1 to `value_max_kib` |

- **The least is today's value.** C is never below the standard length of ADR-142 (the owner's rule: never a lower limit for content),
  W never below what runs today. Only the default of Build Context may go lower, and that is a choice of cost per run: a package that is
  smaller leaves older sources out visibly (`data.omitted`), it cuts nothing silently.
- **The most.** C up to 250,000: the largest length a stored step output still holds whole (`RESULT_OUTPUT_LIMIT_CHARS`, 262,144) and a
  carried result holds twice (`resume.ENTRY_MAX_CHARS`, 524,288). W up to 2048 KiB: a run keeps up to four whole outputs in memory
  (about 8.25 MiB a run, 66 MiB for 8 runs at once), and the request to the code runner stays under its ceiling (3.6).
- **Names, ids, tags, labels and previews are not content** and are not governed by C.

### 3.2 Stored, served and frozen like the run limits

They are rows of `app_settings` (`run.content_max_chars`, `run.value_max_kib`, `run.context_default_kib`) beside the run limits of ADR-039,
for the whole instance; **no migration**. `PUT /api/settings/run-limits` takes them (operator only, a field left out keeps its value),
`GET` returns them with their bounds (`content_max_chars_bounds`, `value_max_kib_bounds`, `context_default_kib_bounds`, whose most is the
`value_max_kib` stored now), and `settings.changed` carries them. An execution freezes them with the others at its start
(`snapshot["limits"]`, the one place in `RunEngine._start`); an older snapshot has none and gets today's values (`RunLimits.of_snapshot`).

### 3.3 What follows from them

Properties of `RunLimits`, each equal to today's constant at the defaults (a test keeps them equal):

| Property | Rule | Today's constant |
|---|---|---|
| `whole_value_bytes` | W × 1024 | `context.WHOLE_VALUE_LIMIT_BYTES`, `context_builder.LIMIT_MAX`, `ITEM_MAX` |
| `context_default_bytes` | default × 1024 | `context_builder.LIMIT_DEFAULT` |
| `full_output_chars` | W + 64 KiB | `context.FULL_OUTPUT_LIMIT_CHARS`, `code_runner.MAX_DATA_JSON_CHARS` |
| `restore_bytes` | 4 × `full_output_chars` | `context.CONTEXT_FILE_RESTORE_LIMIT_BYTES` |
| `card_bytes` | max(2 MiB, 20 × C) | `context.CARD_LIMIT_BYTES`, `RENDER_LIMIT_BYTES` |
| `values_bytes` | max(1 MiB, 10 × C) | `artifact_fields.rules.VALUES_LIMIT_BYTES` |
| `external_answer_bytes` | max(1,500,000, 12 × C + 64 KiB) | `job_script.LAST_LIMIT_BYTES` |
| `external_prompt_chars` | max(200,000, 2 × C) | `claude_code.MAX_PROMPT_CHARS` |

### 3.4 What stays fixed

- **The technical budgets of the run** (the context 64 KiB, an output in it 4 KiB, the variables 32 KiB, a list in the context 32 KiB, the
  document of an answer 16 KiB, the results of tools in a turn): the whole value stays reachable (a step, a reference, a file), so a user
  gains nothing by raising them and would push older results out.
- **Limits of other systems** (GitHub, the answer of a provider, an MCP server, an HTTP answer) and **the operator's** environment:
  `OPENARTIFACT_MAX_REQUEST_BYTES` and `OPENARTIFACT_RUN_INPUTS_MAX_BYTES` stay the operator's ceilings; `GET` shows them read-only
  (`max_request_bytes`, `run_inputs_max_bytes`, beside `max_concurrent_runs`) and the checks name them. A field in the settings could only
  lower them, which helps no one, and the request limit acts in a middleware before any request is read.
- **The runner's protocol**: a ceiling in the code; the runner is another process and reads no setting. It is raised so the ranges are
  honest (3.6).
- **The defaults of tools at their node** (HTTP *Max characters*, Tavily, an agent's *Tool result limit*): they stay at the node.

### 3.5 One place reads the size in effect

`engine/limits.py` is the one place. Code reads `current()` (the `RunLimits` in effect) or `content_chars()`, `whole_value_bytes()`,
`context_default_bytes()`. Which value is in effect depends on where the code runs, and a `ContextVar` carries it:

| Where | What is in effect | Who enters it |
|---|---|---|
| A node of an execution (also of a called pipeline, of a queued start, of an action of a guard) | the values the execution froze | `RunEngine._execute` enters `walk.limits` in the task of the run (the tasks it starts inherit it); `_GuardHooks.run_body` enters them around the guard's action with `frozen`, whatever task the guard decides in |
| A request: the API, the pages, the MCP server | the values stored now | the middleware `size-limits` (`InEffect`, order 550 of `http.middleware`) enters the application's `LimitsSource` for the time of the request |
| A task of the application's background | the values stored now | `start_recover` enters the same source in the lifespan; the background tasks and the MCP server start from it afterwards |
| Nothing entered (a script, a helper in a test) | today's values | — |

- **The source** (`LimitsSource`, the service `size_limits` on `app.state`) holds the stored values: read at the start, read again by
  `PUT /api/settings/run-limits` after it stored a change. A request or a background task holds the source, not a copy, so a long task (a
  conversation of the assistant) reads the new values once they are stored. An execution holds a frozen copy.
- **Why not handed on as an argument**, as the run limits reach the nodes today (`RunView.list_max_items`): the readers of C include
  validators of request bodies (Pydantic), `field_schema` and the checks of node settings, which have neither a session nor a view. The
  frozen values still come from the one place they always came from, `snapshot["limits"]`; the `ContextVar` only carries them on.
- **Why not a variable of the module**: several applications run in one process (the tests); each has its own source, and a value never
  leaks from one to the next.
- **Every entry path is proven** by a test that fails without its part of the mechanism (`tests/test_size_limits.py`): a request (an async
  route, a route in the thread pool, the validator of a body), the MCP server (it runs a tool in a task the request starts: the library's
  task group copies the request's context), the background of the application, a node of a run, a called pipeline, a queued start that
  begins in the task of the run that ended (it inherits that run's frozen values and enters its own), and a guard's action decided in a
  task with other values. There is no import of content through the command line (`openartifact restore` replaces the database while the
  application is stopped; the next start reads the values).

### 3.6 The rules, and which of them this package enforces

`limits.check(limits, instance, changed)` holds the rules between the sizes and the instance (`Instance`: the operator's request limit,
the operator's limit of the inputs of a call, the user's longest stored output of a step). A **hard** rule refuses a change with `422` and
one sentence that names what the value needs, for example
`content_max_chars 250000 needs value_max_kib ≥ 1041 (it is 960): one text of that length in the widest characters must fit in a whole value`;
the first rule broken is the answer and nothing is stored. A hard rule refuses only a change of one of its own fields, and only when the
sizes break it: a rule the operator's environment breaks even at the default sizes is a **note** and refuses no change. `GET` returns
every broken rule as `notes`.

| Rule (inventory of card #632) | | In this package |
|---|---|---|
| R1 | C ≥ 100,000 | the bound of the field (`422` from the model) |
| R2 | 4 × C + 64 KiB ≤ W | hard |
| R3 | 4 × C + 64 KiB ≤ `OPENARTIFACT_MAX_REQUEST_BYTES` | hard |
| R3b | 10 such texts ≤ the request limit | note |
| R4 | 4 × C ≤ `OPENARTIFACT_RUN_INPUTS_MAX_BYTES`; 20 such texts | hard; the margin a note |
| R5 | the card holds the body and the field values | follows from the properties of 3.3 |
| R6 | a carried result holds two texts of C | the most of C (a test) |
| R7 | C ≤ the longest stored output of a step | note (*Data storage*) |
| R8 | the Build Context default ≤ W | hard |
| R9 | card + inputs + 64 KiB + 4 × (W + 64 KiB) + 4 × C ≤ the runner's request | hard; names `OPENARTIFACT_RUN_INPUTS_MAX_BYTES` |
| R10 | the tail holds the longest result line and an external agent's answer | the tail of 4 MiB (a test, 3.7) |
| R11 | W ≤ the longest stored output of a step | note, until the stored output follows W (card #632, WP5) |
| R12 | the request limit ≤ the body limit of a reverse proxy | not checkable; said where the fields are shown (WP2) |
| R13 | a Workbench file as base64 fits the upload | held by the existing ranges, unchanged |
| R14 | the list items of an action and *Items per list* | card #632, WP6 |

At the defaults one note stands: R11, true since ADR-142, second pass (a whole value of 960 KiB is kept whole while the run lasts and
stored cut after it).

### 3.7 The ceilings of the runner

The application and the runner come from one image and share `runtime/protocol.py`. Raised so the ranges hold:

| | Was | Is |
|---|---|---|
| `MAX_REQUEST_BYTES` (the request line) | 16 MiB | 32 MiB: at the largest sizes and the default inputs of 8 MiB a request is 23.1 MB |
| `TAIL_BYTES` (the tail of the output that holds the result line) | 2 MiB | 4 MiB: a whole output at W = 2048 KiB with `vars` and a margin, and an answer of an external agent of 250,000 characters as escaped JSON (3 MB) with the git line |
| `JobRequest.code` | 200,000 characters | `MAX_CODE_CHARS` = 250,000, the most of C |

`engine/code_runner.TAIL_BYTES` (the runtime inside the application) is now the protocol's constant instead of a copy; the runner service
imports the same. `MAX_OUTCOME_BYTES` (160 MiB) still holds two outputs of 64 MiB with their tails. A test checks each of these.

### 3.8 Content is never cut

A size only ever allows more than today. When a user lowers C again later, what is stored stays readable and runs; only a new write has
to meet the new length (a node setting is checked when it changes, a model checks only the fields it is sent). Nothing is cut.

## 4. The state after the first work package

*Since addendum 1 (WP2) the size of a value and the default of Build Context have an effect and the Execution tab shows them; what this section says still holds for the content length.*

- The three sizes are **stored, served, frozen and checked**. **Nothing reads them yet**: every one of the ~45 places of C and the ~20 of
  W still has its constant, so with any value the application behaves exactly as before. The only effects are the checks of `PUT` and
  the notes of `GET`.
- **There is no field in the interface.** The Execution tab still shows its seven limits; it sends only those, so no size rule can refuse
  its Save. Nothing on a page promises an effect.
- **Next (card #632):** WP2 switches the places of W and the default of Build Context to `whole_value_bytes()` and
  `context_default_bytes()` and adds the column of sizes to the Execution tab; WP3a switches the places of C on the server to
  `content_chars()` (a validator with the static ceiling 250,000 for the request models) and to the derived values of 3.3; WP3b the
  browser and the field of C; WP4 the documentation. The handbook describes the sizes when a user can set them.

## 5. Consequences

- One `SELECT` more at the start; one more when the run limits are saved. A request does not touch the database for the sizes.
- The OpenAPI document changed (new fields of `RunLimitsRead` and `RunLimitsWrite`); the routes golden was written again.
- `http.middleware` has `size-limits` at 550 (between `access-gate` and `audit-trail`, so the numbers of the others stay and the audit trail
  stays innermost); `app.services` has `size_limits` at 2500, after `mcp_app`, which does not read it when it is built.
- The runner reads a request line of up to 32 MiB (its stream buffer grows with it); the runner must be rebuilt with the application,
  which it is, from the same image.
- **Risk:** a part of the code that starts work outside every path in 3.5 (a thread made by hand without copying the context) reads
  today's values. Today's values are the least, so it can be stricter than the user's choice but never looser than today; each new way in
  gets its own test.

## 6. Tests

`tests/test_size_limits.py`: the defaults, bounds and facts; a change by itself; each bound with its message; an older snapshot; each
derived value at the defaults equal to today's constant; R2, R3, R4, R8 and R9 each refused with its sentence (R3, R4 and R9 against an
application with other operator limits); a rule the environment breaks at the defaults refuses nothing and is a note; the notes R3b, R4,
R7 and R11; the runner takes the largest sizes (R6, R9, R10, the code, the answer line); the application and the runner keep the same tail
and request limit; a job with code of 250,000 characters; nothing entered gives today's values; every entry path of 3.5; two applications
one after the other read their own values. `tests/test_run_limits.py`: the snapshot holds the three sizes.

## Addendum 1 (2026-12-12, card #644, WP2 of card #632): the size of a value and the default of Build Context have an effect

### What reads them

Every place that kept a value of 960 KiB whole reads the size in effect from `engine/limits.py` when it runs, not a constant of its module:

| Reader | Reads | Where |
|---|---|---|
| A list (an item, the whole list) | `whole_value_bytes()` | `engine/lists.py` `check_items` |
| A joined or collected text (Join List, For Each): the default and the most of *Size limit* and *Longest item/text* | `whole_value_bytes()` | `lists.join_items`, `lists.joined_limits`; `engine/executors.py` `_join_list`, `engine/loops.py` `_collect`, `_done` |
| Build Context: the most of both settings and the default of *Longest item* | `whole_value_bytes()` | `engine/context_builder.py` `run_context`, `_bounded` |
| Build Context: the default of *Size limit* | `context_default_bytes()` | the same |
| The comments an Artifact node fetches (bytes; the default of *Characters in total*) | `whole_value_bytes()` | `engine/artifact_runner.py` `transcript`, `run_artifact`; `artifact_card_runner` through the manifest's default |
| GitHub: the data of a list, the patch of a file | `whole_value_bytes()` | `engine/github_runner.py` `_list`, `_shape_file` |
| SQLite, Postgres: the rows kept | `whole_value_bytes()` (`max_bytes` not given) | `engine/sqlite_runner.py` `query`, `engine/postgres_runner.py` `run_query` |
| The list of the Workbench | `whole_value_bytes()` | `engine/workbench_runner.py` `_list` |
| The `data` of a Code node and of a Script | `current().full_output_chars` | `engine/code_runner.py` `interpret`, `engine/script_runner.py` `parse_result` |
| The whole outputs a run keeps beside its context | `current().full_output_chars` | `engine/context.py` `RunContext._fit_whole` |
| What the context file of a Code node gets back | `current().restore_bytes`, `walk.limits.restore_bytes` | `engine/context.py` `RunView.context_file`, `engine/runner.py` (the files it loads for the context file) |

The module constants (`WHOLE_VALUE_LIMIT_BYTES`, `FULL_OUTPUT_LIMIT_CHARS`, `CONTEXT_FILE_RESTORE_LIMIT_BYTES`, `lists.LIST_MAX_BYTES`, `context_builder.LIMIT_MAX`, …) stay as the values at the default sizes; nothing in the engine reads them for a decision any more. A run reads the sizes it froze (the ContextVar of 3.5; `asyncio.to_thread` carries them into the thread of a SQLite query), a request the sizes stored now.

### The node manifests name the sizes

A number setting may write `maximum: whole_value` and `default: whole_value` or `default: context_default` (`limits.SIZE_TOKENS`; the manifest model accepts the two words and only for a number setting). `Setting` keeps the word and reads the size in effect whenever its `maximum` or `default` is read (a descriptor, `node_types._Size`): checking a value a user saves, the default of a node that holds none (`effective_config`, `value_of`) and the description the editor gets all follow the setting, with nothing written again. The settings that name a size: Build Context *Size limit* (most `whole_value`, default `context_default`) and *Longest item*, Join List and For Each *Size limit* and *Longest item/text*, the Artifact node's *Characters in total* (`total`, `max_total`). At the default sizes every number is the one before, and the node-types golden did not change.

### A size lowered again

A node saved while the size was larger keeps its stored value, and a person reads it as it is. The run holds the setting to the size in effect and says so in the step (`reason`), for example `Size limit 2097152 bytes is more than the size of a value kept whole now (983040 bytes, Settings > Personal > Execution); 983040 bytes counted` (`limits.within_whole_value`). Build Context shows the value it used in `data.limit_bytes`; it used to hold the value silently. Join List and For Each say the same, after their own sentence when they fail. A comment transcript is held by the size in bytes and says what it left out, as before. Saving the larger value again is refused by the check of the setting until the size is raised (as for any write, 3.8). Importing or pasting a node with such a value is a write and is refused the same way.

### Nothing is cut that was whole

A size can only be raised above today's; a larger size only lets more through. Where a value is over the size in effect the reader behaves as before: a list fails, a text over *Size limit* fails or is cut with the mark as its node says, the rows of a query say `truncated`.

### The column *Sizes* of the Execution tab

*Settings > Personal > Execution* has two columns in one form: the run limits as before, and **Sizes** with **Size of a value kept whole** (`value_max_kib`, KiB, 960 to 2048, default 960) and **Default size of a Build Context package** (`context_default_kib`, KiB, 1 to the value size, default 960; the field offers no more than the value size it holds), each with a line that explains it; the operator's request size (`OPENARTIFACT_MAX_REQUEST_BYTES`) and inputs of a call (`OPENARTIFACT_RUN_INPUTS_MAX_BYTES`), read-only; the fixed note of rule R12 (a reverse proxy has a body limit of its own, the handbook page *Behind a reverse proxy*); and the `notes` of `GET` (at the defaults, R11). One Save sends the seven run limits as before and a size only when it changed, so an unchanged size is never checked again; a refused change shows the server's sentence at the size it names (`run-limits-model.js`, `placeOfError`), a bound of a run limit in the form's line as before. The fields are one Jinja component (`components/settings_field.html`), the seven older ones too, with the same markup. The content length has no field yet (card #632, WP3b).

### What the stored output does not follow yet

The stored output of a step keeps 256 Ki characters (`RESULT_OUTPUT_LIMIT_CHARS`, the user's *Data storage* limit) and an execution's stored outputs 1 Mi (`RUN_OUTPUT_LIMIT_CHARS`): a value kept whole while the run lasts is stored cut after it (R11, shown as a note). Card #632, WP5 makes the stored output follow the size of a value; until then, the larger the size, the larger the part that is cut after the run, after a restart or a resume, and after the run let the value go from memory.

### Tests

`tests/test_size_limits_value.py`: the editor is told the sizes stored now; a node setting is checked against them; a package of 1,048,576 bytes at `value_max_kib = 1024` (the owner's example), and in a real run a package larger than 960 KiB whose default follows the field; a stored value of a node stays; a lowered size holds a stored larger *Size limit* and *Longest item* to the size in effect in a real run (the stored config readable, the step's sentence, `limit_bytes`), and so do Join List and For Each; a list up to the size passes; for each reader of the table above, a run started at 1024 KiB keeps that size while the setting is lowered during the run (the same reader says no at today's size outside the run); the handbook states the sentence as the code makes it. `tests/js/run-limits-model.test.mjs`, `tests/e2e/test_size_limits_column.py` (the column: save, reload, a refused relation with the server's sentence at the field). Three tests that shrank a bound by patching a module constant now patch the run's bound (`RunLimits.restore_bytes`, `full_output_chars`); three handbook tests read the manifests with the size words resolved at the default sizes.
