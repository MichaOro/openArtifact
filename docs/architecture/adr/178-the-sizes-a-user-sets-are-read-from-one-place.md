# ADR-178: The sizes a user sets, read from one place

**Status:** Accepted (card #632 built: WP1 the sizes are stored, frozen and checked; WP2 the size of a value and the default of Build Context reach the engine and the Execution tab, addendum 1; WP5 and WP7 the stored output follows the size of a value and a mock may be as large, addendum 2; WP3a the content length has an effect on the server, addendum 3; WP3b the field of the content length and the browser, addendum 4; WP4 the documentation, addendum 5, with *As built* across all of them. WP6, one count for the lists, is a proposal to the owner and not built)  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-039](039-edit-fields-switch-rules-and-run-limits.md) (three more limits of an execution), [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md) (the standard length becomes the least of a setting), [ADR-113](113-execution-runtime-with-a-container-per-job.md) (the ceilings of the runner's protocol), [ADR-084](084-data-storage.md) (addendum 2: the limits of a stored output follow the size of a value), [ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md) and [ADR-175](175-the-output-of-an-agent-with-an-answer-format-is-the-whole-answer.md) (addendum 2: a value whole nowhere fails the node, a mapped step is kept whole), [ADR-078](078-build-context-node.md) (addendum 1: the default and the most of its sizes are settings), [ADR-120](120-lists-are-arrays-in-data.md) (addendum 1: a list and its items follow the size of a value), [ADR-123](123-the-workbench-of-a-card.md) (addendum 1: the list of the Workbench follows the size of a value; the Execution tab gets the column *Sizes*), [ADR-087](087-mock-data-for-the-dry-run.md) (addendum 2: a mock may hold a whole value and 64 KiB), [ADR-139](139-the-prompts-of-an-agent-step-are-files-of-its-node.md) (addendum 2: the step bound of a prompt file follows the size of a value)  
**Amended by:** —  
**Relates to:** [ADR-084](084-data-storage.md) (the stored output of a step), [ADR-123](123-the-workbench-of-a-card.md) (limits of an execution the user sets), [ADR-131](131-core-distributions-slots-and-discovery.md) (a service and a middleware of distribution 0), [ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md) (the whole outputs a run keeps)  
**Implemented in:** `openartifact/engine/limits.py` (`RunLimits` with the three sizes and what follows from them, `check`, `LimitsSource`, `current`, `content_chars`, `whole_value_bytes`, `context_default_bytes`, `enter`, `frozen`, `InEffect`), `openartifact/api/settings.py` (`GET`/`PUT /api/settings/run-limits`), `openartifact/engine/runner.py` (`_execute`, `_GuardHooks.run_body`), `openartifact/app_services.py` (the service `size_limits`), `openartifact/http_stack.py` (the middleware `size-limits`), `openartifact/lifecycle.py` (`start_recover`, `stop_recover`), `openartifact/runtime/protocol.py` (`MAX_REQUEST_BYTES`, `TAIL_BYTES`, `MAX_CODE_CHARS`), `openartifact/engine/code_runner.py` (`TAIL_BYTES`); `tests/test_size_limits.py`, `tests/test_run_limits.py`; addendum 1: `openartifact/graph/node_types.py` (`_Size`), `openartifact/graph/manifest.py`, the readers of addendum 1, `openartifact/templates/regions/settings/execution_panel.html`, `openartifact/templates/components/settings_field.html`, `openartifact/static/js/settings/run-limits-panel.js`, `openartifact/static/js/settings/run-limits-model.js`, `tests/test_size_limits_value.py`, `tests/js/run-limits-model.test.mjs`, `tests/e2e/test_size_limits_column.py`; addendum 2: `engine/limits.py` (`stored_step_chars`, `stored_run_chars`), `engine/storage.py` (`StorageLimits.step_chars`, `run_chars`, `output_kib_most`), `engine/runner.py` (`_record`, `_trim_outputs`, `_view_with_files`, `_restore_whole_outputs`), `engine/context.py` (`evicted_references`, `RunContext.put_back`), `graph/mock.py` (`max_mock_bytes`), `api/settings.py` (`storage_bounds`, `maxima`); addendum 3: `engine/limits.py` (`ContentText`, `STORED`, `content_most`, `content_too_long`, the size word `content`), the readers of addendum 3, `tests/test_size_limits_content.py`; addendum 5: `tools/node_reference.py` (`_SIZES`, `_size_word`), the help texts of `graph/nodes/context.yaml`, `join_list.yaml`, `for_each.yaml`, `artifact.yaml`, `handover_tool.yaml`, `set.yaml`, `agent.yaml` and their German texts, `tests/test_node_reference.py`  
**Affected chapters:** the API reference (generated from the OpenAPI document), [references-slots](../../reference/slots.md); the handbook pages `node-code` and `passing-data-limits` (the result line of a Code node is read up to 4 MiB); with addendum 1 the handbook pages `passing-data-limits`, `node-context`, `references-limits` and `operation-settings`, arc42 [8.11](../arc42/08-cross-cutting-concepts/08.11-content-strings-one-standard-length.md); with addendum 5 arc42 8.11 (one content length, settable from 100,000), [9](../arc42/09-architecture-decisions.md) and [5.6](../arc42/05-building-block-view/05.06-execution-engine-internals.md), the guides [configuration](../../guides/configuration.md), [execution nodes](../../guides/execution-nodes.md), [API reference](../../guides/api-reference.md), [agents](../../guides/agents.md), [extending](../../guides/extending.md), [guards](../../guides/guards.md), [UI catalog](../../guides/ui-catalog.md), [reverse proxy](../../guides/reverse-proxy.md), the handbook pages `references-limits`, `references-limits-nodes`, `references-settings`, `operation-settings`, `operation-config`, `passing-data-limits` and every page that states a content length or a size of a value (addendum 5), and the settings tables of the node pages, which the tool writes.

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
| R11 | W ≤ the longest stored output of a step | note; since addendum 2 only while the user's own *Data storage* limit is below W |
| R12 | the request limit ≤ the body limit of a reverse proxy | not checkable; said where the fields are shown (WP2) |
| R13 | a Workbench file as base64 fits the upload | held by the existing ranges, unchanged |
| R14 | the list items of an action and *Items per list* | card #632, WP6 |

At the defaults one note stood: R11, true since ADR-142, second pass (a whole value of 960 KiB is kept whole while the run lasts and
stored cut after it). Since addendum 2 no note stands at the defaults.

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

## Addendum 2 (2026-12-12, card #645, WP5 and WP7 of card #632): the stored output follows the size of a value, and a mock may be as large

### Why

The owner's rule: nothing is cut silently, and a value a user maps is the whole value. A step stored at most 256 Ki characters of its output
(`RESULT_OUTPUT_LIMIT_CHARS`), while a whole value may be 960 KiB and, since addendum 1, up to 2048 KiB. A value of 900 KiB came back cut wherever it
was read from the store: after the run (the step), after a restart (a run that waits for the weighted quota goes on from its stored context and
`_restore_whole_outputs` reads the steps), after a question or a guard's handover (a result larger than a block carries goes by reference, `held_in`, and
is put back from the steps of the execution it came from) and after the run let it go from memory. A handover lost the data of a real pipeline that way.
Rule R11 said it as a note at the defaults. Reading the code showed one thing more: the engine cut the output **before** the run context recorded it, so
even while the run lasted a reference read only 256 Ki characters of an output (data and lists were whole).

### What a step and an execution store

| | Was | Is (frozen with the execution) |
|---|---|---|
| The output of a step, and each text of its details (a prompt, a tool result) and of the rounds of an agent | 256 Ki characters | `RunLimits.stored_step_chars` = W characters: 960 Ki at the default W, 2048 Ki at 2048 KiB |
| All outputs of an execution together | 1 Mi characters | `RunLimits.stored_run_chars` = max(1 Mi, W + 64 KiB): a whole value and 64 KiB for the outputs of the other steps; 1 Mi at the default W, as before; 2112 Ki at 2048 KiB |
| The data of a step | whole (never cut by the store) | unchanged |

W characters a step and W + 64 KiB an execution, as the report of card #632 derived them. A step of W + 64 KiB (the bound of the whole outputs in memory)
was tried and refused: a step at the bound of the execution is removed by the next output of any size (`_trim_outputs`), so an agent's long answer was gone
from its step once a later node had said anything. An output longer than W (a Code node that prints a value of W and its result line) is stored cut with its
mark, never silently; its data is whole. At the default size the bound of an execution is the 1 Mi characters it always was.

`storage.StorageLimits` freezes the user's *Data storage* numbers (`None` when not set) in `snapshot["storage"]`; `step_chars(limits)` and
`run_chars(limits)` apply them to the sizes the execution froze (`limits.stored_step_chars`, `stored_run_chars`): the user's number when it is lower, the
size otherwise, and a step never more than the whole execution may hold (so the last output is cut with its mark, never silently by the bound of the
execution). A snapshot of before this addendum holds numbers (256 Ki and 1 Mi characters, or the user's) and keeps them: a run frozen then behaves as then.
`storage.STEP_OUTPUT_CHARS` (983,040), `RUN_OUTPUT_CHARS` (1,048,576), `runner.RESULT_OUTPUT_LIMIT_CHARS` and `RUN_OUTPUT_LIMIT_CHARS` stay as the values at the default size;
nothing in the engine reads them for a decision.

### The places that cut before storing, and what they do now

| Place | Before | Now |
|---|---|---|
| `RunEngine._record`: the output of a step (`_cut`, mark `[output truncated]`, `data.output_truncated`, the reason) | 256 Ki or the user's lower number | `walk.storage.step_chars(walk.limits)`; the run context records the result after it, so a reference in the run reads the whole value |
| `RunEngine._record`: every text of the details (`cut_detail`, `data.detail_truncated`) | the same | the same bound |
| `RunEngine._trim_outputs`: the oldest outputs of an execution become `[output removed: the results of this execution are limited]` | 1 Mi or the user's lower number | `walk.storage.run_chars(walk.limits)` |
| `_run_view`: the texts of the rounds of an agent (`turn_entry_chars`, card #430) | the step bound | the step bound (`RunView.turn_entry_chars` defaults to 960 Ki, the value at the default size) |
| `RunEngine._keep_files`: the prompt files of an agent step (ADR-139) | the step bound | the step bound |
| `graph/mock.py`: a mock's output, reason and data together | 64 KiB | a whole value and 64 KiB in effect (`max_mock_bytes`, WP7) |

### The readers that restore from the store

- `_restore_whole_outputs` (the start of a job: a restart of a waiting run, the run after a question or a handover through `held_in`) reads the steps, which
  now hold the whole value.
- **New: a value the run let go of from memory is put back before a node reads it.** The whole values beside the context are bounded (W + 64 KiB, oldest
  first, outputs before shed data). ADR-142 said an evicted value "is read from the step"; the code read the capped text (`[output removed: the context is
  limited]` or the 4 KiB head) or no data. Now `RunEngine._view_with_files` asks `context.evicted_references` for the results whose `.output` or `.data`
  a reference in the node's settings reads and that are not held beside the context, and puts them back from the steps in one batch
  (`RunContext.put_back` with `protect`: to fit the bound the others go first). A run without such a reference makes no query. What a node reads without
  a reference (an agent's earlier results, the `context.json` of a Code node) is not put back. A called pipeline's mapping and its Complete's outputs
  are put back like a node's (they were not).
- The step detail API (`.../steps/{step_id}`) and the trace serve the stored step as it is; a run read and a list show 4096 characters of an output with
  `output_truncated` (a preview, unchanged).

### The user's lower limit, the fields and the notes

The *Data storage* fields **Longest stored output of a step** and **of an execution** keep their keys and their meaning: they always counted characters, in
units of 1024; the unit next to the number now says **Ki characters** (it said KiB) and the help says what they count and what a lower number cuts. Their
default (empty) is the size above (960 and 1024 at the default W; they said 256 and 1024), and their most is that size at the W stored now (`storage.output_kib_most`, served as `defaults` and `maxima` of
`GET /api/settings/storage`; `PUT /api/settings/personal` refuses a larger number with the most in its sentence). A number stored while W was larger is
held to the frozen size by the run. A lower number is the user's trade of completeness for disk space and is kept; then R7 and R11 are notes of the
Execution tab that say it, R11 with what it cuts: *After the run, after a restart and after a question or a handover, a node whose reference reads such a
value fails and says why* (see the next section). At the defaults, and at every W without a lower *Data storage* number, no note stands.

### A reference never delivers a mark as the value

A review before the merge found what the bound of the stored outputs of an execution still does: `_trim_outputs` replaces the output of the oldest steps
with `[output removed: the results of this execution are limited]` once all outputs together pass the run bound, and one step may now take 960 Ki of its
1 Mi. Two large values reach it: a Build Context package of 1 MiB (W = 1024 KiB) and then an agent's answer of 100 KiB remove the package from the store.
A reference that then has to read the package from its step (after a question, a handover or a restart, or after the run let it go from memory) read the
capped text of the context (its first 4 KiB and `[output truncated]`) as the value, and the run went on with it. Nothing said a mark may be a value:
ADR-142 says an evicted value "is read from the step", ADR-146 that a reference to a text in a file gives the text (and fails when it cannot), ADR-084 that
a cut is marked. The owner's rule says the opposite: nothing is cut silently, and a mapped value is the whole value.

**The rule, in one place (`context._resolve`):** a reference to `.output` whose result the context holds capped (`truncated`) and whose whole text is not
beside it fails, `the whole output of node "NAME" is not kept any more: WHY`. `RunContext.output_gone` gives the why, which `_put_back` records when it
tried to read the step (`put_back(..., gone=...)`):

| What the step holds | Why |
|---|---|
| `[output removed: the results of this execution are limited]` | *the stored outputs of this execution are limited and it was removed to make room for later ones (Settings > Personal > Data storage, Longest stored output of an execution)* |
| a text the store cut (`output_truncated` in its data, the user's lower limit) | *it was stored cut at the longest stored output of a step (Settings > Personal > Data storage, Longest stored output of a step)* |
| no step (the execution that kept a carried result was deleted) | *the execution that kept it was deleted. Run the pipeline again from the start* |
| (not looked for: a walk without an execution, a guard's own action) | *the run let go of it to stay within the whole values it keeps (... Settings > Personal > Execution) and no step of an execution keeps it* |

A short output the context replaced with its own mark (`[output removed: the context is limited]`) is now put back from its step however short it is (the
put-back asked for a text longer than the capped one, so such an output was read as the mark).

Every reader that maps goes through `_resolve`: a template in a longer text, the inputs of an agent, `bind_inputs` (an action, a called pipeline and a guard,
whose fallback applies to a failed binding as to any other, ADR-177), the outputs of an Output or a Complete, the conditions of If and Switch. A run after a
question or a handover carries the result as before (whole up to `resume.ENTRY_MAX_CHARS`, else by reference, `held_in`) and its node that maps it fails
with the reason when the step no longer holds it whole. What a node reads without a reference (the earlier results an agent sees, the `context.json` of a
Code node) is a view and keeps the mark. `.data` needs no rule of its own: the store never cuts or removes the data of a step, and a reference to data that
is nowhere already fails (`has no data`, `data_left_out`).

**What a reference reads whole, by the numbers** (characters; W is the size of a value kept whole):

| | W = 960 KiB (default) | W = 2048 KiB |
|---|---|---|
| Whole outputs and shed data in memory, all nodes (`full_output_chars`, `_fit_whole`) | 1,048,576 | 2,162,688 |
| Stored output of a step (`stored_step_chars`) | 983,040 | 2,097,152 |
| Stored outputs of an execution (`stored_run_chars`) | 1,048,576 | 2,162,688 |

- While the run lasts and nothing was let go: every value whose whole outputs and shed data held together with the newer ones stay within the first row.
- After the run let a value go: it is read whole when its latest step holds it whole. Since the decision below that is every output a reference of the
  frozen pipeline names, unless the user's lower *Longest stored output of a step* cut it. The values one node reads by reference are kept whole for that
  node even when together they pass the first row (`RunContext.put_back(keep=...)`, `context.referenced_entries`); the next result recorded fits the
  bound again. So the first row bounds what the run holds between nodes, not what one node may read.
- After a question, a handover or a restart: a result of up to 512 Ki characters as JSON is carried whole in the block when the run held it whole at the
  question; a larger one, and every result after a restart, is read from the steps as in the line before (of the execution it came from).

### The store keeps whole what a reference names (B2)

The run bound equalled the memory bound (W + 64 KiB, at least 1 Mi), so letting the one follow the other changed nothing: since the put-back the store is
where a value is read from. The ordinary shape of the owner's pipelines, a package near W, then an agent's answer, then a node that maps both, removed the
package at the defaults and at W = 1024 KiB. Three ways were weighed: a larger fixed bound of the execution (k × (W + 64 KiB); still cuts the value after
the k-th, at k = 8 up to 32 MiB of UTF-8 an execution), no bound of the execution (unbounded in loops), and keeping by structure. The coordinator chose the
last on these numbers:

- **`RunEngine._trim_outputs` never removes the latest step of a node whose output a reference of the execution's frozen pipeline names, and does not count
  it.** The nodes come from the one collector of references, `resume.references_needed` (node settings, the mappings of placements and of guards,
  Output, Complete, If and Switch; a new `fields` filter takes only `.output`), worked out once per execution (`runner._mapped_outputs`). The earlier
  rounds of such a node in a loop are counted and removed as before; a reference reads only the latest. The bound of the execution then counts the
  outputs no later node maps, the oldest go first, as before.
- **The user's lower *Longest stored output of an execution*** keeps its key and applies to what is not exempt; its help says so (*The stored outputs of one
  execution that no later node maps ... An output a later node maps keeps its latest step whole*). The user's lower *Longest stored output of a step* still
  cuts a mapped output: his explicit choice, loud by the rule above and named by R11.
- **The run after a question or a handover** reads the steps of the execution it came from (`held_in`); that execution kept the outputs its own frozen
  pipeline names, which are the results the question carries (`references_needed` of the same snapshot). The new run freezes the pipeline as it is then:
  a mapping added in between to a node the first pipeline did not map reads a result the question did not carry and fails, `node "NAME" has not run yet`
  (a required input; an optional input of an agent or a placement takes its default, as for any node that has not run). Never a head or a mark.
- `_trim_outputs` no longer cuts the newest output to the bound (`[:limit]`, silent): a step is at most the bound of the execution, and what is left over
  are the notes of the removed ones.

**Growth.** Per execution the outputs are at most R × W + the bound of the execution (R: the nodes whose output a reference names and which ran; a step is
at most W): the store grows with the pipeline, not with a setting, and the cleaning of ADR-084 bounds it as before (*Executions kept per artifact*, 50;
the days and MiB a user sets), whose defaults are unchanged. Worked example, the owner's pipeline at W = 1024 KiB: a package of 1 MiB and two agents' answers
of 100 KiB each, all three mapped later: 1,024 + 100 + 100 = 1,224 Ki characters kept whole (before: the package removed), plus up to 1,088 Ki of outputs
no node maps; at most about 9 MiB of UTF-8 an execution, 450 MiB for 50 executions, ASCII a quarter of it. At the default W a pipeline with five mapped
values of 960 KiB holds 4.7 Mi characters (up to 19 MiB of UTF-8) an execution.

### Earlier sentences this replaces

- ADR-174, *The bound in memory*: "Beyond it the oldest are let go and a reference to such a node reads the capped output with its mark, as the stored step of
  the oldest node is replaced by a note in the same case." Now the run puts the value back from its step before a node reads it, the step of a mapped node
  is not replaced by a note, and a value whole nowhere fails the node.
- ADR-174, *When the context is read back*: "a step whose output the run already let go leaves the capped text". Now it leaves no value: a reference to it
  fails with the reason.
- ADR-175, *Context*: "a consumer that still receives a value that is cut (the run bound of ADR-174 was reached, so the reference reads the capped output
  with `[output truncated]`)". That case no longer gives a cut value: the consumer reads the whole value from the step (`tests/test_spilled_output.py`,
  *a consumer of an answer the run bound let go of gets the whole answer from the step*), or, when the value is whole nowhere, fails. The hint of ADR-175
  (`arrived cut`) stays for a value that holds the mark itself (a node that cut its own output).

### WP7: a mock

A mock's output, reason and data together may hold a whole value and 64 KiB (`full_output_chars` at the size in effect: stored now when the mock is saved),
so a dry run stands in for a real result of any size a run allows. A larger one is refused with
`A mock may hold at most 1024 KiB (it holds 1025 KiB): the output, the reason and the data together, a whole value and 64 KiB (Settings > Personal > Execution > Size of a value kept whole)`.
The files of a mock (256 KiB) and the inputs of a test case (64 KiB, now `MAX_CASE_BYTES`) are unchanged.

### What the database grows by

- **Per step:** an output of up to W characters (960 Ki by default, was 256 Ki), at most four bytes each in UTF-8; each text of the details and of
  the rounds of an agent the same. The data of a step is as before.
- **Per execution:** the outputs no later node maps together at most max(1 Mi, W + 64 KiB) characters: at the default W **the same 1 Mi characters as
  before** (only a single step may take more of it: 960 Ki instead of 256 Ki); 2112 Ki at W = 2048 KiB. The latest step of each node a reference names is
  kept besides, at most W each (see *The store keeps whole what a reference names*: R × W). The details have no bound of the execution (they never had); the rounds of agents have their 8 MiB
  (`agent_turns.RUN_BYTES`), unchanged. The worst case of outputs per execution is about 4 MiB of UTF-8 by default, 8.25 MiB at W = 2048 KiB, plus four bytes for each character of R × W.
- **Bounded by the cleaning of ADR-084, unchanged and with unchanged defaults:** *Executions kept per artifact* (the operator's 50) bounds an artifact at
  50 such executions; *Empty step outputs after* (days), *Limit for the data of all executions* (MiB, it counts outputs, details, rounds and contexts by
  their bytes) and *Warn when the database is larger than* bound the whole file when the user sets them. The page's sizes are measured in SQLite
  (`length()` of the stored text), so they stay right whatever a step holds. No retention default changes.

### Tests

`tests/test_size_limits_stored.py`: at the default size (a value of 900 KiB) and at 1024 KiB (1 MiB) the step detail gives the whole output and a
reference in the run reads it whole; the run after a guard's handover and after *Ask the user* reads the whole output (by reference, `held_in`) and the
whole data; a value pushed out of memory by the shed data of later lists is read whole from its step (its output, and in a second run the data of a list
read as `.data.items.0`); a context read back as after a restart gets the whole value from the step; the user's lower limit still cuts with its mark and
R11 says it; a mock of 100,000 characters, of 960 KiB and (at 1024 KiB) of 1 MiB is saved and handed over whole by a dry run, and a larger one is refused
with the sentence. Each fails on the code before (the put-back by itself was checked by switching it off). `tests/test_size_limits.py` (no note at the
defaults, R11 at a lower *Data storage* number), `tests/test_data_storage.py`, `tests/test_personal_settings.py`, `tests/js/limit-model.test.mjs`,
`tests/e2e/test_size_limits_column.py` (no note at the defaults). The rule that a reference never reads a mark: an output the store removed (900 KiB, then
200 KiB, at the defaults) and, after *Ask the user*, an output the user's lower limit cut fail at the node that maps them with the reason; a reference in a
longer text and a mapping of inputs to an output whole nowhere fail (each read the 4 KiB head and the mark before). Changed on purpose for this rule:
`tests/test_full_node_output.py` (a context read back, with no engine to put the value back, reads no capped output by reference: the value is whole
nowhere there) and the unit test of `tests/test_spilled_output.py` on an input resolved from such a context (an error, not the head). The run test of
ADR-175 on a consumer the run bound cut keeps its intent: the answer is whole in the step, so the consumer now reads it whole (it read the head with a
hint). B2: three mapped values of 1,900 KiB read whole after a question; the owner's pattern at 1024 KiB (a package of 1 MiB and an answer of 100 KiB read
whole together); in a loop only the latest round of a mapped node is kept; an unmapped large output is still removed first; the user's lower bound of an
execution counts only what no node maps; a mapping added after a question to a result the question did not carry fails (`has not run yet`). Each failed on
the code before. Changed on purpose: three tests that shrank the stored output by patching a module
constant now shrink the run's bound (`RunLimits.stored_step_chars`, `stored_run_chars`); the pins of 256 KiB and 64 KiB (mocks) name the new sizes.


## Addendum 3 (2026-12-12, card #646, WP3a of card #632): the content length has an effect on the server

### What reads it

Every place of the server that held a content text to 100,000 characters reads the length in effect from `engine/limits.py` when it checks, not a
constant of its module: a request the length stored now, a run the length it froze (3.5). The module constants (`BODY_MAX_LENGTH`,
`field_schema.MAX_TEXT_CHARS`, `PROMPT_MAX_CHARS`, `artifact_fields.rules.MAX_TEXT_LENGTH`, `context.CARD_LIMIT_BYTES`, …) stay as the values at the
default sizes; nothing on the server reads them for a decision any more.

| Kind of place | Reads | Where |
|---|---|---|
| The body of a request (a card's body, a comment, an answer to a question, the prompts and the default of an input of an agent, a message to the assistant, the code of a syntax check) | `ContentText` (below) | `tasks/schemas.py` `Body`, `comments/schemas.py`, `agents/schemas.py`, `api/assistant_chat.py`, `api/schemas.py` |
| The settings of nodes: 32 texts (prompts, code, queries, the bodies of GitHub, the texts of Set and the lists, the descriptions of tools) and *lines*/*code* that name no length; *Characters per comment* (most and default) of the Artifact node; *Max characters* (most) of the HTTP tool | the size word `content` | `graph/nodes/*.yaml`, `graph/node_types.py` (`_DEFAULT_MAX_LENGTH`, `Setting.max_length`) |
| The value an action node, a called pipeline or a guard maps to an input | `content_chars()` | `node_types.Setting._mapping` |
| Typed values: a text, an entry of a list, the default of an input and the value of an output; the answer format the model is told (`maxLength`) | `content_chars()` | `graph/field_schema.py` (`coerce`, `normalise`, `json_schema`, `_problem`, `describe`) |
| A text field of an artifact (its default length, the most a field may set); all field values together (`values_bytes`) | `content_chars()`, `current().values_bytes` | `artifact_fields/rules.py` |
| A change of the Artifact node that writes the body or a field | `content_chars()` | `graph/artifact_changes.py` |
| A comment or a question the Artifact node writes; the default of *Characters per comment* | `content_chars()` | `engine/artifact_runner.py` (`checked_text`, `run_artifact`) |
| The texts of GitHub objects; a commit message | `content_chars()` | `engine/github_runner.py` |
| A part of a page the HTTP tool shows | `content_chars()` | `agents/local_tools.py` |
| A comment and a question of the MCP server | `content_chars()` | `api/board_tools.py` |
| A message the assistant stores; the longest message its window takes (`message_max`) | `content_chars()` | `assistant/store.py`, `api/assistant_settings.py` |
| The card of a run and the text its fields resolve to | `current().card_bytes` | `engine/context.py` (`check_card`, `RunView._through`) |
| The prompt of an external coding agent and the last line of its answer | `current().external_prompt_chars`, `current().external_answer_bytes` (the order names it, `echo_last.limit_bytes`; the job script holds it to 4 MiB less 64 KiB) | `agents/external/claude_code.py`, `opencode.py`, `job_script.py` |
| The syntax check of a code setting | `content_chars()` | `graph/syntax_checks.py` |

### One way for a request body

Pydantic's `max_length` is a number fixed when the model is built. `limits.ContentText` is the one type of a content text in a model: the static
`max_length` is the most the setting allows (250,000, so the OpenAPI document states no length that is not true) with a description that names the
setting, and a validator reads `content_chars()` when the model is validated. A longer text is Pydantic's own error, `string_too_long`, with
`String should have at most 150000 characters (the content length, Settings > Personal > Execution, Content length)`: the 422 keeps its shape. A
request is validated inside the request, so it reads the length stored now; a model a run builds (the Artifact node writes a card or a comment)
reads the length the run froze.

### The size word `content`

A manifest writes `max_length: content` for a text setting, and `maximum: content` / `default: content` for a number of characters
(`limits.SIZE_TOKENS`, the way of addendum 1). `Setting.max_length` is read through the descriptor `_Size` like `maximum` and `default`; a *lines* or
*code* setting that names no length takes `content`. The editor's description (`GET /api/node-types`) and the check of a saved value both follow
the setting; at the default sizes every number is the one before, and the node-types golden did not change. A text that is too long now says
its length and the setting: `'code' is too long: at most 100000 characters (the content length, Settings > Personal > Execution, Content length)`;
a one-line text of 2,000 characters is a label and keeps `'NAME' is too long`.

### A length lowered again

Section 3.8 holds, made exact by what the code does:

- **What is stored is read as it is.** No reader checks a stored text: a card, a comment and a field value are read whole. An agent's
  configuration is validated when it is read from the database (`AgentConfig.loads`), so it is validated with `limits.STORED`, a context in which
  `ContentText` checks nothing; a stored prompt longer than the length in effect is read, shown, frozen and sent whole.
- **A write that sends a text is held to the length in effect.** A request that sends a text longer than the length in effect is refused with
  the sentence above, even when the text is the one stored (the model does not know what is stored); nothing is changed by the refused write. A
  write that does not send the text is never refused for it: a card's title, a comment's neighbours, a node setting of another key
  (`merge_config` checks the keys sent).
- **Field values are merged with what is stored**, so the service tells the check which values are kept: a value equal to its stored one is
  not held to the length in effect, and all values together may stay as large as they were (`validate_values(..., kept=)`). The definitions of
  the fields are sent as a whole list: a definition sent again as it was stored is not held to the length in effect (`check_definitions(...,
  kept=)`). Before this, changing one field of a card would have been refused because another one was longer than the lowered length.
- **A run holds what flows through it to the length it froze.** A stored text longer than that, mapped into a typed text input or written by a
  node, fails that node with the sentence that names the setting; the stored text stays whole. Never cut.

### The rules

The rules of 3.6 that involve C were already in `check` (R2, R3, R4 hard, R3b, R4's margin and R7 notes, R6 and R9 tested); this addendum adds
none. What stays fixed and must still hold one text of the most length is checked by a test: the first row of an SQLite or Postgres query
(1 MiB and 4 MiB of UTF-8), a carried result (R6), and the last line of an external agent (the order may name up to 4 MiB less 64 KiB, which holds
12 × 250,000 + 64 KiB).

### Descriptions (open point 6 of the inventory)

The description of an agent (2,000), of a pipeline or action (1,000) and of a guard (500) do not go to a model as a prompt or as the description
of a tool: `agents/tools.py` tells the model the description of a tool node (its setting `description`, `max_length: content` now) or of an MCP
server's tool. They stay labels (class 1.J of the inventory) with their lengths. The *Description* of a Script node (1,000) is for the people who
read the pipeline and stays too.

### What is left for the browser (card #632, WP3b)

- The browser reads the length stored now from `GET /api/settings/run-limits` (`content_max_chars`, `content_max_chars_bounds`), the length of a
  node setting from `GET /api/node-types` (`max_length`, `maximum`, `default`, already resolved), and the assistant's window from
  `message_max` of `GET /api/settings/assistant/options`.
- The three Jinja globals (`body_max_length`, `comment_max_length`, `prompt_max_length`, `i18n/web.py`) are still set once at the start, and seven
  constants in JavaScript still say 100,000: at a raised length the browser stops typing at 100,000 while the server takes more. WP3b reads them
  per request and adds the field.
- Help texts that say *100,000 characters* (the Artifact node's *Characters per comment*, the API reference's sentences that now say "the content
  length") are true at the default; WP4 brings the handbook and the help texts to "the content length, 100,000 unless raised".

### Tests

`tests/test_size_limits_content.py`: for each kind of place (seven request bodies through the API, five request models, the MCP server, the
description and the check of node settings, a mapped input, typed values and the answer format, a change of the Artifact node, the budgets that
follow, an external agent's prompt and answer line, the fixed bounds near C) 100,000 pass and one more is refused naming the setting; at
`content_max_chars = 150000` stored, 150,000 pass and one more is refused; eight readers in a run read the length the run froze while the setting
is lowered; a body of 150,000 characters goes from the API through a run into a comment and to the model whole; after lowering, stored content is
read whole, an agent with a longer prompt runs with it, a change of something else is taken and a write of the long text is refused. The owner's
guards `tests/test_content_standard_limits.py` and `tests/test_content_standard_carrying.py` walk their places at the standard and at a raised (or
the most) length; no expectation was weakened.

Changed on purpose, because a sentence now names the setting: `tests/test_artifact_node_create.py` (a comment too long),
`tests/test_artifact_change_list.py` (two anchored sentences), `tests/test_field_coerce.py` (two anchored sentences),
`tests/e2e/test_execution_nodes.py` (the alert of a code setting). Three tests that shrank the card's bound by patching
`context.CARD_LIMIT_BYTES` now patch the run's bound (`RunLimits.card_bytes`): `tests/test_card_is_current_in_run.py` (two),
`tests/test_card_source.py`. Three handbook tests that read the raw manifests resolve `max_length: content` like the other size words
(`test_handbook_examples_data_nodes.py`, `_passing_data.py`, `_integration_nodes.py`). The routes golden was written again (the OpenAPI states
the ceiling 250,000 and names the setting); the node-types, agent-tools and MCP goldens did not change.

## Addendum 4 (2026-12-12, card #647, WP3b of card #632): the content length in the browser, and as a field

### The field

*Settings > Personal > Execution*, column **Sizes**, first field: **Content length** (`content_max_chars`, characters, 100,000 to 250,000,
default 100,000; the owner's field, *one field is enough*). It is the same component, layout and Save as the two fields of addendum 1
(`components/settings_field.html`, `settings/run-limits-panel.js`, `run-limits-model.js`): a Save sends it only when it changed, a bound or a
rule the server refuses is said at the field with the server's sentence. Its help says, in plain words, what counts as content (the text of a
card, a comment, an answer, the prompts of an agent, a message to the assistant, the text settings of nodes), that a change applies at once to
the texts saved and to the executions that start from now on while a running one keeps its length, that lowering cuts nothing, and that a page
already open takes the new length when it is loaded again. The `notes` of `GET` are shown below the column as before.

### Lowering warns with the count

`limits.check()` had no count of stored content (the inventory assumed one). `GET` and `PUT /api/settings/run-limits` now give `long_texts`:
the lengths of the saved texts longer than the standard (100,000), by kind (`cards`: a card's body; `comments`; `agent_prompts`: the user and the
system prompt of an agent's draft; a published version never changes again and is not counted), longest first, measured with SQLite's `length`
(characters, as the check counts them; `limits.long_texts`). Since the field can never go below the standard, these are all the texts any value
of the field can leave longer, so the form counts them for the value being typed, before it is saved: *3 saved texts are longer than 100,000
characters (1 card, 1 comment, 1 agent prompt). They stay whole and readable, nothing is cut; to save one of them again, shorten it or raise the
length.* The warning stays while such texts exist. No confirmation is asked (the inventory decided: lowering is allowed, it warns with the
count); the server refuses nothing for it (3.8, addendum 3). At the standard length nothing can be longer, so the list is empty.

### One source in the browser

Every page carries the length stored now in one data block, `<script type="application/json" id="size-limits">{"content_max_chars": …}</script>`
(`templates/base_bare.html`; the Jinja global `size_limits_json` of `i18n/web.py` reads `limits.content_chars()` when the page is rendered, so a
request reads the value stored now through `limits.InEffect`). `static/js/limits.js` is its one reader (`contentChars()`, read once per page;
no block or anything below the standard gives the standard). The block was chosen over `GET /api/settings/run-limits` because the places that
need the length are synchronous (an input's `maxLength` set while a control is built) and one request per page for a number is a cost with no
gain. The three Jinja globals `body_max_length`, `comment_max_length` and `prompt_max_length`, set once at the start, are gone: their only users
were the three `maxlength` attributes below.

| Place | Before | Now |
|---|---|---|
| A card's text (`create_task_modal.html`, through `form_modal.html`) | `maxlength="{{ body_max_length }}"` | `content: True` → `data-content-text`, no `maxlength`; the counter (below), checked in `FormDialog.validate` |
| The comment box (`comments_panel.html`) and the editor of a comment (`tasks/comments-tab.js`) | `maxlength="{{ comment_max_length }}"`; the editor none | `data-content-text`, the counter, checked before sending |
| The user and the system prompt of an agent (`regions/agent_editor/prompts_panel.html`, `agents/editor-page.js`) | `maxlength="{{ prompt_max_length }}"` | `data-content-text`, the counter, checked in `save()` |
| The value of a text field of the Artifact node (`editor/setting-controls.js`) | `CONTENT_CHARS = 100_000` | `contentChars()` |
| A mapped input value (`editor/setting-controls.js`, `editor/mapping-targets-model.js`) | `CONTENT_CHARS`, `INPUT_CHARS = 100_000` | `contentChars()` |
| The value of a row of Edit Fields and the lists (`components/field-rows.js`) | `VALUE_CHARS = 100_000` | `contentChars()` |
| A card field of type text without a maximum (`tasks/field-rail.js`) | `TEXT_FIELD_MAX = 100_000` | `contentChars()` |
| The default or value of a field of an answer format when the server names no length (`components/schema-fields-model.js`) | `LIMITS.extra_chars: 100000` | a getter that reads `contentChars()` |
| What is read as Markdown (`components/markdown.js`) | `MAX_TEXT = 100_000` | `contentChars()` (a longer stored text stays readable: its rest is a plain paragraph, as before) |
| The label of the most length of a text field of the artifact fields (`artifact-fields/fields-editor.js`) | `"Maximum length (default 100000)"` | the length in effect |
| The count of a text node setting (`editor/setting-controls.js` `LinesControl`) | ` (too long)` | ` (too long): the content length, Settings > Personal > Execution, Content length` when its most is the content length |

Left as they are, with the reason: the settings of nodes (`setting.max_length`, `maximum`, `default` from `GET /api/node-types`, already
resolved, addendum 3) and the fields of an answer format the server describes (`field_limits.extra_chars`); the assistant's window
(`message_max` of `GET /api/settings/assistant/options`, `content_chars()`, addendum 3) and its sentence *Message too long* (the handbook page
`assistant-use` quotes it word for word: card #632 WP4); `run_limits.10_to_100_000` (steps, not a text); `observe-model.js` (a number of runs);
the agent's *Tool result limit* fallback 100,000 (`AGENT_TOOL_RESULT_DEFAULT`, ADR-170, not the content length); the mapping picker's *does not
fit* sentence (the most of any setting, not only of a content text).

### The counter, and why a content field has no maxlength

A `maxlength` stops typing and cuts a paste to the limit without a word: the user's text would be cut in the browser, which the owner's rule
forbids (the assistant's window already took no `maxlength` for that reason, card #429). A content field now has none; one component,
`components/content-length.js` (rules in `content-length-model.js`), puts a line under it: from nine tenths of the length on it shows
`140,000 / 150,000 characters`, over the length it shows *The text has 150,001 characters, at most 150,000 are taken (the content length,
Settings > Personal > Execution, Content length). Nothing was cut.* A short text has no line, so the layout of a dialog is what it was. The form
asks the component before it sends (the card dialog through `FormDialog.validate`, the comment box and editor, the agent editor): the line then
becomes an alert, said once, and the field is marked invalid; the agent editor also names the prompt in its save line at the top of the page,
which may be far from the field. Nothing is sent, the text stays in the field. The server checks the same length and has the last word. Characters are
counted as the server counts them (code points: a character outside the BMP is one).

### Goldens

The page shell golden (`tests/test_shell_golden.py`) compares the `<aside>` parts and the stylesheet links of the pages; the block is in
`<head>`, so this change adds nothing to it (it was stale on the integration branch before and is not written again here). The assets golden
(`tests/test_assets_golden.py`, hashes of whole pages and translations) was stale too; this change alters the hashes of every page (the block),
of the translations and of the templates it touched. The routes golden was written again (`long_texts` in the OpenAPI). The node-types,
agent-tools and MCP goldens do not change.

### Tests

`tests/js/content-length-model.test.mjs` (the one source: the block, read once, never below the standard; every switched script imports it and
names no length of its own; counting as the server does; the line and the sentence; when the line is shown; the content fields carry no
`maxlength`), `tests/js/run-limits-model.test.mjs` (the column has three sizes, the content length first and sent only when changed, its refusal
at the field, the count of the saved texts a lower length leaves longer, the warning), `tests/test_size_limits_browser.py` (every page carries the
length stored now at the default and at 150,000 without a restart, the block outside a request, the marked fields, the field first in the column,
`long_texts` measured and unchanged by lowering while every text stays whole), `tests/e2e/test_size_limits_column.py` (at 150,000 a card's
text, a comment and an agent's prompt of 150,000 characters are saved and their counter says so, 150,001 is refused in the browser with the
sentence and nothing is sent; lowering back to 100,000 warns *3 saved texts …* before Save and after a reload, and the card still opens whole).

Changed on purpose, because the content fields no longer carry `maxlength`: `tests/test_agent_editor_slots.py`, `tests/test_card_source.py`,
`tests/test_comments.py` (each pinned `maxlength` with the schema's number; now the marker, no `maxlength`, and the page's block with that number)
and `tests/test_handbook_examples_agents.py` (the template's two prompt fields). `tests/js/run-limits-model.test.mjs` asserted two sizes in the
column; it asserts three.

### Left for card #632 WP4

The handbook and help texts that state 100,000 characters as a fixed fact for a content text, for example `board-and-cards.md` (Body),
`api-cards.md` (body, comment), `agents-mistakes.md` and `node-agent.md` (a prompt; the first still says the editor field holds 20,000),
`agents-run.md`, `assistant-use.md` (with the sentence *Message too long*), and the help of the Artifact node's *Characters per comment*
(`graph/nodes/artifact.yaml`); and the description of `/api/settings/run-limits` beyond the sentence this addendum changed.

## Addendum 5 (2026-12-12, WP4 of card #632): the documentation, and the sizes as built

### As built

What the addenda built, in one place; each addendum has the detail and wins where this summary is shorter.

| Size (`run.*`) | What it is | Default, range | Who reads it |
|---|---|---|---|
| **Content length** (`content_max_chars`) | the longest content text: a card's body, a comment, an answer, the prompts of an agent, a message to the assistant, a text setting of a node, a text input or output of an action, a field of an answer format, an entry of a list | 100,000 characters; 100,000 to 250,000, only raised | every place of addendum 3 through `content_chars()` (a request body through `ContentText`, a manifest through the word `content`, `field_schema`, the fields of an artifact, the Artifact and GitHub nodes, the MCP server, the assistant), the budgets that follow from it (`card_bytes`, `values_bytes`, the prompt and answer of an external agent), and the browser (addendum 4) |
| **Size of a value kept whole** (`value_max_kib`) | the largest value a run keeps whole: a list and its items, a joined or collected text, a Build Context package, the comments an Artifact node reads, the rows of SQLite and Postgres, the data of GitHub, the list of the Workbench, the `data` of a Code node, the whole outputs beside the context, the stored output of a step and of an execution, a mock | 960 KiB; 960 to 2048 KiB | the readers of addendum 1 through `whole_value_bytes()` and `current().full_output_chars`, the store of addendum 2 (`stored_step_chars`, `stored_run_chars`), the mock (`max_mock_bytes`) |
| **Default size of a Build Context package** (`context_default_kib`) | the *Size limit* of a Build Context node that sets none | 960 KiB; 1 KiB up to the size of a value | `context_builder` through `context_default_bytes()` |

- **Where they are set.** *Settings > Personal > Execution*, column *Sizes*, beside the run limits; one Save, `PUT /api/settings/run-limits`, operator only. `check` refuses a change that breaks a rule between the sizes and the operator's limits (R2, R3, R4, R8, R9) with one sentence; the rest are notes.
- **What freezes.** An execution freezes the three sizes with the run limits at its start (`snapshot["limits"]`); every node of it, a called pipeline, a queued start and a guard's action read the frozen values. A request, a page, the MCP server and the background read the values stored now. A snapshot of before gets today's values.
- **What lowering does.** Nothing stored is cut or refused for being longer. A lowered **content length** leaves every stored text whole, readable and runnable; only a new write of a longer text is refused, and a run that maps a longer stored text into a typed text input fails that node with the sentence that names the setting. A lowered **size of a value** leaves a node's larger *Size limit* stored; the run counts the size in effect and says so in the step. A lower **default of Build Context** gives smaller packages that leave older sources out visibly. A *Data storage* limit the user sets below a whole value is his trade of disk space and cuts with a mark; R11 names it.
- **Rule A** (addendum 2): a reference never delivers a cut text or a mark as the value; when the whole value is kept nowhere, the node that maps it fails with the node, the reason and the setting. **Rule B2** (addendum 2): the store never removes the latest step of a node a reference of the frozen pipeline names, so what a later node maps is whole in its step; the bound of the stored outputs counts only what no node maps.
- **What stays fixed** (3.4): the technical budgets of the context, the limits of other systems, the operator's environment (shown read only), the runner's protocol, the defaults of tools at their node, and names, ids, tags and labels, which are not content.
- **What was left.** WP6, one count for the lists (the 50 entries of a list input or output of an action, `field_schema.MAX_LIST_ITEMS`, would follow *Items per list*, 200; rule R14), is a proposal to the owner and not built. R12 (the body limit of a reverse proxy) cannot be checked and is said where the fields are.

### The documentation

- **One sentence per page.** A page states a content length or a size of a value once as the default of its setting and points to the page of the limits (`references-limits`), which names the three sizes and says that 100,000 characters of a content text and 960 KiB wherever they stand in the handbook are these defaults. `passing-data-limits` has the section *The sizes you set*: what each does, the rules between them and what lowering does. `references-settings`, `operation-settings` and `operation-config` name the fields and the operator's limits they are checked against. A sentence that gave a fixed range (*Size limit* 1024 to 983040) names the setting instead; the tables of the limits keep the numbers, which are the defaults.
- **The settings tables of the node pages** (`tools/node_reference.py`) name the setting where a manifest writes a size word: `up to the content length`, `1024 to the size of a value kept whole`, a default `the default size of a Build Context package`, each linked to the page of the limits, instead of the number at the default sizes, which read as a fixed limit. A number setting keeps its number.
- **Help texts of node settings** (`tests/test_node_texts.py`: at most 2 sentences and 220 characters, German a quarter more) say "the content length" instead of 100,000 characters (Build Context *Longest item*, Join List and For Each *Longest item/text*, the Artifact node's *Characters per comment*) and keep the rule; the help of Build Context *Size limit* says where its default is set. Following the owner's rule *values, not storage forms*, the help texts of Edit Fields (*JSON*, *Text*) and of the Hand Over tool (*Size limit*) say what the user gets, that a long value stays whole and is read as its variable or field, not that it is kept in a file of the node or read with `${node:ID.file:PATH}`; the handbook page of each node keeps how the system does it. The German *Text* of Edit Fields said a long text sets no variable, which is no longer true (ADR-140: every field keeps its variable); the German help of the fallback model and provider of an agent kept their third sentence in two.
- **Stale facts found on the way:** the prompt field of the agent editor is the content length, not 20,000 characters (`agents-definitions`, `agents-mistakes`); the Artifact node's message for a comment that is too long names the setting; the guide of the configuration said a loop's *Size limit* is at most 32 KiB.

### Tests

`tests/test_node_reference.py` (a size word is named, not its default; the pin of the Code row follows the new cell), `tests/test_node_texts.py` (green again), `tests/test_handbook_examples_references.py` (the row *Content length* is the bounds of the code; the tab Execution names the fields of the column *Sizes*), `tests/test_handbook_examples_data_nodes.py` (the sentences of Join List and Build Context name the setting; the numbers stay pinned in the tables), `tests/test_handbook_examples_passing_data.py` (the row of a content text). No behaviour changed; the node-types golden changed only in help texts.
