# Extending the application

The extension points that exist today are registries that the built-in parts use exactly as an extension
would ([ADR-014](../architecture/adr/014-building-blocks-and-extension-points.md)):

| Extension point | Registry | Section |
|-----------------|----------|---------|
| A kind of node | a manifest (`graph/nodes/*.yaml`, loaded into `NODE_TYPES` by `graph/node_types.py`), `EXECUTORS` (`engine/executors.py`) | [Add a kind of node](#add-a-kind-of-node) |
| A type of node setting | `Setting.validate` (server), `CONTROLS` (`static/js/editor/setting-controls.js`) | [Add a setting type](#add-a-setting-type) |
| A navigation entry | `SIDEBAR`, `ARTIFACT_RAIL` (`web/navigation.py`) | [Add a navigation entry](#add-a-navigation-entry) |
| A server-sent event | `EventBus.publish`, `EVENT_TYPES` (`static/js/tasks/events.js`) | [Add an event type](#add-an-event-type) |
| A dialog with fields | `form_modal` macro and `FormDialog` | [Add a dialog](#add-a-dialog) |

The table and most sections below are the steps for a change inside this repository. Another
package adds to the application without changing it: a *distribution*, installed next to it and loaded through the entry-point
group `openartifact.distributions` ([Core, distributions and slots](#core-distributions-and-slots); every slot is listed in the
generated [slot reference](../reference/slots.md)). Wording: the UI says artifact, pipeline, stage and action; the code says
`task` for artifact and `graph` for how pipelines and action definitions are stored
([ADR-015](../architecture/adr/015-vocabulary-and-storage-names.md)). Never "workflow". The domain
vocabulary is in the [concepts guide](concepts.md).

All paths are below `openartifact/` unless stated.

## Add a kind of node

Worked examples in the code: the **timer** (`graph/nodes/timer.yaml`, migration `0016_timer_node.py`; its
setting is a column) and the **Code** and **HTTP** nodes (`graph/nodes/code.yaml`, `http.yaml`, `executors.py`,
`code_runner.py`, `http_runner.py`; their settings live in the `config` JSON). Use the second kind as the
model for anything new.

1. **Name the kind.** Add a member to `NodeKind` in `models/enums.py` (`models/__init__.py` re-exports it).
   `NodeKind` is the set of the kinds of distribution 0. The code does not depend on that any more: `NODE_TYPES` and `EXECUTORS` are keyed by
   `str`, `graph.node_types.kind_of(name)` turns a name into a kind (a member, or the plain string of a kind a distribution registered),
   and the request and response schemas accept every kind of the registry (ADR-131, addendum 7). The database no longer lists the kinds (migration
   `0103`, ADR-131 addendum 7). **A kind of another distribution** (one that needs distribution 0) does not edit `NodeKind` or the
   module tables: it contributes to the slots of distribution 0 (`graph/kind_slots.py`, ADR-131 addendum 7): a manifest directory, a
   `NodeManifest` or a list of them to `openartifact.node-manifests`, its executor to `openartifact.node-executors` (key = the kind), a
   rule a manifest names as `check:` to `openartifact.node-validators` and editor functions to `openartifact.node-client-functions`
   (key `<category>.<name>`, value `(category, name)`; the function must exist in the editor, which is JS and not part of the slot).
   The kind then shows in `GET /api/node-types`, in the schemas and in the OpenAPI list, and its executor runs, **in the application that
   was built with that distribution only**. A name that is taken (a kind, a rule, a function) refuses your distribution as a whole (see *When a contribution fails*). The
   `behaviour` stays one of the eight shipped ones. The kind name is a lower-case name of up to 32 characters.
   Such a kind is stored like any other: a node is accepted on write only if its kind is registered in the running registry. A stored
   node whose distribution was removed later is kept and shown as a node of an unknown kind (it cannot run; the check reports it).
2. **Declare it as a manifest** (ADR-054): one file, `graph/nodes/<kind>.yaml`, and a line in `graph/nodes/_menu.yaml`
   (`kinds`, the order every list uses). The server loads it into a `NodeType` at start-up; a manifest that is not valid
   stops the start with its file name and what is wrong. See [A new kind is a manifest](#a-new-kind-is-a-manifest) below.
   `GET /api/node-types` then publishes the kind, and the repository, the connection rules, the settings validation, the "+"
   menu and the editor's card follow it. The editor needs no code for a kind of an existing behaviour.
3. **Migrate only if the schema changes.** Settings stored in `config` (`graph_nodes.config`, a JSON object
   merged and validated per key by `NodeType.merge_config`) need **no** migration, and neither does a new kind: since `0103` the database has
   no check constraint on `graph_nodes.kind` (the registry decides what is stored). A new column or table needs one as before.
   Create migrations with `alembic revision -m "..."` (from the repository root). The model does not declare that
   constraint, so `alembic check` (run by `tests/test_migrations.py`) will not tell you about a missing
   one: the node-creation test for the new kind will. A setting as a column of its own (the way `seconds`
   and `fail_enabled` work) additionally needs a field on `NodeUpdate` / `NodeRead` in `graph/schemas.py`
   and a model change; avoid it.
4. **Execute it.** Only kinds inside action definitions have an executor; the walk through stages and
   pipelines (`RunEngine._walk`) belongs to the engine itself, and a new kind of the main line would need an
   engine change and an ADR. For an action-definition kind, in `engine/executors.py` write

   ```python
   async def _mykind(node: dict[str, Any], limits: Limits) -> NodeResult: ...

   register_executor(NodeKind.MYKIND, _mykind)            # leaves by On Pass / On Fail
   register_executor(NodeKind.TIMER, _timer, by_outcome=False)  # leaves by the single Next output
   register_executor(NodeKind.IF, _if, by_outcome=False)         # leaves by the port the result names
   ```

   `node` is the frozen node of the run's snapshot: `node["config"]` holds every config setting (defaults
   filled in by `effective_config`), `node["seconds"]` the column setting. Return a `NodeResult`
   (`engine/results.py`): `outcome` (`"pass"` or `"fail"`), optional `exit_code`, `output` (text),
   `reason` (a sentence for people, cut at 1000 characters), `data` (a JSON object) and `duration`; use
   `failed("reason")` for a node that could not even start. The engine stores the result as a step, picks
   the port from the outcome (or the one the result names: set `NodeResult.port` to an output of the kind, as the If and Switch
   nodes do, and declare those outputs in the node type; a settings group and `references` on a `Setting` shape the inspector) and carries on; a kind without an executor passes at once through `out` and
   leaves a step without output. Limits the executor needs go through `Limits` (built from `Settings` in
   `Limits.from_settings`): add the setting in `config.py` (with bounds) and a field there, never read
   `os.environ`. Keep new bounds once, in the manifest.
5. **Handle secrets and foreign input safely** if the node runs foreign code, calls the network or uses
   credentials (checklist below). Wrap the work in `_with_secrets(names, limits, run)`; it resolves the
   secrets, registers them for log masking, turns an exception into a plain failure and masks every form of
   the values in `output`, `reason` and `data`.
6. **Draw it in the browser.** In `static/js/editor/node-types.js` add a `NodeView` subclass with
   `static kind` equal to the server's value (and `static icon`, `static size`, `static portLabels` where
   needed) and add it to the list that is passed to `registerView` at the end of the file. Override only what
   differs: `caption(node)` (the line under the name), `portLocal`, `isVisible`, `canFeed` (a mirror of the
   server's `connect_error`), `sections` (the inspector blocks, see `static/js/editor/inspector.js`). A kind
   without a view class uses the base `NodeView`. The inspector draws the settings from the server's
   description, one control per setting type.
7. **Icons only through `templates/components/icons.html`.** Add the SVG to the `icon` macro and the name to
   `icon_names` (base.html renders every icon once into `<template id="icons">`;
   `static/js/components/icons.js` clones from there). No other file contains icon paths. The step list of the
   history needs no list in the browser: the server sends each step's `icon` (`NodeResultRead.icon`, from `step_icon`
   in `graph/node_types.py`: the manifest's `ui.step_icon`, else its `ui.icon`, else its `menu_icon`), and
   `static/js/tasks/history-step.js` draws it. Set `ui.step_icon` only when the step should show another glyph than the card.
8. **Test it.**
   - Server: `tests/test_graphs.py` (create, connect, refuse a wrong connection, settings bounds),
     `tests/test_engine.py` and `tests/test_execution_nodes.py` (a run goes through the node; both outcomes).
     Put the executor's own logic in a module of its own (as `code_runner.py`, `http_runner.py`) with a
     test file of its own.
   - Browser: a flow in `tests/e2e/test_editor.py` or `tests/e2e/test_execution_nodes.py` if the kind has
     its own inspector block.
   - A schema change: `tests/test_migrations.py`.
   - `tests/test_node_kind_completeness.py` must pass: every `NodeKind` is accepted by the migrated database,
     and every kind on a definition's path has an executor (a kind without one would otherwise be passed over as if
     it had passed).
9. **Document it.** The glossary (arc42 chapter 12), the [execution nodes guide](execution-nodes.md) for
   user-visible behaviour, and an ADR if the engine behaviour is new
   ([ADR-021](../architecture/adr/021-execution-nodes-as-executors.md) and
   [ADR-022](../architecture/adr/022-node-settings-as-json-config.md) describe the current model).

### Checklist for nodes that run foreign code, call the network or use credentials

- A node that runs text it did not write goes through the runner (`runtime/policy.py`, `runtime/runner.py`) and never in the application's process:
  a new kind of job is a **profile** of the policy plus, if the container differs, a branch in `container_definition` that only ever makes it stricter. The
  Code node (ADR-118) is the example: `Profile("script", ...)`, the `script` job kind in `runtime/protocol.py`, no network, workspace or secret that a setting can
  turn on, and a test of the container's own boundary (`tests/sandbox/test_script_jobs.py`, the probes) that does not depend on any check inside the process.
  Checks inside the process (a list of modules, an audit hook) are depth: say so in the text, never count them as the boundary.
- A node that runs text it did not write needs the Execute Command node's safeguards or better: a bounded time, bounded
  output, bounded resources, a clean environment (never the application's settings), the process group
  killed on timeout and on cancel. See `engine/code_runner.py` and [Security](security.md).
- A node that calls out must vet the address it connects to, not the one it was given (resolve once, check,
  connect to the checked address), refuse redirects by default and never follow the environment's proxy
  settings. See `engine/http_runner.py`.
- Secrets are referenced by name in the node, resolved at run time by the executor and never stored in a
  snapshot, a log line, an event or a result. Everything the node returns passes through masking.
  See [Credentials](credentials.md). **A setting that takes a secret is a credential field** (`type: credential`) or
  takes only the name of a stored secret (check `secret_name` / `secret_names`); a free text field is never where a
  token is typed. `tests/test_secret_fields_inventory.py` walks every manifest and fails for a setting whose key or label
  says secret, token, password, api key, key or credential that is neither, and for a text setting that does not refuse a
  token shape ([ADR-102](../architecture/adr/102-secrets-only-through-credentials.md)).
- Everything the node returns is untrusted text that ends up in the history and in agents' prompts: it is
  rendered with `textContent`, never as HTML.
- A new node that needs the API token or a secret key must state so in its `help` text and refuse to run
  without it.

### A tool node for an agent: Agent tools or Agent MCP

The "+" menu has two clusters for the nodes that hang below an Agent node (`menu.group` in the manifest, the order of the clusters in `_menu.yaml`, the German titles `nodes.menu.<cluster>`
in `de.json`). **Agent tools** is for a single tool with one task (HTTP Request, Execute Command Tool, Postgres Tool, SQLite Tool, Keenable Search, Hand Over Tool); **Agent MCP** is for a node that brings a collection of
tools from an MCP server (MCP Client, GitHub MCP, OpenArtifact MCP, Tavily Search). Choose by that rule, give the kind a label that reads alike in its group (`<Service> MCP` in Agent MCP), and add the cluster entry to
`tests/js/node-types.test.mjs` and the menu lists of the browser tests only if you add a cluster. A tool node whose model-facing address is the model's own, like the HTTP Request tool (ADR-117), has no setting for what the
model decides and no way to carry a secret: the manifest simply lacks those settings, so the server refuses them (`PATCH` answers 422 "has no setting"); a stored node of an earlier shape is refused at the run and by the check
(`tool_config.http_tool_problem` is the model), never rewritten.

### A web research tool (another search service)

The Tavily Search node (ADR-117) is a thin tool node over the MCP client, like the GitHub MCP node, and a second search service reuses its helper: in `agents/search_tools.py` add a
`SearchProvider` (the kind, the fixed address, the tools of the server that are offered with the arguments the model may pass), list it in `PROVIDERS`; write the manifest
(`graph/nodes/<kind>.yaml`, copy `tavily_tool.yaml`, group *Agent MCP*), a credential type (`credentials/types.py`, with a test in `credentials/testing.py` if one is cheap), the kind in `NodeKind`,
and the migration of the kind check. The key goes as a bearer token only (never in an address); answers are marked by `mark_untrusted`. A service without an MCP server needs a
second runner in `open_toolbox` (REST), built the same way: bounded arguments, cut and marked answers. The stand-in server of the tests is `tests/web_search_support.py`.

## Where a kind may be used: pipeline actions and guard actions

An action definition is for pipelines or for guards (ADR-067). A node manifest says in which: `purposes: [pipeline, guard]` (the
default, both), or `purposes: [guard]` for a kind that only a guard action may hold (a kind with access to internal data). The "+"
menu offers a kind only where it may be used, and the server refuses it anywhere else, so the manifest alone decides. `requires:
<right>` names the right a person needs to use the kind: a hook for planned per-person rights that nothing evaluates yet (today the personal settings decide what one sees and uses); set it when
a kind should be limited later, so the manifest does not have to change then.

### A data source for the SQLite node

The SQLite node reads **data sources** that the application registers by name (`Limits.data_sources`, `engine/sqlite_runner.py`
`DataSource`): a path, the **views a statement may read** (`readable`) and tables or columns it may never read (`denied`). There is no
field for a path in the node. An extension adds a source with its own views; a fixed floor (secrets, credentials, tokens, providers,
settings) holds for every source. List the choice in the manifest's `options` of the setting *Data source* (ADR-068).

## Where a setting goes in the node's dialog

Every setting says where it is shown (ADR-053); the dialog is drawn from that, so a new kind needs no layout code:

| Metadata | Values | Meaning |
|----------|--------|---------|
| `section` | `definition` (default), `behaviour` | The column: what the node *is* (left) or how it *runs* (right: timeouts, limits, failure handling). Two columns appear only when both have something, they stack when the dialog is narrow. |
| `level` | `core` (default), `optional`, `advanced` | How prominent: core is always shown; optional is shown once the node has a value and otherwise offered in *Add setting*; advanced is folded under *Advanced* and open while one of them has a value. A stored default is no configuration, so it does not keep an optional setting open. |
| `inherits` | `None` (default), `"agent"` | Only when a real parent supplies the value (today the agent): the row then shows *Inherited* / *Overridden* / *Not set*, an override is stored only when the user commits a value, and removing it restores inheritance. |
| `group` | any title | Settings of one group stay together: in *Definition* a group folds while unused (If conditions, Switch cases); in *Behaviour* it is a titled block (*Model & Generation*, *Execution limits*). |
| `shown_when` | `{setting, values: [...]}` or `{setting, set: true}`, more conditions in `and: [...]` | The setting is drawn only while the other one has one of the `values` (`null` among them: no value and no default) or, with `set: true`, has a value (not empty or blank text, not an empty list; for a setting that inherits, the agent's value counts when the node has none). Every entry of `and` must hold too. A condition names settings of the kind, one of `values` or `set`; a hidden setting keeps its stored value ([ADR-153](../architecture/adr/153-a-setting-may-depend-on-two-settings-and-a-kind-may-have-two-shapes.md)). |

Use `ON_FAILURE` for "If the node fails" (it is already `behaviour`; in a manifest `use: on_failure` takes the shared one), `GROUP_LIMITS` for timeouts and limits, and
`level="optional"` for anything most nodes of the kind never touch. A kind with something the shared layout cannot draw
(the Agent's choice of an agent and its input mapping) passes it as `extras` to `buildSettings`
(`static/js/editor/settings-layout.js`) and `skip`s those keys; it does not write a layout of its own.

## A new kind is a manifest

A manifest (`graph/nodes/<kind>.yaml`, `schema: 1`) *declares* a kind; it holds no code. `graph/manifest.py` is the schema
(pydantic) and the loader; `python -c "import json; from openartifact.graph.manifest import schema; print(json.dumps(schema(), indent=1))"`
prints its JSON Schema, which an editor can validate a file against.

| Field | Meaning |
|-------|---------|
| `kind`, `label`, `schema` | the `NodeKind` value, the name shown, the manifest version (1) |
| `behaviour` | how the kind connects and is drawn: `plain`, `flow` (a step of an action definition: On Pass / On Fail or branches), `tool`, and the structural `stage`, `action`, `pipeline`, `output`, `switch` |
| `scopes`, `fixed`, `addable`, `chain`, `ending`, `tool`, `links_to`, `default_size`, `reference_keys` | what the base `NodeType` knows (see the table of fields in ADR-054) |
| `pipeline_places` | where a kind of the scope `pipeline` may stand in a pipeline: `stage` (between the actions of a stage) or `line` (between the stages: the If, the Switch and the Timer use both places). A kind that names none is placed by its own rules (the Stage, the Action, the Pipeline node). A kind with the place `stage` is offered by the + of a stage and is made with a `stage_id`; a node of a stage connects only to nodes of that stage or to its End (ADR-168) |
| `guardable` | `true` for a kind that runs as a step of an action: a guard may be attached to such a node (ADR-060 addendum; the node's menu gets a *Guard* entry) |
| `menu` | `{group, order}`: the cluster of the "+" menu and the place in it (clusters and their order: `_menu.yaml`) |
| `ports` | `inputs` / `outputs` with `name`, `label`, `side`, `visible_when` (`{fn: ...}` or `{node: field}`), `label_from`, `repeat` |
| `menu_icon` | the glyph before the name in every menu that lists the kind (the "+" menus); without it the kind's `ui.icon` is used, and a kind must have one of the two (a test checks that it is an icon of `icons.html`). The card keeps its own look: a stage, a pipeline and a timer have no icon on their card but one in the menus |
| `ui` | `icon`, `size`, `port_labels`, `caption` (a template or a function), `block`, `size_fn`, `group_used_fn` |
| `former_settings` | keys an earlier version of the kind had and it no longer has (ADR-117): a node stored with a value keeps it (the check and the run see it and may refuse it), it cannot be written again (422 "has no setting") and `null` clears it. Not drawn by the editor |
| `settings` | the kind's settings: the fields of `Setting` (key, label, type, bounds, default, options, help, `stored_in`, `section`, `level`, `group`, `inherits`, `references`) and `check` |

What is *named*, not written:

- **Rules** (`check: <name>`): `graph/validators.py` (`VALIDATORS`): `url`, `status_spec`, `text_references`, `secret_names`,
  `not_secret`, `sql_query`, `repository`, ... A new rule is Python in `validators.py`, reviewed with the application.
- **The language of a code setting** (`syntax: {by: <select setting>}` or `syntax: {language: <name>}` on a setting of the type `code`): the language its text is checked as by the
  button *Check syntax* and by the check before publishing. The checkers are a register, `graph/syntax_checks.py` (`CHECKERS`, one per language: `python`, `sh`);
  a new language is one `register(language, checker)` and a checker that is a fixed program run in the sandbox (`program_checker`), so no manifest and no other code changes. A manifest that
  names a language without a checker, or a `by` that is no select of the kind, is refused when it is read (ADR-144).
- **Caption templates** (`ui.caption.template`): `{key}` (a setting), `{@field}` (a field of the node), `{key|filter}`,
  `{?flag:text}`; filters `default`, `trim`, `first_line`, `short`, `host_path`, `field_names` (`static/js/editor/caption.js`).
  `Postgres`: `"{?allow_write:changes · }{query|first_line|short|default:no query yet}"`.
- **Functions of the editor** (`static/js/editor/view-functions.js`, `CLIENT_FUNCTIONS` in `manifest.py`): captions, port
  visibility and labels, a size, which dialog groups are open. They exist for the If, Switch and Agent cards.

Two conveniences keep files short. `use: name` takes a setting from `graph/nodes/_shared.yaml` (the fields written beside it
win): `on_failure`, `operator`, `query`, ... A block `{repeat: N, settings: [...]}` (or a port with `repeat`) is written N
times with `{n}` for the number; `first:` holds what only the first copy has (a help text said once).

**A place held in the "+" menu.** Something that is not a kind of node but should already have an entry (*Guard*, before it
exists) is declared under `placeholders:` in `graph/nodes/_menu.yaml`, not as a manifest:

```yaml
placeholders:
- key: guard          # lower case; no kind and no other placeholder may have it
  label: Guard        # shown; a locale file may translate it: nodes.placeholders.guard.label
  icon: shield        # an icon of templates/components/icons.html
  group: Structure    # a cluster of `groups:` above
  order: 3            # its place in the cluster (Stage 1, Pipeline 2)
  scopes: [pipeline, action]   # in which editors it is offered
  soon: true          # shows the "Soon" tag
```

`manifest.read_placeholders()` validates the list (a bad entry is refused with `_menu.yaml` in the message). The editor page
carries it (`data-menu-placeholders`); `addableIn` still lists kinds only, so choosing a placeholder can never add a node: it
shows a notice. To build the feature later, give it a kind or a service of its own and remove the entry.

What a manifest cannot do: run code; add a kind that has no executor; change how a structural behaviour connects. A directory of manifests of another
distribution is loaded through the slot `openartifact.node-manifests` (see step 1 above); it is stored like any other kind.

### A port that is there only with a setting

A port may carry `visible_when: {setting: on_failure, equals: error_output}`: it is shown, and the server accepts a connection at it, only
while the setting has that value (a setting that is not set counts as its default). This is how the error output of a kind works
([ADR-061](../architecture/adr/061-what-a-failure-does.md)): declare the setting once with `use: on_failure` and give the failure
output the `visible_when` above. A select may name the shown text of its options with `option_labels` (the stored value stays what
`options` says); a locale file overrides them with `nodes.<kind>.settings.<key>.options.<value>`.

### The card, the colour and what a node leaves behind

A new kind needs **no CSS and no editor code** to look like the others and to be found by the reference suggestions: the
manifest says it. The card's layout is keyed by the kind's `behaviour` (the editor sets `data-behaviour` on the card), not by
its name; its colour is `ui.color`, the name of a token `--node-<color>` in `static/css/tokens.css` (pick one that exists or add
yours there, built from the lane hues so both themes follow; `tests/test_node_manifests.py` fails for a colour without a token
or one that is a literal); its glyph is `ui.icon` (an icon of `icons.html`). Three more keys:

- `produces_result: true`: the node leaves `output` and `data` in the run context, so it is offered after `${(` in every
  reference field and in the mapping of an agent's inputs. A kind without it (a trigger, an output, a tool) has nothing to
  reference. `result_data: [comments, count]` lists keys of `data` it always leaves (offered as `${(Name).data.comments}`).
  `result_lists: [items]` names those of them that are lists (a subset of `result_data`; card #237, ADR-120): the publish check then knows that `${(Name).data.count.length}` is no number of items,
  and the editor will offer the list, its length and its first item (stage 237-B).
- `produces_files: true`: the node can return text files that later nodes read as `${node:ID.file:PATH}` (ADR-119): the reference list offers `file:` for it and the check before publishing refuses a file reference to a kind without it. A kind that
  returns files sets `NodeResult.files` (checked by the rules of `engine/script_runner.check_files`); the engine's runner keeps them in `run_files` for the execution (`engine/run_files.py`) and the kind needs no table of its own.
- `variables: {setting: sets_variables, format: lines}`: the run variables the node sets are read from that setting
  (`lines`: one name per line; `assignments`: the names before the `=` of `name = value` lines) and offered as `${var.name}`.
- `data_fields: {setting: fields}`: the keys of the node's `data` are the fields the node defines in that setting of the type `fields` (the Hand Over
  Tool's document, ADR-080): each is offered as `${(Name).data.field}` with the field's type and description. The loader refuses a setting that is not
  one of the kind's own of the type `fields`.
- The texts of the mapping explorer: an entry of `result_data` or `result_files` may be `{path: rows, info: "The rows.", type: list}` instead of a bare
  string (both stay valid), `variables` may carry an `info`, and `result_fields` says more about the standard fields `output` and `data` than the general
  text does. `type` is one of `text`, `number`, `flag`, `list`, `object`, `any`. The English text is the manifest's; another language's is the dictionary key
  `nodes.<kind>.values.<path>` with the path as a reference writes it (`output`, `data.usage.total_tokens`, `file:output.md`, `var`).
  `tests/test_node_manifests.py` fails for a kind that declares a value without a text.
- `config_texts: true`: the texts of the node are the configuration of a call or a script (headers, URL, body, a command): the check before a
  publication also looks for a bearer line or a `password=` assignment in them (ADR-101). Without it only a stored value and the known token shapes are
  looked for.
- `runs_shell_command: true`: the node runs a shell command as a child process of the application. The switch of Execute Command (ADR-075)
  covers it: while the switch is off, the editor shows the kind as unavailable with the reason.
- `timed: true`: the flow panel of an execution shows how long a step of this kind took. `ui.step_icon` overrides the
  glyph of its step in the history when it should differ from the card's.

### The texts of a kind

The labels, helps, placeholders, options and ports of a manifest follow one short rule, kept by `tests/test_node_texts.py` for the
English text and for the German overrides (a language may be a quarter longer); the rule and its reasons are in the
[UI catalog](ui-catalog.md#texts-of-a-node). A text that needs more says why in `ALLOWED` of that test.

## Where to check a name

The name of a value a user declares (an input, an output, a field of an answer format, a variable of a Code node) is checked in `openartifact/validation/names.py`
and nowhere else ([ADR-186](../architecture/adr/186-names-of-declared-values-are-checked-in-one-module.md)). To name a new kind of name, add a profile there
and call `names.validate` / `names.check`, or `names.pattern` for a grammar of references; never write a regular expression at the place of use
(`tests/test_name_rules.py` fails when one appears). The editor reads the same profiles from the page (`static/js/validation/names.js`).

## Give a setting a help document

A tooltip is for a sentence. A setting that needs a short read-me (the Code node's script, for example) names a **help document**: `help_doc: <id>` on the setting in the node manifest. Its (i) is then a button that opens an overlay
(`components/help-overlay.js`) instead of a tooltip, and the setting's `help` is not shown. The English text is in `graph/nodes/_help_docs.yaml` (a title and sections: `id`, `heading`, `text` in limited Markdown, optional `example` code and
optional `list`); another language puts `nodes.<kind>.settings.<key>.help_doc.title` and `.sections.<id>.heading` / `.text` in its locale file (`tests/test_i18n.py` checks the names). A `list` is filled from the code so the text cannot
differ from it (`script_modules` is `ALLOWED_MODULES` of `runtime/script_host.py`, grouped in `graph/help_docs.py`; `tests/test_help_docs.py` fails when one is missing or shown without being allowed). A manifest that names an unknown document is refused.

## Add a setting type

A setting is one `Setting(key, label, type, ...)` in a node type. The types are `integer`, `number` (whole or
decimal), `switch`, `text` (one line), `lines` (several lines), `code` (source code, monospace) and `select` (one of
`options`). Settings are bounded by `minimum` / `maximum` (integers and numbers), `max_length` (texts; the default is 2000 for `text` and `content` for `lines` and `code`, the content length a user sets, 100000 by default; a manifest writes `content`, `whole_value` or `context_default` for a size the user sets, [ADR-178](../architecture/adr/178-the-sizes-a-user-sets-are-read-from-one-place.md)) and `options`; `check` is an extra validation function for a text (not sent to the editor;
raise `SettingError`); `placeholder` and `help` are shown in the inspector. `Setting.validate` is the one
place that decides whether a value fits. Using an existing type needs only the `Setting` entry.

A new type:

1. Add its branch to `Setting.validate` in `graph/node_types.py` (and the type to `SettingSpec.type` in `graph/manifest.py`) (and to `describe`, if it publishes more), and its
   default length to `_DEFAULT_MAX_LENGTH` if it is a text. There is no list of type names besides that: a type is
   what `validate` accepts.
2. Add a control class to `static/js/editor/setting-controls.js`: subclass `SettingControl` (or
   `LinesControl`), implement `createInput(value)` (and `read`, `parse`, `hint` if the value is not the
   input's text), and list it in `CONTROLS`. A type the browser does not know is shown as a text field.
3. Test the validation in `tests/test_execution_nodes.py` (or `tests/test_graphs.py`) and, if the control has
   behaviour, in an e2e flow.

## Add a management page

A page that lists definitions (pipelines, actions, agents, guards) is a page script and a manifest, not a new layout (ADR-069):

1. The template has one `<div data-management>` and the stylesheet `management.css` (see `graph_list.html`).
2. The script builds a `ManagementPage` (see the UI catalog, *Management pages*): what an entry is (`itemKey`, `search`, `tagsOf`, `sorts`), what
   a card shows, the chips and the tabs of the panel, and what open, edit and delete do. Selecting, the keys, cards or list, paging (the page size follows the room of the list, ADR-069 §12: a page passes
   no number of entries) and the sheet on a narrow screen come from the component.
3. A tab that is not built is `disabled: true` (greyed). The window that makes or changes an entry is a form manifest (`ui/forms/<name>.yaml`, ADR-065).
4. Show the picture of a graph in the panel (tab Graph) with `GraphPreview` and a scene from `sceneOfGraph(detail, isTool)`; give a new kind of picture a
   function that returns `{columns, links}` rather than a layout of its own.
5. The four existing pages let other distributions add tabs, facts and buttons (`openartifact.lists.*`, see *Extend a page*): a new page of this kind gets the same
   with `loadListParts` (`components/list-parts.js`) and the `columns` and `rowActions` options of `ManagementPage`.

## Core, distributions and slots

[ADR-131](../architecture/adr/131-core-distributions-slots-and-discovery.md). The core (`openartifact_core/`) is a registry and a
page shell with regions; it imports and names no distribution. This application is *distribution 0*
(`openartifact/distribution.py`): it registers itself into the core the way any other distribution does, and is the example to follow.
ADR-131 is closed; the later decisions are [ADR-132](../architecture/adr/132-the-layout-file-arranges-only-arrangeable-slots.md) (the
layout file), [ADR-133](../architecture/adr/133-one-refusal-rule-for-every-slot-and-for-discovery.md) (refusals),
[ADR-134](../architecture/adr/134-a-file-and-a-translation-key-belong-to-one-distribution.md) (files and texts) and
[ADR-135](../architecture/adr/135-the-public-surface-of-distribution-0-is-one-module.md) (the public surface and the versions). Every
slot, its owner, whether the layout file may arrange it and its built-in contributions with their numbers and levels are in the
generated [slot reference](../reference/slots.md). Read [Trust](#trust) and [Registration and the process](#registration-and-the-process)
before you write one.

**A distribution** is `Distribution(name, version, register, core=">=1.1,<2", needs=("other",))`. `core` is the range of the
contract (`CORE_API_VERSION`, today `1.1`) it was written for; the default is `>=1.0,<2`, so state it: a distribution that uses a slot
added after 1.0 (`app.services`, `cli.commands`, the `mcp.*` slots, `events.types`) or the argument `adapt` or `arrangeable` writes
`>=1.1,<2`. It is announced in `pyproject.toml`:

```toml
[project.entry-points."openartifact.distributions"]
openartifact = "openartifact.distribution:DISTRIBUTION"
```

Distributions load dependencies first. A distribution that needs one that is missing, refused or in a cycle, that asks for another
version of the contract, or whose `register` raises, is refused with a logged sentence; its contributions are taken back and the
others stay. An entry point that does not load, or that gives no `Distribution`, is a refusal too (its name, the version of the
package that announces it and the kind of the error, never the error's text). See what happened with `openartifact registry` (or
`--json`) and `GET /api/system/registry`.

**What you see when your distribution is refused.** Every refusal is also a *startup finding* (`distribution_refused`, severity warning, named by your
distribution, its version and the reason): the *System findings* window shows it on the next page until it is acknowledged, `GET /api/startup-findings` lists it
and it is written to the security events. It is gone after the start in which the refusal is gone. A service, middleware, error handler or single route of yours that
cannot be built (a wrong value, a `make(app)` or `(app) -> ...` that raises, a taken service name) refuses **all** of your distribution (no router, service, page or kind of it is
active, the distributions that need yours are refused too) and the application starts without it; the finding names the kind of the error, the text and traceback are in the log. Distribution 0's and the
core's own failures are never left out: the application does not start, with one sentence and the exit code 2. The same rule holds for every slot of the core and for
discovery; the one exception is a migration chain, which stops the run instead (table [When a contribution fails](#when-a-contribution-fails) below, ADR-133).

**Slots.** In `register(ctx)`:

```python
ctx.declare_additive("openartifact.nav", arrangeable=True)     # ids start with the distribution's name; the layout file may arrange it
ctx.contribute("openartifact.nav", "board", entry, order=100)  # key unique in the slot; order is a number
ctx.declare_nested("openartifact.nav", "board")                # the slot openartifact.nav/board, for its sub-entries
ctx.contribute("openartifact.nav/board", "overview", entry2)
ctx.contribute("openartifact.nav", "notes", entry3, order=150) # between Board (100) and Pipeline (200)
```

Additive slots with keys and numbers are the contract.

- Filling a slot another distribution declared requires `needs=("that distribution",)`; the slots of the core are free to all.
- **Order.** `order` is a number; equal numbers are fine. The order of a slot is `(order, distribution name, key)` and never
  depends on discovery; distributions load dependencies first, otherwise by name. It is resolved once at the start.
- **Slots of distribution 0.** Its slots (`openartifact.*`, listed in the [slot reference](../reference/slots.md)) are filled with
  `needs=("openartifact",)`. Its numbers are in **hundreds** (Board 100, Pipeline 200, Executions 300, Settings 400, sub-entries and
  rail likewise): the gaps are room for yours, so take a number between two (150, 250) and keep to hundreds for your own entries
  too. The order rule stays `(order, distribution name, key)`.
- **The public surface and the versions (ADR-135).** What another distribution may import is `openartifact.extension` (the ids of the
  slots of distribution 0 and the types of their values: `NAV_SLOT`, `NavLinkEntry`, `AGENT_TOOLS_SLOT`, `ToolSpec`, `FINDINGS_SLOT`,
  `Finding`, the page-region ids such as `SETTINGS_TABS_SLOT`, ...) and the names of `openartifact_core.__all__`. A name of `openartifact`
  is public only if it is in `openartifact.extension.__all__`; everything else under `openartifact.*` is internal and may change.
  The surface follows the application's version: before 1.0 a minor version may change it, so a distribution pins one minor version
  of the application in its package requirements (`openartifact~=X.Y.Z`) and states the range of the contract (`core=">=1.1,<2"`),
  as the example does. `tests/test_extension_facade.py` checks that the example and the code blocks of this guide import nothing
  else, and that the example's range names the running minor version of the application or the one after it (the release writes the
  application's version into the example's `pyproject.toml`, so it follows by itself). It reads the import
  statements: an import made at run time by name (`importlib`) or a slot id written as a string is not seen.
- **The forms slot.** `openartifact.forms` takes form manifests: a contribution is a directory of `<name>.yaml` files, a `FormManifest`
  or an iterable of them (`ctx.contribute("openartifact.forms", "notes", Path(__file__).parent / "forms", order=500)`, with
  `needs=("openartifact",)`). They appear in `/api/forms` and `/api/ui-layouts/forms/<name>` of that application, after the shipped
  ones; `openartifact.distribution.forms_of(registry)` builds the set once at the start. A name already taken (by a shipped form or
  an earlier contribution in slot order) and a contribution that cannot be read refuse your distribution as a whole (see *When a contribution fails*). The
  settings manifests of the node kinds (`graph/nodes/*.yaml`) are part of the node slots (see *Add a kind of node*, step 1).
- **Routers.** The slot `http.routers` (the core's) takes an `APIRouter` or a factory `(app) -> APIRouter` (also a list of routers),
  e.g. `ctx.contribute("http.routers", "notes", router, order=5000)`. Factories run once at the start, after the services exist, and
  can read `app.state`. The routers are included in the order of the slot and Starlette tries routes in that order: distribution 0
  uses 100, 200, ... (the pages last), so a number below 100 wins every path and one above its last (3700) never shadows its API.
  A router or factory that fails, or that is no router, refuses your distribution as a whole (see *When a contribution fails*). The routes show in `/api/docs`
  of that application only.
- **Lifecycle steps.** The slot `lifecycle.steps` (the core's) takes a `Step(name, start, stop=None)` with async `start(app)` and
  `stop(app)`: `ctx.contribute("lifecycle.steps", "notes", Step("notes", start, stop), order=250)`. Steps start in the order of the
  slot and stop in the reverse order, after the lock of the data directory is taken. Distribution 0 uses 100 (warnings), 200
  (database), 300 (security events), 400 (recovery of runs; its stop shuts the assistant, engine and event bus down), 500 (guard
  views), 600 (handbook), 700 (starts the background tasks, below) and 800 (MCP server): 250 runs when the database is open and the recovery has not
  begun, 900 starts last and stops first. **A failing step of distribution 0 is not cleaned up after**, as before: its error is logged with the name and
  passes on, the steps before it are not stopped and the later ones do not start; only the lock is released. **A failing step or task of yours does not stop the application**: your
  distribution is stopped (its started steps are stopped at once, its tasks cancelled, its later steps never start) and a startup finding
  `distribution_start_failed` says so; your routes and pages are there, because they were built before. A contribution that is no `Step` or `BackgroundTask` refuses your distribution as a whole. The steps show in `openartifact registry`.
- **Background tasks.** The slot `lifecycle.tasks` takes a `BackgroundTask(name, run, enabled=None)`: `run(app)` returns the coroutine
  of a loop, `enabled(app)` (optional) switches it off. They start with distribution 0's step `tasks` (700): after the steps before it,
  before the MCP server is entered. Created in the order of the slot; at the stop (after the MCP server has left) they are cancelled
  **in the same order** and awaited together. A loop must end on cancellation (let `CancelledError` pass). Distribution 0 uses 100
  (storage), 200 (queue watch) and 300 (card sweeper).
- **HTTP stack.** `http.middleware` takes `Middleware(cls, options)` (options a mapping or `(app) -> mapping`) and **the order is the
  order a request meets them: the smallest number is outermost** (distribution 0: headers 100, host check 200, body limit 300,
  cross-site guard 400, access gate 500, audit trail 600). `http.error_handlers` takes `ErrorHandler(exception, make)` with
  `make(app)` returning the handler. `http.routes` takes a Starlette route or `(app) -> route`, added before every router. These three
  **fail closed**: a contribution that cannot be built is never skipped (a missing security middleware must not go unnoticed). Of a *foreign*
  distribution that refuses the whole distribution: the application starts without it (see below); the same in distribution 0 stops the start with the exit code 2.
- **Migrations.** The slot `db.migrations` (the core's) takes a `Chain(name, script_location, version_table, metadata,
  only_model_tables=True, needs=("openartifact",))`: a directory with an `env.py` and `versions/`, **its own version table**
  (never `alembic_version`, which is distribution 0's) and the `MetaData` of its tables. The runner (`openartifact_core.upgrade_all`,
  `python -m openartifact.migrate`) runs the chains in the order of the slot, each after the chains it needs; the `env.py` of
  distribution 0 (`alembic/env.py`) can be run from yours with `runpy.run_path`, it reads the description of the chain from
  `config.attributes`. **A chain never rebuilds, renames or drops a table of another chain**: it may read one and point a foreign key
  at it, nothing more. Prefix your tables with the name of your distribution. Removing a distribution leaves its tables and its
  version table. The start refuses a database in which a chain is behind or ahead of its scripts and says which; `alembic check` of
  distribution 0 ignores your tables. `python -m openartifact.migrate downgrade <chain> <revision>` takes one chain back (refused while
  a chain that needs it has revisions); distribution 0 does not rebuild a table your chain points at without a note. The chains show
  in `openartifact registry`.
- **Assets (ADR-134).** A distribution brings its own texts, templates and static files with
  `contribute_assets(ctx, locales=dir, templates=dir, static=dir, order=1000)` (the slots `assets.locales`, `assets.templates`,
  `assets.static` belong to the core). A text key, a template and a static file (by its relative path) belong to **one**
  distribution: distribution 0 owns all of its own, and among the others the owner is the one earlier in the load order (the ones
  others need first, then by name). A later distribution that brings a key or a path that is owned already is refused as a whole;
  the finding names the distribution, the key or path and its owner. The order number of `contribute_assets`, the layout file and
  the order in which distributions are found decide no conflict; the number only sets the order in which directories are searched,
  which matters for no path two of them have. There is no way to replace a single template, static file or text of another
  distribution. So put your files under your own name (`templates/notes/...`, served as `/static/notes/main.js`) and give your
  keys your own prefix (`notes.board.title`; the texts of a navigation entry are `nav.<key>.label` and `.tooltip`, so name the entry after your
distribution: `nav.notes.label`). A language's name (`_name` in `<code>.json`) stays with the owner, without a
  refusal. Scripts stay files of the same origin (`script-src 'self'`).
- **Layout (ADR-132).** The installation (not a distribution) can set the order with the setting `OPENARTIFACT_LAYOUT`, a YAML or JSON
  file: per slot id a list of keys that come first, in that order; the rest follows by the rule above. The file reaches only an
  **arrangeable** slot: one its owner declared so (`declare_additive(..., arrangeable=True)`; a page region and the regions of the
  shell are, a slot below a contribution is when its parent is). These are the slots of the user interface: the navigation and its
  sub-entries, the rail of the artifact dialog, the regions of the shell and every page region (the header tools and the modules of
  every page among them); the slot reference marks each. An order list or a `hide` entry for any other slot (the middleware, the
  services, the steps, ...) is not applied: the start log warns and the finding `layout_hide_refused` names the slot (*the slot is not
  arrangeable; the layout file arranges only the slots of the user interface*). Names that do not exist are ignored (INFO in the
  log). Without the setting nothing changes. A slot you declare is not arrangeable unless you say so; say so only for parts whose
  order is presentation.

  ```yaml
  openartifact.nav: [board, notes, pipeline]   # Notes right after Board
  openartifact.nav/board: [overview]
  ```

- **Adapt level.** `ctx.contribute(..., adapt="hidable")` says what the layout file may do with your contribution in an arrangeable
  slot: `hidable` lets the layout file hide it; `ordered` (the default) and `locked` do not, and differ in nothing else (the layout
  file may reorder both). In a slot that is not arrangeable the level has no effect. A level binds the layout file only, not another
  distribution (see [Trust](#trust)). Choose `hidable` only for a part whose absence leaves a working page (a tab with its own panel, a
  navigation entry), `locked` for what the installation can not do without.
- **Hiding (the layout file).** Next to the order lists the file takes a `hide` section; `hide` is the one name that is no slot id.

  ```yaml
  openartifact.nav: [board, notes, pipeline]
  hide:
    openartifact.nav: [executions]            # the entry is gone from the sidebar
    openartifact.settings.tabs: [storage]     # the tab and its panel are gone from Settings > Personal
  ```

  Only `hidable` keys of an arrangeable slot are hidden. A `locked` or `ordered` key, a key or slot that does not exist and a slot that
  is not arrangeable are **not applied**: the start log warns and the *System findings* window shows a finding
  (`layout_hide_refused`) that names slot and key. Hiding changes what the pages show; **APIs, permissions and data are unchanged and it is never a
  security control**. The level of every built-in contribution is in the [slot reference](../reference/slots.md); `tests/test_adapt_levels.py`
  pins the locked and the hidable ones of distribution 0 (among the locked: the way to Settings and Credentials, the navigation and the header of
  the shell, the sign-out button, the STOP banner and the system window).
- `openartifact registry` shows for every contribution its number, its resolved position and what decided it (`layout`, `number`
  or `tie-break`), its level when it is not `ordered`, `[arrangeable]` after an arrangeable slot, what the layout hides and what it
  could not apply (*layout hides not applied*, *layout orders not applied*; `--json` and the API keep their schema).
- A duplicate key or an unknown slot: the distribution is refused.

**Regions of the shell.** The core slots `shell.region.navigation`, `shell.region.header`, `shell.region.panels` and `shell.region.windows` take a
`ShellComponent(template, stylesheet="")`; `base.html` includes them in order and links their stylesheets. The main navigation, the page header, the
assistant panel and the global dialogs (`windows`, see below) are components of this application's distribution. No inline script: scripts and styles are files.

**Global stylesheets, scripts and windows.** The core slots `shell.styles` and `shell.scripts` take a
`ShellAsset(url, stage="shell")`; the URL must lie under `/static/` (a contribution of another place is refused with an error), and
the order of the contribution is the order of the links. Name the URL as `/static/...` as shown: the page links it under the build of the static files (`/static/<build>/...`, cached for ever), also for the module of a page part; a file you import from your own module with a relative path resolves under the same build. A stylesheet has a stage: `bare` (every page), `shell` (pages with the shell,
before the stylesheets of the regions' components, the default) or `late` (after them). Scripts are `type="module"` tags after the
windows; the page's own module (`{% block scripts %}`) comes after them. The region `shell.region.windows` takes `ShellComponent`s
too: the dialogs every page carries (`reader`, `help`, `system` of distribution 0). A window of another distribution is checked by
the window rule (`unknown_windows` in `tests/test_window_rule.py`): a manifest window or a named exception. `static/js/main.js`
stays the one global module of distribution 0 and imports this application's own modules; another distribution brings its module
as a `ShellAsset` and its files through `assets.static`. `theme.js` (classic and blocking, against a flash of the wrong theme) and
the `i18n` head part (`components/head_i18n.html`) stay fixed in `base_bare.html`.

**Services.** The services on `app.state` (the event bus, which is the core's, the artifact service, the engine, the MCP app, ...) are the core slot `app.services`.
A contribution is `Service(name, build)`; `build(app)` returns the object that is kept as `app.state.<name>`. The host sets
`app.state.settings` and `app.state.core` first; then the slot is built once, after the registry is frozen, in its order (distribution 0 uses 100,
200, ... in the order the services were wired before). A builder may read every earlier service from `app.state`; what it hands on as a
function may read later ones when it is called. **A service is not optional**: a name that is already on `app.state` (a host attribute or an
earlier service), a name that is no attribute name, a value that is no `Service` or a `build` that raises is a `ServiceError` that names
the distribution and the service: a foreign distribution is refused as a whole, distribution 0's own failure stops the start. `openartifact
registry` shows names, order and owner, never the objects.

```python
ctx.contribute(SERVICES_SLOT, "notes", Service("notes_index", lambda app: Index(app.state.event_bus)), order=2450)
```

**The MCP server (a slot of the core).** The core hosts an MCP server with no function of its own; the sum of the tools the distributions contribute is its scope (ADR-131, addendum 28).
`mcp.tools` takes an `McpTool(name, make, description=None)` (`contribute_tool(ctx, tool, order=...)`: the name, `[a-z][a-z0-9_]{0,47}`, is the key, so a taken name refuses the later distribution): `make(app)` runs once when
the server is built, after the services, and returns the async function with typed arguments (its signature is the input schema, its docstring the description) or `None` to leave the tool out. The order of the slot is the
order of `tools/list`. A distribution that needs only the core can do this; it need not need distribution 0. `mcp.instructions` takes a text (a `str`; anything else refuses
the distribution) that is joined into what the server tells a client.
**The gate rule:** the core has no authentication, so it serves `/mcp` only behind a gate: `mcp.gate` takes a function `(app, asgi_app) -> asgi_app` (`contribute_gate`, `locked`). Every gate applies (the first is outermost), so a gate can only
make the entry stricter; with no gate at all nothing is mounted (fail closed) and `openartifact registry` says `NOT served`. Distribution 0 provides the API-token gate, so an installation with it needs none of its own; a core
without distribution 0 needs a gate of its own before anything can reach the tools.

```python
from openartifact_core import McpTool, contribute_tool

def count_notes(app):
    async def count_notes(prefix: str = "") -> int:
        """How many notes start with the prefix."""
        return 0
    return count_notes

contribute_tool(ctx, McpTool("count_notes", count_notes), order=500)
```

A tool that must also be there for the assistant or the agents is not made twice: give it a `ToolSpec` with the surface `mcp` in `openartifact.agent-tools` (below), and distribution 0 delivers that surface into `mcp.tools`;
the same name in both is refused. Tests: `tests/test_mcp_slots.py`.

**Tools for the assistant, the agents and the MCP server.** Distribution 0's slot `openartifact.agent-tools` (`AGENT_TOOLS_SLOT`) takes a `ToolSpec` (both from `openartifact.extension`): the
key is the tool's name (`[a-z][a-z0-9_]{0,47}`, not one distribution 0 uses), `classification` is `read`, `write` or `run_only`, `surfaces` some of `assistant`,
`agents`, `mcp` (default all three), and `factory(env)` returns the async function with typed arguments, from which every surface derives the same input schema.
You say what the tool is; the surfaces apply the rules: a `write` tool is held back while *Allow writes* is off, is not run in a dry run, spends the assistant's write
budget, is audited and its answer is framed as data in the assistant; a tool cannot mark itself exempt. Your tools come after distribution 0's on each surface (on the MCP surface they are delivered through `mcp.tools`, see above).
A taken name or a spec without function or description refuses your distribution as a whole (a startup finding, see above).

```python
from openartifact.extension import AGENT_TOOLS_SLOT, ToolEnv, ToolFunction, ToolSpec

def list_notes(env: ToolEnv) -> ToolFunction:
    async def list_notes(limit: int = 20) -> dict[str, list[str]]:
        """The notes."""
        return {"notes": []}
    return list_notes

ctx.contribute(AGENT_TOOLS_SLOT, "list_notes", ToolSpec("list_notes", "read", description="List the notes.", factory=list_notes), order=10_000)
```

The example `examples/notes-distribution/` has this tool; `tests/test_agent_tools_slot.py` shows a write tool. On the assistant's settings page the tools of a distribution form a
provider of their own (named like the distribution, without areas). The tools only the MCP server has (stop switch, storage, secrets, guards, observe mode) are contributions of distribution 0 to `mcp.tools`, not to this slot.

**Add an entry from another distribution** (the pattern of `tests/test_core_placement.py`):

```python
from openartifact.extension import NAV_SLOT, NavLinkEntry
from openartifact_core import Distribution

def register(ctx):
    ctx.contribute(NAV_SLOT, "notes", NavLinkEntry("notes", "board", "/notes"), order=150)
    ctx.contribute(f"{NAV_SLOT}/board", "overview", NavLinkEntry("overview", "board", "/overview"))
Distribution("notes", "0.1", register, core=">=1.1,<2", needs=("openartifact",))
```

### When a contribution fails

One rule for every slot of the core, for the slots of distribution 0 and for discovery
([ADR-133](../architecture/adr/133-one-refusal-rule-for-every-slot-and-for-discovery.md)): a contribution of **your** (foreign)
distribution that cannot be used refuses **all** of it (nothing of it is active, the distributions that need yours follow) and is the
startup finding `distribution_refused`; the application starts without it. The same failure in distribution 0 or the core ends the start
with one sentence and the exit code 2. The finding names the kind of the error; the text is in the log. The one exception is a migration
chain (last row): it stops the run.

| Slot | What makes your distribution refused | When it is found |
|---|---|---|
| `app.services` | not a `Service`, a bad or taken name, a `build(app)` that raises | build |
| `http.middleware`, `http.error_handlers`, `http.routes` | a wrong value, an options, `make(app)` or route function that raises | build |
| `http.routers` | a factory that raises or answers with no routers, a value that is neither router nor factory | build |
| `shell.region.navigation`, `.header`, `.panels`, `.windows` | a value that is no `ShellComponent`, a template that does not exist or does not compile | build |
| `shell.styles`, `shell.scripts` | a value that is no `ShellAsset` (a URL outside `/static/` already fails when the `ShellAsset` is made, so `register` raises) | build |
| `settings.env` | a value that is no `EnvSettings`, a prefix off the rule, a claim to be the host, an environment name another model claims, a model that cannot be read (the finding names the field and the kind of the error, never the value) | build |
| `cli.commands` | a value that is no `Command` of its key's name | build; on the command line the refusal is printed on stderr and the other commands still run |
| `mcp.tools`, `mcp.instructions`, `mcp.gate` | a tool that cannot be made or whose name collides, instructions that are no text, a gate that is no function | build |
| `events.types` | a name without your prefix or with `browser=True` (`register` raises), a declaration made around `contribute_event` | load, build |
| a page region of distribution 0 | a part that is no `PageComponent`, a template that does not exist or does not compile | build |
| `shell.region.*`, the page regions | nothing: a template that compiles and fails while a page is drawn is left empty | **draw**: a finding, see below |
| `openartifact.forms` | a directory or manifest that cannot be read, a form name that is taken | build |
| `openartifact.nav`, `openartifact.nav/<key>`, the rail slots | a value that is no navigation entry, a key that is taken, an unknown rail group | build |
| `openartifact.node-manifests`, `-executors`, `-validators`, `-client-functions` | a manifest that cannot be read, a kind name malformed or taken, a rule or function malformed or taken, an executor of no known kind or not callable | build |
| `openartifact.agent-tools` | a taken name, a spec without function or description | build |
| `openartifact.handbook.documents` | a page that cannot be read, an id that does not start with your name, a page that is too large | build |
| `assets.locales`, `assets.templates`, `assets.static` | a missing directory, a locale that cannot be read, a text key, template or static path another distribution owns | build |
| `lifecycle.steps`, `lifecycle.tasks` | a value that is no `Step` or `BackgroundTask` | build |
| `lifecycle.steps`, `lifecycle.tasks` | a `start`, `enabled` or `run` that raises | **start** (lifespan): contained, see below |
| discovery | an entry point that does not load or gives no `Distribution` | load |
| any slot | a failing `register`, a duplicate key, an unknown slot, a missing need, a wrong range of the core | load |
| `db.migrations` | a chain that breaks the rules (a table without your prefix, a version table or directory another chain has, a need that is not contributed, needs in a circle, a value that is no `Chain`) or a revision that fails | **the run stops**, see below |

A step or task that fails at the start cannot refuse the distribution as a whole: the application is built already. Instead its started steps are
stopped, its tasks cancelled, its later steps and tasks never start, the others go on, and the finding `distribution_start_failed` (*did not start completely*) names it. Your routes and pages remain, because they were built before.

**A part that fails while a page is drawn.** A template that compiles and fails only when it is drawn (an include of a template that is not
there, an error in an expression, an undefined value) cannot be found when the application is built. Your parts of the shell's regions and
your parts of the page regions are drawn contained: such a part is left empty, the page answers as usual without it, and the finding
`part_draw_failed` names your distribution, the part (its key and slot) and the kind of the error, once. The part stays empty until the
application restarts. Drawn contained, the part gets the same context as an include (the page's variables, the loop variable such as `component`
or `tab`, `t`, `request`). It covers the part's own template only: a template your part names in its `config` for the page to include (the
panel of a settings tab, the cell of an executions column) is not checked when the application is built and not contained, so when it is
missing or fails, that page answers with an error. Outside the parts nothing is contained this way: a route of yours that raises answers its request
through the application's error handling (500), like any route, and a background task that fails is contained as described above.

**Migrations stop the start.** A failure in your migration chain is never a refusal: `python -m openartifact.migrate` ends with one sentence and the
exit code 2 (`OpenArtifact cannot migrate: <sentence>; nothing was upgraded`, or `...; upgraded before it: <chains>`), and so does the start of the
image. A chain that breaks the rules stops the run before anything is upgraded. A revision that fails while the chains run leaves the chains before it
at their head and the failing chain at its last good revision; the later chains do not run and nothing is rolled back. The start check then reports
the chain as behind (or the rule it breaks), so the application does not start until the chain is fixed or the distribution is removed. Which
distribution is the host is fixed by the application, not by a settings model: a model of yours marked `host=True` is refused when the application is
built (the `settings.env` row above) and changes nothing for the migrations.

Where to see a refusal: the startup findings and `GET /api/system/registry` show every refusal. `openartifact registry` builds the registry without
the application, so it shows the refusals of loading and discovery, not the ones found while the application is built (services, shell, settings,
commands, ...). The text of the error of a failing revision of a foreign chain is logged at debug level only; the sentence names the chain.

### Trust

A distribution is **trusted code**. It runs in the application's process with the application's rights, like a dependency the operator installs:
it can read the settings, the database and the files the application can, and it can do anything the process can. The refusals above and the adapt
levels are consistency checks, not a sandbox: they keep a contribution from being half there and decide what the layout file may change, and they
do not limit what a distribution's code does. The adapt levels and the arrangeable flag of a slot bind the layout file only. Install only
distributions you would install as a dependency. Code that is not trusted (the script of a Code node, the command of an Execute Command node) is a
different matter: it runs through the runtime (`runtime/`), by default in a container of its own on the runner, with none of the application's data
or rights ([Security](security.md#5-execute-command-a-container-per-job-and-its-honest-limits); the `unsandboxed` runtime is for development only).

### Registration and the process

Two rules for every author of a distribution; the reasons and the tests are in
[arc42 chapter 11](../architecture/arc42/11-risks-and-technical-debt.md) (risks 27 and 28):

- **`register` and the build functions run more than once per start** (the `build(app)` of a service, a router factory, the options and
  `make(app)` of the HTTP stack, the `make(app)` of an MCP tool), so they open nothing (no file, connection, socket, thread or task) and
  write no state of the process: they describe and construct. Open resources in a lifecycle step (`lifecycle.steps`) and run loops as a
  background task (`lifecycle.tasks`); those run once, after the last build.
- **One process carries one application.** Some state belongs to the process, not to an application: building an application replaces
  the node kinds, the extra tools, the translations and the template loader with its own, and the database engine is made once and shared
  until it is closed. Do not build two applications with different distributions in one process and expect both to work.

## Example distribution

`examples/notes-distribution/` is a complete, small distribution: its own `pyproject.toml` with the entry point, a navigation entry
(between Pipeline and Executions), a route `GET /notes`, a read tool `list_notes` (the slot `openartifact.agent-tools`), a command `notes-count`
(the slot `cli.commands`), parts of the personal settings, providers, credentials, executions, graph editor, agents list, board and artifact
dialog pages and a module on every page, a page of the handbook, a check of the startup findings, its texts in English and German, and a layout
file. Its [README](../../examples/notes-distribution/README.md) lists every slot it fills (`tests/test_example_distribution.py` compares the list
with what it registers). It imports only `openartifact.extension` and public names of `openartifact_core` and states `openartifact~=X.Y.Z` and
`core=">=1.1,<2"`. Install it into the environment the application runs in, `uv pip install ./examples/notes-distribution`, and restart. Its
requirement names one minor version of the application; the number is in its `pyproject.toml`, and the release of the application
writes its version there, which `tests/test_extension_facade.py` checks. `openartifact registry` then shows what it contributes and that it comes from `notes`.
It is not part of the wheel or the image. Tests: `tests/test_example_distribution.py`, `tests/test_extension_facade.py`.

Names: a distribution is called `[a-z][a-z0-9-]{0,31}` and not like a key group of distribution 0 (`personal`, `run`, `board`, ...); the
tables of its migration chain start with `<name>_` (`-` as `_`). Both are checked when the distribution loads or the chains are read
(`tests/test_naming_rules.py`).

## Extend a page

A page of distribution 0 can have **regions**: slots for a list on the page that a distribution fills with parts (ADR-131, addendum 18). The
[slot reference](../reference/slots.md) lists every page region with its page id, its contract and its built-in parts; `openartifact registry`
shows the same. The sections below describe them page by page.

A part is a `PageComponent(template, stylesheet="", module="", config=None)`: the template that draws it (`""` when the part is only a client module and the server draws nothing), the stylesheet and module it needs
(URLs under `/static/`, from your `assets.static` directory) and a `config`. Your distribution has to need `openartifact`, because the slot is its:

```python
from openartifact_core import PageComponent, contribute_assets

def register(ctx):
    ctx.contribute(
        "openartifact.settings.tabs", "notes",
        PageComponent("notes/settings_tab.html", config={"panel": "notes/settings_panel.html"}),
        order=250,  # between Storage (200) and Execution (300)
    )
    contribute_assets(ctx, templates=TEMPLATES, locales=LOCALES)
```

The template of the tab draws the button (`role="tab"`, `data-tab`, `aria-controls="st-panel-<name>"`), the one named in `config["panel"]` the panel
(`role="tabpanel"`, `id="st-panel-<name>"`, class `st-panel`, `hidden`); the script of the page switches them. A template sees the context of the page: use
`t('your.key')` for texts and import the icon macro with `{%- from "components/icons.html" import icon -%}`. A stylesheet you name is linked on that
page only, after the shell's and before the page's own. A part that is not a `PageComponent` or whose template does not exist refuses your
distribution as a whole (a startup finding). The installation can hide a `hidable` part of distribution 0 (the layout file, above); a part of another distribution cannot be replaced.

**Client modules.** A part with a `module` (a file of your `assets.static` directory, e.g. `/static/notes/settings-tab.js`) is run by the page when it loads
(ADR-131, addendum 20). The module is an ES module whose default export is called with the facade of the slot and your `config` (it must be JSON):

```js
// static/notes/settings-tab.js
export default function (ctx, config) {
  ctx.panel(ctx.key).querySelector("[data-notes-line]").textContent = ctx.t("notes.settings.line", { count: config.count });
}
```

`ctx` has `key` (your part's key), `uiApi` (the version of the facade, `UI_API_VERSION` in `static/js/registry.js`) and what the page offers for its
slot; for `openartifact.settings.tabs`: `panel(key)`, `tabs`, `banner`, `request`, `t`, `root`. The module may return a value; it is kept. A module that
cannot be loaded or throws is logged in the browser console and skipped: the page works without it. The server tells the page about your module in a data
block (`id="page-modules"`) that exists only when some distribution brings a module; no inline script is needed, so the content security policy stays.
A page that builds its own client parts uses `runSlot(slot, { builtins, ctx })` from `registry.js` and keeps the keys of its built-ins equal to the
server's region (a parity test).

**Open check point: the client side of the contract.** The browser side is not pinned like the server side
([ADR-135](../architecture/adr/135-the-public-surface-of-distribution-0-is-one-module.md)): the version `UI_API_VERSION`, the `ctx` facades of the
client slots described on this page and what the failure of a foreign module does in the browser. What exists today: the server and the client
carry the same `UI_API_VERSION` (`tests/test_page_modules.py`); `tests/js/registry.test.mjs` runs a foreign module in its place with `ctx` and its
config and skips one that does not load, throws or has no default export; the parity of built-in keys and the facades of single pages are tested in
`tests/js/*-parts.test.mjs`, `tests/test_*_slots.py` and the browser tests `tests/e2e/test_*_slots.py`. Not verified: that a facade keeps its
members between versions (no test lists the members of each `ctx` against a contract), what `UI_API_VERSION` promises and when it changes, and that
a foreign module that misbehaves without throwing (an endless loop, a change to elements of the page it does not own, an unhandled rejection
later) leaves the page working.

Example: `examples/notes-distribution/` (a Notes tab with a module, a module that runs on every page, and a tile, a filter, a column, a row action and a flow register on the executions pages); test `tests/test_example_distribution.py`.

### The header and the modules of every page

**The shell as a region (ADR-131, addendum 24).** Two slots of distribution 0 belong to the page id `shell`, which every page with the shell has:

| Slot | What a part is | Built-ins |
|---|---|---|
| `openartifact.shell.header-tools` | a button (or a form around one) at the right of the page header: a template, and optionally a module `export default (ctx, config)`; ctx is `{t, request}` | `language` 100 and `theme` 200 (hidable), `signout` 900 (locked) |
| `openartifact.shell.modules` | a module only (`PageComponent("", module=...)`) that runs once on every page with the shell; ctx is `{t, request}` | `stop-banner` 100 and `system-overlay` 200 (locked), `notifications` 250 and `assistant` 300 (hidable) |

```python
ctx.contribute("openartifact.shell.header-tools", "notes", PageComponent("notes/tool.html"), order=150)   # between language and theme
ctx.contribute("openartifact.shell.modules", "notes", PageComponent("", module="/static/notes/everywhere.js"), order=400)
```

A tool's template draws one element and sees the context of the page (`t()`, the icon macro, `auth_enabled`). A stylesheet of a tool is linked on every page with the
shell. The header itself (`page-header` of the core's region `shell.region.header`) stays one locked component of distribution 0; the tools are a region *inside* it,
so the core stays neutral. The page tells the browser about foreign modules and about hidden parts in the data block `id="page-modules"`; distribution 0 alone has none.

**Hiding the assistant.** The assistant is three things, hidden one by one: its module (`openartifact.shell.modules: [assistant]`), its panel (`shell.region.panels: [assistant]`) and its
entries in the navigation (`openartifact.nav: [assistant, div-assistant]`). This hides its **user interface only**: the API (`/api/assistant/...`), the agent tools, the MCP server and its
settings stay. A page that lets the assistant read its screen (the board, the editor, the agent editor) still loads the screen reader of the assistant's module, so the assistant can be asked
about that page through the API. `main.js` and the page scripts tolerate a hidden assistant (no console error; `tests/e2e/test_shell_slots.py`).

### The executions page and the flow of one execution

Five more regions (ADR-131, addendum 21), each a page region with a client slot: you give a `PageComponent` (the markup) and a `module` (what it shows and
does). Distribution 0's own parts are the built-ins (orders in hundreds; your number puts a part between two of them).

| Slot (page) | Built-in keys | Your template draws | Your module (`export default (ctx, config)`) returns |
|---|---|---|---|
| `openartifact.executions.summary` (`executions`) | `running` 100, `failed_24h` 200, `done_24h` 300, `total` 400 | a `button.ex-count` with `data-summary=<key>` and a `[data-summary-value]` | `{ filters: {status: [...], range: "24h", ...}, value(summary) }`: the filters a press applies (the fields of `Filters`) and the number shown (default `summary[<key>]`) |
| `openartifact.executions.filters` | `search` 100, `pipeline` 200 (place `bar`), `status` 300, `started_by` 400, `kind` 500, `ended` 600, `started` 700 (place `panel`) | a `fieldset.ex-group` with inputs `name=<query parameter>` (checkbox, radio, text or select); `config["place"]`: `bar` or `panel` (default) | `{ params: ["name"], mayInclude(execution, values) }`: the parameters it owns (kept in the address, sent to the list call as repeated parameters) and, optionally, whether an execution that an event brings may match |
| `openartifact.executions.columns` | `select` 100, `status` 200, `artifact` 300, `number` 400, `pipeline` 500, `time` 600, `duration` 700, `origin` 800, `steps` 900, `note` 1000, `actions` 1100 | the header `<th scope="col">`; `config["cell"]` names a template with the row cell `<td class="ex-row__<key>" data-column="<key>">` (also `data-label` for the phone layout) | `{ fill(cell, execution) }`, called for every row, again when it changes |
| `openartifact.executions.row-actions` | `stop` 100, `delete` 200 | one `<button data-row-action="<key>">` (no whitespace around it: the buttons sit in one cell) | `{ fill(button, execution), run(execution) }`: fill hides, disables or labels the button; run is a press (not on a disabled one) |
| `openartifact.execution-flow.panels` (`execution-flow`) | `overview` 100, `trace` 200, `context` 300 | the tab (`role="tab"`, `data-tab=<key>`, `aria-controls="ef-tabpanel-<key>"`, `aria-selected="false"`) and, from `config["panel"]`, the panel (`div.ef-tabpanel#ef-tabpanel-<key>[role=tabpanel][hidden]`) | `{ render({ execution, visit, selected }) }` every time the panel is drawn; `#<key>` in the address opens the register |

The facade `ctx` (version `UI_API_VERSION`, 1; plus `key` and `uiApi` as everywhere): `t(key, params)` and `request(url, options)` in every slot,
`reload()` for the row actions (read the list again), `panel(key)` (the element of a register's panel) and `show(key)` (open a register) for the flow's panels.
`execution` is the row of the API's list (`id`, `number`, `status`, `started_at`, `step_count`, `task {id, number, title}`, ...) or, on the flow page, its
execution. A filter's parameter is only sent: the list endpoint ignores parameters it does not know, so your distribution brings the router that serves it.
A part that fails (to load, or later in `fill`, `run`, `value`, `mayInclude`, `render`) is logged and skipped; the built-in parts and the others go on.

```python
ctx.contribute(
    "openartifact.executions.columns", "notes",
    PageComponent("notes/executions/column.html", module="/static/notes/executions-column.js",
                  config={"cell": "notes/executions/cell.html"}),
    order=1050,  # after Note (1000), before the buttons (1100)
)
```

```js
// static/notes/executions-column.js
export default (ctx) => ({ fill: (cell, execution) => (cell.textContent = ctx.t("notes.executions.none", { number: execution.number })) });
```

**More regions on the settings pages (ADR-131, addendum 23).** The same way (a `PageComponent`, your distribution needs `openartifact`):

| Slot | Page | What a part is | Built-ins |
|---|---|---|---|
| `openartifact.settings.sections` | Settings > Personal | a block at the end of a tab's panel; `config={"tab": "<tab key>"}` names the tab | `storage-database` 100, `handbook` 200 (hidable) |
| `openartifact.providers.sections` | LLM providers | a block above the dialogs | `providers` 100 (ordered) |
| `openartifact.providers.row-actions` | LLM providers | a module only: `export default (ctx, config) => provider => button` (no template: `PageComponent("", module=...)`) | `test`, `refresh-models`, `edit`, `delete` (ordered) |
| `openartifact.credentials.sections` | Credentials | a block above the dialogs; **additive only**, the built-in `credentials` is locked, no module is run | `credentials` 100 (locked) |
| `openartifact.handbook.documents` | the handbook of the assistant | data: a `Path` to a directory of `<id>.md` pages; ids start with `<your name>-` | none |

```python
ctx.contribute("openartifact.settings.sections", "notes", PageComponent("notes/block.html", config={"tab": "assistant"}), order=300)
ctx.contribute("openartifact.providers.row-actions", "notes", PageComponent("", module="/static/notes/provider-action.js"), order=500)
ctx.contribute("openartifact.handbook.documents", "notes", Path(__file__).parent / "handbook")   # notes-overview.md
```

The facade of the provider row action is `{t, request, banner, reload, icon, tool, act}`; `tool(text, glyph, onClick)` makes the button the built-in actions use.
The pages of the handbook are written by the next *Update handbook* (Settings > Personal > Assistant), together with the repository's; a page that cannot be read,
whose id does not start with your name or that is too large refuses your distribution as a whole. The layout file may hide the `hidable` built-in blocks
(`hide: {openartifact.settings.sections: [handbook]}`); the credentials page and the built-in row actions cannot be hidden (a `layout_hide_refused` finding).
The scripts of these pages do nothing for a block that is not there. Credential types are not a slot.

Example: `examples/notes-distribution/` (a Notes tab with a module); test `tests/test_example_distribution.py`.

**The list pages, the agent editor and the system window (ADR-131, addendum 25).**

| Slot | Where | What a part is | Built-ins |
|---|---|---|---|
| `openartifact.lists.tabs` | the detail panel of Pipelines, Actions, Guards, Agents | a module only: `export default (ctx, config) => entry => ({label, render(body, entry), disabled?}) \| null` (no template) | `<list>.overview`, `.graph` (hidable), `.versions` (locked), `.changes` (locked), `.usage` (hidable), `.preview` (guards, hidable) |
| `openartifact.lists.columns` | the line of facts on a card or row | a module only: `entry => string \| Node \| null` | `<list>.nodes`, `.used`, `.engine`, `.use` |
| `openartifact.lists.row-actions` | the buttons of a card or row | a module only: `entry => ({icon, label, run(entry)}) \| null`, drawn after the pencil and the bin | `<list>.edit`, `<list>.delete` |
| `openartifact.agent-editor.tabs` | the agent editor | a tab button, `config["panel"]` its panel (like the settings tabs; ids `ag-tab-<key>`, `ag-panel-<key>`) | `prompts` 100, `inputs` 200, `limits` 300 (ordered), `versions` 400 (locked) |
| `openartifact.agent-editor.sections` | the side column of the agent editor | a block (a `section.ag-card.glass`) | `status` 100, `options` 200 (ordered), `quick-test` 300 (hidable) |
| `openartifact.system.sections` | the system window, on every page with the shell (page id `shell`) | a section element `data-system-section=<key>` (hidden) and a module that returns `{items: [{id}], load(), render(), onEvent?, acknowledgeOnClose?, closeAcknowledges?}` | `executions` 100, `findings` 200 (both locked) |
| `openartifact.system.findings` | the startup findings | data: a check `check(context) -> iterable of Finding` | `unknown-settings`, `security`, `runner-directory`, `distributions-refused`, `layout-hide` (locked) |

The four lists are one component (ADR-069), so each list slot is **one** slot for all four: `config={"lists": ["agents"]}` names the lists a part is for (none:
all of them); built-in keys are `<list>.<name>`. The facade of a list module is `{t, request, list, reload}`; one that fails to load or throws is logged and
skipped. The facade of an agent editor module is `{root, agentRef, tabs, t, request, panel(key)}`. A system section gets `{t, request, window: {ready(), changed()},
section(key)}`: `ready()` is false in the first moments after the window opened (a click that was not meant), `changed()` tells the window to draw again. The
window opens for your section like for the others, closes when none has anything left, and the close button never acknowledges yours unless it says
`closeAcknowledges: true`.

```python
from openartifact.extension import FINDINGS_SLOT, LISTS_COLUMNS_SLOT, CheckContext, Finding
from openartifact_core import PageComponent

ctx.contribute(LISTS_COLUMNS_SLOT, "notes",
               PageComponent("", module="/static/notes/agent-column.js", config={"lists": ["agents"]}), order=150)

def folder_missing(context: CheckContext):         # context: settings, names, registry
    if not (context.settings.data_dir / "notes").is_dir():
        yield Finding("folder_missing", "notice", "notes", "The folder for notes does not exist yet.")
ctx.contribute(FINDINGS_SLOT, "notes-folder", folder_missing, order=1000)
```

A check runs at every start and when the findings are collected again. What it makes is stamped with your distribution (code `notes:folder_missing`, the sentence
begins "The distribution notes reports:", at most 50 per check); a check that raises, or returns something that is not a `Finding`, is **isolated**: it is one
warning finding `notes:check_failed` and the start goes on. The finding shows in the window under the generic headline with your sentence (a text key for a
headline is distribution 0's). The built-in tabs `versions` and `changes` of every list and the `versions` tab of the agent editor are the trail of what was
published and the audit trail: they are `locked`, as are the system sections and checks of distribution 0. Of the list parts only the tabs `graph`, `usage` and `preview` are hidable (the page leaves out a tab that is not in the plan); the facts and buttons
are drawn by the page and stay `ordered`. `quick-test` is hidable and the editor's script does without it.

Example: `examples/notes-distribution/` (a column on the agents list, a check); tests `tests/test_list_slots.py`, `tests/test_agent_editor_slots.py`,
`tests/test_system_slots.py`, `tests/js/list-parts.test.mjs`.

**The board (ADR-131, addendum 27).**

| Slot | Where | What a part is | Built-ins |
|---|---|---|---|
| `openartifact.board.toolbar` | the strip above the lanes | a template that draws one element of `<div class="action-row action-row--slim">`, optionally a module (facade `{board, toolbar, t, request}`) | `search` 100, `add-lane` 200 (hidable), `menu` 300 |
| `openartifact.board.menu` | the board's options menu | a module only: `export default (ctx, config) => () => item \| item[] \| null`, `item = {label, icon?, onSelect()}`, called each time the menu opens | `fields`, `reorder-lanes`, `archive` (hidable), `settings` |
| `openartifact.board.card-parts` | inside a card | a module only: `(ctx, config) => (task, card) => chip \| chip[] \| null`, `chip = {text, tone?, hex?, title?}`, drawn after the card's own chips | `chips`, `marks` (hidable) |
| `openartifact.board.card-actions` | the corner of a card | a module only: `(ctx, config) => task => ({icon, label, run(task)}) \| null`, drawn as a button of the card's icon row, left of the watch icon, the pin and the bin (ADR-131 addendum 31) | `delete` (hidable) |
| `openartifact.board.lane-tools` | the menu of a lane | a module only: `(ctx, config) => lane => item \| item[] \| null`, `lane = {id, title}` | `rename`, `delete` (hidable), `settings` |
| `openartifact.board.windows` | the windows of the page | a template that draws one window (a `<dialog>` of the shared macros) that the script opens by its id | `add-lane`, `card-rules`, the delete and rename questions, `answers`, `fields` (hidable) |

The board draws many cards, so **a card part is a function, not a module per card**: your module is imported once when the page loads, `ctx` is `{board, t, request}`
plus `key` and `uiApi`, and the function it returns is called for every card that is drawn (and again when the card changes). Keep it cheap: no `import()`, no request,
no search of the DOM. A part that throws is skipped for that card and logged. Nothing on the board is `locked`; the layout may hide the `hidable` built-ins
(`hide: {openartifact.board.card-parts: [chips]}`): a hidden bin also takes the Delete key with it, a hidden `fields` window takes its menu item, and the page scripts do
nothing for a part that is not there (hiding is a view, never a permission). There is no slot for the page wiring of `tasks/main.js` and none for bulk actions (the board has no bulk bar).

```python
ctx.contribute("openartifact.board.card-parts", "notes", PageComponent("", module="/static/notes/card-chip.js"), order=300)
ctx.contribute("openartifact.board.menu", "notes", PageComponent("", module="/static/notes/board-menu.js"), order=350)
```

```js
// card-chip.js: planned once; the returned function is called per card
export default (ctx) => (task) => (task.number % 5 === 0 ? { text: ctx.t("notes.board.chip"), tone: "blue" } : null);
```

Example: `examples/notes-distribution/` (a chip, a menu item); tests `tests/test_board_slots.py`, `tests/js/board-parts.test.mjs`, `tests/e2e/test_board_slots.py`.

For a distribution 0 page you migrate yourself: pick a list, move each item's markup verbatim into `templates/regions/<page>/<key>.html` (trim with
`{%- -%}` so the HTML stays byte-identical), put the contributions into `openartifact/ui/regions/<page>.py` with `contribute(ctx)`, call it from `register()`,
and have the route pass `page_id=...`.

### The artifact dialog, the card rules and the artifact fields

**Five slots (ADR-131, addendum 29)** of the page id `board` (the dialogs are windows of the board). Your distribution needs `openartifact`.

| Slot | Where | What a part is | Built-ins |
|---|---|---|---|
| `openartifact.artifact-dialog.tabs` | the tabs of the artifact dialog | a template drawn twice (`dialog_piece == "tab"`: the button, `"panel"`: the panel with the id the button names), optionally a module `(ctx, config) => (task, panel) => void` called when a saved card is shown | `details` 100, `comments` 200, `history` 300 (locked) |
| `openartifact.artifact-dialog.sections` | the blocks of the Details tab | a template that draws one block (put `data-artifact-section="<key>"` on it for a module's `element`), optionally a module `(ctx, config) => (task, element) => void` | `title` 100, `labels` 200 (hidable), `body` 300, `warning` 400 (hidable) |
| `openartifact.artifact-dialog.footer` | the footer of the read-only view | a template that draws one element of `<footer class="modal__footer">` | `start`, `close`, `edit`, `comments-send` |
| `openartifact.card-rules.tabs` | the tabs of the card rules window | a template drawn twice like a dialog tab; the button carries `data-tab` | `rules` 100, `states`, `labels`, `sorting`, `header` (hidable) |
| `openartifact.artifact-fields.field-types` | the type of a field in the fields editor | a module only, additive: `(ctx, config) => {value, label, base, preset?}` | none |

A field type is a preset of a built-in type: `base` is one of `text`, `number`, `boolean`, `single`, `multi` (the kinds of the server are the core's) and `preset` names settings
(`max_length`, `min_value`, `max_value`, `integer_only`, `default`, `options`). A saved field shows its base type. The rail of the dialog is its own slot
(`openartifact.artifact-dialog.rail.<group>`). `ctx` is `{dialog, t, request}` for the dialog's modules, `{t, request}` for a field type. The Save of the form is the shared form
footer and is not part of the footer region. The layout may hide the hidable parts; the History tab is `locked`, Details and Comments are `ordered`.

```python
ctx.contribute("openartifact.artifact-dialog.tabs", "notes", PageComponent("notes/dialog_tab.html", module="/static/notes/dialog-tab.js"), order=400)
ctx.contribute("openartifact.artifact-fields.field-types", "notes-percent", PageComponent("", module="/static/notes/field-type.js"), order=100)
```

```html
{% if dialog_piece == "tab" %}<button type="button" class="task-tab" role="tab" id="artifact-tab-notes" data-tab="notes"
        aria-controls="artifact-panel-notes" aria-selected="false" tabindex="-1">{{ t('notes.dialog.tab') }}</button>{% else %}<div class="modal__body" role="tabpanel" id="artifact-panel-notes" aria-labelledby="artifact-tab-notes" hidden>...</div>{% endif %}
```

Example: `examples/notes-distribution/` (a tab, a field type); tests `tests/test_artifact_dialog_slots.py`, `tests/js/dialog-parts.test.mjs`, `tests/test_example_distribution.py`.

### The graph editor

**Six slots (ADR-131, addendum 26)** of the page id `editor` (`/pipelines/<x>`, `/actions/<x>`). Your distribution needs `openartifact`; distribution 0's own parts are the built-ins (orders in hundreds).

| Slot | Built-in keys | A part of yours |
|---|---|---|
| `openartifact.editor.toolbar` | `all`, `back`, `publication` (locked), `spacer`, `zoom-out`, `zoom-label`, `zoom-in`, `zoom-fit` | a template with one element for the bar (`PageComponent("notes/tool.html", module=...)`); the module binds it |
| `openartifact.editor.windows` | `settings`, `new`, `guard`, `credential`, `node-window`, `guard-attach`, `confirm`, `history-rows`, `guard-inputs` (all locked) | a template with one `<dialog>`; the module finds it by its id |
| `openartifact.editor.tabs` | `settings`, `dry-run`, `mock`, `observe` | a module only: `{label, applies?(node, type), render(node)}`, a register of the settings window |
| `openartifact.editor.inspector-panels` | `title`, `settings`, `guards` | a module only: `{applies?, render(node)}`, a block of that window (before `guards` in the order: with the settings; after: below the guards) |
| `openartifact.editor.node-window-tabs` | `main`, `settings` | a module only: `{label, applies?, build(context) -> {element, focus?, dirty?, save?}}`, a register of the node window |
| `openartifact.editor.canvas-menu` | `edit`, `settings`, `rename`, `copy`, `cut`, `duplicate`, `guard`, `delete` | a module only: `{label, icon?, shortcut?, danger?, applies?, disabledReason?, onSelect(node, targets)}` |

The facade `ctx` (`UI_API_VERSION` 1, plus `key` and `uiApi`): `t`, `request`, `root` (the editor element), `kind` (`pipeline` or `action`), `id` and `graph()` (the loaded graph, or null); the toolbar's module also
gets `bar`. A module that is only a client part uses `PageComponent("", module=...)`. A part that fails (to load, `applies`, `render`, `build`, `save`) is logged and skipped.

```python
ctx.contribute("openartifact.editor.toolbar", "notes", PageComponent("notes/editor/tool.html", module="/static/notes/editor-tool.js"), order=350)  # after the publication mark (300)
ctx.contribute("openartifact.editor.inspector-panels", "notes", PageComponent("", module="/static/notes/editor-panel.js"), order=250)          # after the settings (200), before the guards (300)
```

```js
// static/notes/editor-panel.js
export default (ctx) => ({ applies: (node) => node.kind !== "trigger", render: (node) => Object.assign(document.createElement("p"), { textContent: ctx.t("notes.editor.panel", { name: node.name }) }) });
```

The layout file may hide the `hidable` parts (`hide: {openartifact.editor.tabs: [mock, dry-run, observe], openartifact.editor.canvas-menu: [copy, cut, duplicate]}`): the editor then has no Mock register (and no
pencil or pin), a plain Trigger window, no observe eye and a shorter node menu, and the shortcuts of the hidden entries still work. The publication mark, the windows and the kind's own register of the node window cannot
be hidden. The clusters of the `+` menu are not a slot: a manifest directory of your distribution (`openartifact.node-manifests`) may bring a `_menu.yaml` with `groups`, which are added after those of distribution 0.

Example: `examples/notes-distribution/` (a button in the toolbar and a block in the settings window of a node); tests `tests/test_example_distribution.py`, `tests/e2e/test_editor_slots.py`.

## Settings of a distribution

A distribution that reads settings from the environment contributes a pydantic settings model to the slot `settings.env`; its prefix
is `OPENARTIFACT_<NAME>_` (upper case name), and another one refuses your distribution. `host=True` is distribution 0's: a model of yours
that claims it refuses your distribution too. The model is read once at start
(`app.state.env_settings["notes"]`), and its field names are known names for the start finding about misspelled variables.

```python
class NotesSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENARTIFACT_NOTES_", extra="ignore")
    folder: str = "notes"

def register(ctx):
    ctx.contribute(SETTINGS_SLOT, "notes", EnvSettings(NotesSettings))
```

Keys in the table `app_settings` start with `<name>.` (`settings_key("notes", "limit")` gives `notes.limit`; distribution 0 keeps the keys
it has). Personal settings belong to the acting person and go to `<name>.personal.<person>.<field>` (`personal_key(dist, field, person)`; see "Who is the acting person"). `openartifact registry`
lists the prefix and the field names (never values). Test: `tests/test_settings_slots.py`.

## Who is the acting person

[ADR-131 add. 17](../architecture/adr/131-core-distributions-slots-and-discovery.md). The gates of distribution 0 decide whether a request may come
in; once it is in, distribution 0 says who acts: an `ActingPerson(id, name)` kept for the request in `identity.acting_person`
(`identity.current()`, or `identity.current_or_operator()` where nobody acts). The id is stable and plain (`[a-z0-9][a-z0-9_-]{0,23}`); the personal settings
are stored under it (`personal.<person>.<field>`). Its resolver answers the one operator, `owner`, for the environment token, a browser
session and an open installation, and nobody for a managed token.

A resolver that fails or answers no person leaves the request without one (logged): nothing more is allowed because of it, and personal settings cannot be
written (`403`). The resolver does not let anybody in. The engine's limits (parallel limit, quota, storage policy) are the operator's settings. It is
resolved by distribution 0 itself (`openartifact/identity.py`), no slot. Test: `tests/test_acting_person.py`.

## Add a navigation entry

Navigation entries are registered in the `NavigationRegistry` (see [ADR-066](../architecture/adr/066-modular-navigation.md)). The
application holds one at `app.state.navigation` (the model is `openartifact/navmodel.py`, the core holds none; `build_registry()` in `web/navigation.py` builds it from the slots of the core registry, see the next section); the pages draw it at every
request, so the sidebar, the rail of the artifact dialog and the active entry all come from it.

1. **Register the entry** with `registry.register(entry, parent=..., order=...)` (lower order = earlier):
   - Page: `NavLinkEntry(key, icon, href, paths=(), visible_when=None)`; `paths` are further path prefixes that belong to it
   - Runtime group: `NavGroupEntry(key, icon)`; artifact field: `NavFieldEntry(key, icon, dot=True)`; command:
     `NavActionEntry(key, icon, danger=False)`; line: `NavDividerEntry(key)`
   - `parent`: `SIDEBAR` (top level), the key of a link (`"pipeline"`, `"settings"`) or `"rail:fields"`, `"rail:custom"`, `"rail:actions"`
   - A key is registered once in the sidebar (and once per rail group): a duplicate raises. A shipped entry is a contribution of `openartifact/distribution.py` (slot `openartifact.nav`, or `openartifact.nav/<key>` below a page).
2. **Texts.** `nav.<key>.label` and `nav.<key>.tooltip` in `i18n/locales/en.json` and `de.json`; the registry holds no texts.
3. **Icon.** An existing icon name, or add the SVG to `templates/components/icons.html` and its name to `icon_names`.
4. **Page.** A `NavLinkEntry` needs a route in `web/routes.py` that renders a template. Do **not** pass `active_nav`: the entry
   whose `href`/`paths` is the longest prefix of the path is active, derived by the registry. A page that has no entry fails
   `tests/test_navigation_modularity.py` unless it is listed there with a reason.
5. **Visibility.** Optional `visible_when=lambda context: ...` (a plain function of `{"path": ...}`; no expression string, no
   user, no rights). A predicate that raises hides the entry and is logged.
6. **Markup.** If the entry needs a new kind of markup, add it to `components/nav.html`; the `kind` of the entry picks the branch.
7. **Test it.** Register a fresh registry in a test (`build_registry()`), see `tests/test_navigation_modularity.py`; `tests/e2e/` for behaviour.

## Add a command to the command line

The slot `cli.commands` of the core (ADR-131, addendum 22) holds the commands of `openartifact <command>`. A command is a name, one line of help and a
function `(args: list[str]) -> int` that gets the arguments after the name and returns the exit status:

```python
import sys

from openartifact_core import Command, contribute_command

def _count(args: list[str]) -> int:
    sys.stdout.write("0\n")
    return 0

def register(ctx):
    contribute_command(ctx, Command("notes-count", "print the number of notes", _count), order=1000)
```

The name is `[a-z][a-z0-9-]{0,31}`; a name that is taken (the commands of distribution 0 are `registry`, `rekey`, `backup`, `restore`, `external`)
refuses your distribution, and the command line says so on stderr and still runs the others. The command line runs without the web application: read
the settings you need yourself (a command that needs the database opens it). `openartifact help` lists the commands, `openartifact registry` shows the
slot. The example: `examples/notes-distribution/` (`notes-count`, tested in `tests/test_example_distribution.py`).

## The event catalogue

The in-process bus and its catalogue belong to the **core** (`openartifact_core/events.py`, ADR-131 addendum 30): the slot `events.types` holds the
event types, each an `EventType` (name, one sentence, the payload as text, whether it reaches the browser). With no distribution it has zero types.
A distribution that needs only the core declares its own types and reacts to any declared type, without distribution 0:

```python
from openartifact_core import EventType, contribute_event, listen

contribute_event(ctx, EventType("notes.changed", "a note was saved", "id", browser=False))

# somewhere in the running application: bus is app.state.event_bus (the service of distribution 0) or build_event_bus(registry)
async for event in listen(bus, {"notes.changed"}, registry):   # the types asked for, whoever declared them
    ...
```

The name starts with `<your distribution>.` and `browser` is false (the page client's list is a static file for now); anything else refuses the
distribution. `listen` filters by type and ends when the bus closes; `bus.subscribe()` gives the raw queue of every event. Publishing a name that is
not declared works as before; in debug mode (`build_event_bus(..., debug=True)`, `OPENARTIFACT_DEBUG` in distribution 0) the bus logs one warning per
such name. Composition stays registration-based: the bus is for reactions between distributions at run time. `openartifact registry` prints the catalogue.
Distribution 0 declares its 41 types in `openartifact/event_catalogue.py` as the host (its names need no prefix); a new type of distribution 0 is added to
`EVENTS` there, and `tests/test_event_catalogue_golden.py` fails when the catalogue and the publish calls differ.

## Add an event type

The application pushes changes to every open browser through one stream (`GET /api/events`, server-sent
events, `events.py`). The bus is in-process and does not replay: a browser that reconnects loads the current
state from the REST API. A page that loads its data when it starts does not load it again when the stream opens
the first time (the board does this in `tasks/main.js` with `tasks/start-model.js`); every later open is a reconnect
and loads it.

1. **Publish after the commit**, from the service or engine that changed the data:
   `bus.publish("thing.updated", {...})` with a JSON-serialisable payload (`model_dump(mode="json")`).
   The existing types are listed in the docstring of `stream_events` (`api/events.py`). Name events
   `noun.verb`, pass the name as a string literal or a module constant (the contract test reads it from the
   code), send enough data to update the view without a second request, and never put secrets or outputs
   in them.
2. **Subscribe in the browser.** Add the type to `EVENT_TYPES` in `static/js/tasks/events.js` (the client
   only listens to the types in that list; the browser drops any other name without a trace) and handle it
   in the `onEvent` callback of the page that cares (`tasks/main.js`, `executions/page.js`,
   `execution/flow-page.js`), comparing `type === "thing.updated"`. An event no page needs goes into
   `SERVER_ONLY` of `tests/test_event_contract.py` with the reason instead.
3. **Declare it** in `EVENTS` of `openartifact/event_catalogue.py` (the core slot `events.types`, ADR-131 addenda 22 and 30) with its sentence, its payload and `browser`; document it in the docstring of `api/events.py` and in the arc42 chapter on the event stream.
4. **Test it.** `tests/test_event_contract.py` fails when a published name is missing from `EVENT_TYPES`,
   when `EVENT_TYPES` names something nothing publishes, or when a page handles a name that is not listened
   to. Server: the `published` fixture of `tests/conftest.py` records every published event; assert on it.
   Browser: wait for the effect, not for a time (see the [testing guide](testing.md#waiting)).

## Use the UI catalog

A control is picked from the catalog, not styled: buttons, icon buttons, chips, tabs, menus and the other building blocks are
listed in the [UI catalog](ui-catalog.md) with the tokens for both themes, and `tests/e2e/test_ui_catalog.py` fails for a
button that is not a catalog component or cannot be read ([ADR-059](../architecture/adr/059-one-catalog-of-ui-building-blocks.md)).

## Add a language or a text

Every text the interface shows is a key of `openartifact/i18n/locales/en.json` (`t(...)` in a template, `t(...)` from
`static/js/i18n.js` in a script); a new language is one more file. A new setting or kind of node needs no key: the manifest
is the English text and a locale file may override it. See [Languages](i18n.md) and
[ADR-056](../architecture/adr/056-internationalisation.md); `python3 tools/check_i18n.py` must stay clean.

## Add a dialog

Every dialog with input fields is a `FormDialog` over a `form_modal` ([ADR-010](../architecture/adr/010-frontend-without-htmx.md) describes the dialog system; there is no separate ADR for it yet).

1. **Markup.** In the page template import the macro and render the dialog once:
   `{% from "components/form_modal.html" import form_modal %}` and
   `{{ form_modal("my-modal", "Title", fields, submit="Create") }}`. `fields` is a list of
   `{name, label, kind: "text" | "textarea", required, maxlength, rows, placeholder, hint}`; `NAME_FIELDS` is
   the ready-made single "Name" field. No inline scripts.
2. **Behaviour.**

   ```js
   const dialog = new FormDialog(new Modal(document.getElementById("my-modal")));
   dialog.open({
     title: "Rename pipeline",
     values: { name: current },          // optional start values by field name
     submitLabel: "Save",                // optional
     onSubmit: async ({ name }) => { await rename(name); },   // returns a promise
   });
   ```

   `onSubmit(values)` decides where the result goes. The dialog checks required fields, blocks double
   submits and closing while the request runs, closes on success and shows a failure: an error with
   `fieldErrors` marks the field, one with `detail` or a message shows a form error. Throw (or let
   `request()` from `static/js/http.js` throw) rather than catching and swallowing. For a yes/no question use
   `ConfirmDialog` (`confirm_modal.html`).
3. **Test it** in `tests/e2e/test_dialog.py` or next to the page's other flows.

## A configuration window is a manifest

**This is the rule for every new window and overlay that asks for something** ([ADR-065](../architecture/adr/065-every-window-is-a-form-manifest.md),
binding for people and AI agents alike): its form is a manifest, never hand-built markup. A handmade window is only allowed as a
named exception with a reason (a question, a display-only window, a picker or a name dialog); the exceptions are listed in
`tests/test_window_rule.py`, which fails for a window that is neither. Existing handmade windows move when they are touched.

The form of a window that configures something (a guard, a credential, later a provider, a retention rule) is data, like
a node kind ([ADR-062](../architecture/adr/062-configuration-windows-as-data.md)): you describe it in YAML and one
component draws it, in two columns where there is room, with the help in tooltips and the errors under the fields. The
frame around it (the title with the name renamed in place, "Used in N places", tabs, Save and Cancel) is yours. A question
("Delete it?") is not a form: use `confirm-dialog.js`.

A manifest window can carry the **card navigation on its right** (the collapsible rail of the artifact dialog): pass the registry entries to
the macro, `manifest_modal("my-modal", title, rail=rail.fields | selectattr("key", "in", [...]) | list)`; the window then has the size `rail`
(listed in `tests/e2e/test_dialog_sizes.py`). If the rail should offer the **target of a run** (Pipeline, Stage, Action), plug in the shared
module `components/start-target-rail.js` ([ADR-103](../architecture/adr/103-questions-to-the-user.md) add.): it binds the three entries, owns
the cascade and reports a choice; it never writes, so the window decides what the choice means. Do not write a second picker.

**1. Describe the form** in `openartifact/ui/forms/<name>.yaml` (the file name is the form's name; a bad file stops the
start and names itself; another distribution contributes a directory to the slot `openartifact.forms`, see the core section). The shipped example is `guard.yaml`:

```yaml
schema: 1
name: demo
columns: 2          # a wide window has two columns, a narrow one always one
width: 50           # rem: the form's width on a wide window (else the columns take what their content wants)
sections:
  - key: trigger
    title: Trigger
    column: 1       # 1, 2, auto (the column with less weight) or full (a row across the whole width)
    fields:
      - key: trigger.type          # a dotted path into the values: values.trigger.type
        widget: choice
        label: Trigger
        hide_label: true           # the section title says it; the label stays for screen readers, a help goes next to the title
        options: [{value: event, label: On an event}, {value: interval, label: Every few seconds}]
      - key: trigger.every_seconds
        widget: number
        label: Check every (seconds)
        min: 1
        default: 60
        help: One or two short sentences, shown in a tooltip.
        visible_when: {field: trigger.type, equals: interval}   # or in: [a, b]
      - key: trigger.cooldown_seconds
        widget: number
        label: Quiet after firing (seconds)
        advanced: true             # folded behind "More options"
```

| Part | Says |
|------|------|
| section `weight` | How much room it takes when `auto` sections are balanced between the columns (default: its visible fields) |
| field `required`, `min`, `max`, `step` | Checked by `form.validate()` for the fields that are there; the message sits under the field |
| field `config` | Free settings of the widget (`max_length`, `rows`; a rule tree names its schema); `depends_on: [key, ...]` draws the form again when one of those values changes |
| field `options` | The choices of `select`, `choice` and `chips`; `config: {options_from_code: name}` leaves them to the window (`overrides`) |

**2. Pick the widgets.** Built in (`components/form-widgets.js`): `text`, `number`, `textarea`, `select`, `choice` (one of
a few, as chips), `chips` (several, ticked), `switch`, `readonly`, `markdown-view` (a text shown as Markdown, read only) and `markdown-editor` (the Markdown field of the comment box). What needs code is a **custom widget** registered
once, in the browser and on the server, so a manifest may name it:

```js
import { registerWidget } from "../components/form-widgets.js";
registerWidget("colour-picker", (ctx) => {
  // ctx.field (the manifest's field), ctx.value (a copy to edit), ctx.options, ctx.context (what the window handed over),
  // ctx.get(key) / ctx.set(value[, key]), ctx.id; return the element and the control the label belongs to (or null)
  const input = Object.assign(document.createElement("input"), { type: "color", value: ctx.value ?? "#000000" });
  input.addEventListener("input", () => ctx.set(input.value));
  return { el: input, control: input };
});
```

```python
from openartifact.ui import forms
forms.register_widget("colour-picker")   # before the manifests are read: a manifest naming it is valid
```

A test (`tests/test_forms.py`) checks that every widget a shipped manifest names is registered in the browser. The guard
form's three custom widgets (`rule-tree`, `escalation-steps`, `action-picker`) are in `guards/widgets.js`.

**3. Draw it in your window:**

```js
const manifest = await request("/api/forms/demo");          // in the language of the page
const form = new FormView(host, {
  manifest, values: state,                                  // the form edits `state` (nested keys by path)
  context: { ruleSchema, actions },                         // data for your custom widgets
  overrides: { consequence: { options: [...], help: "..." } }, // what the code decides for a field
  normalize: (values, key) => { /* keep values consistent after a change */ },
  onChange: () => scheduleAPreview(),
});
if (!form.validate()) return;                               // marks what breaks a limit
form.setErrors({ "trigger.events": "Choose one" });          // a message of the server under its field
```

**4. Texts and German.** The manifest is the English source. German (and any language) overrides single texts in
`locales/<language>.json` by key: `forms.demo.sections.trigger.title`, `forms.demo.fields.trigger.every_seconds.label` /
`.help` / `.placeholder`, `forms.demo.fields.trigger.type.options.event`. What a language does not name stays English.
`tests/test_forms.py` fails for an override that names nothing and for a text of a shipped form that German lacks.

**Migrated:** the guard editor (`guard.yaml`) and the credential window (`credential.yaml`: one field per field of every credential
type, declared with `visible_when` on the type; a secret is a `text` field with `config: {secret: true}` and a field that cannot change
has `config: {readonly: true}`; `tests/test_forms.py` keeps it the same as `credentials/types.py`).

**Windows that could move to a manifest** (the owner schedules them, or a change that rebuilds one moves it): the retention rule (small:
`rule-tree` and `select`; its title already carries the name), lane settings (small: `text` and `choice`), run limits (small:
numbers), the LLM provider dialog (medium: `text`, a credential chooser and a model list), the artifact fields dialog (medium: a `rows` widget
with add, remove and order), the *create artifact* dialog (medium: the artifact fields are dynamic). Not a form: the name
dialogs (*New*, *Rename*, *Add lane*: change them so the name is the title, binding rule 3) and the agent version view
(display only). The node settings dialog already has its own data (ADR-053/054); making it use `form-view.js` is a larger
step.

## Rearranging a window

A window whose form is a manifest (a form under `ui/forms/`, a node kind under `graph/nodes/`) can be rearranged by the
person who runs the application ([ADR-063](../architecture/adr/063-rearranging-manifest-windows.md)): the handle on the top
edge of the window opens a menu with *Edit layout*; the sections and fields can be dragged (or moved with the arrow keys),
the arrangement is saved for the whole instance and can be reset or exported. As the author of a window you need only this:

- **Give every section and field a stable key.** The layout refers to them by key; a key you rename or remove is ignored in
  a saved layout, a key you add appears where the manifest puts it (after the field before it). Never reuse a key for something else.
- **A `full` section stays full width**, and a **required field is never folded away**: a layout that tries is refused.
- **Nothing else changes with a layout:** no labels, no widgets, no visibility, no values. Those are the manifest's.
- **A node kind's window** has two areas, `definition` and `behaviour`, and the person who runs the application may add areas
  of their own. A setting may sit in any of them (only its place changes: its level, validation and inheritance are yours). The
  rows of one `group` move as one entry. A block the kind draws itself (the Agent's choice of agent and inputs) is *fixed*: list it
  in `static/js/editor/node-layout.js` (`OWN_BLOCKS`: its name and the setting keys it draws itself) **and** in `FIXED_BLOCKS` in
  `openartifact/ui/layout.py`, so the server refuses it in a layout.
- **Areas of one's own** are `custom_<id>` with a plain title (1 to 40 characters, at most 12 per window kind), only
  containers, and are stored in the layout layer. In a form manifest the same can be written as an ordinary section with a
  literal `title`; the manifests of node kinds know `definition` and `behaviour` only, so custom node areas stay in the layer.
- **To make an arrangement the default**, use *Export as YAML* in the layout menu (or `GET /api/ui-layouts/<kind>/<name>/export`)
  and copy the order into the manifest in the repository: sections in order with their `column`, fields in order, `advanced`
  as exported. A new window needs nothing: the form renderer and the settings dialog put the handle on every manifest
  window; a window that is not a manifest has none.

## Extend the history detail and the flow view

The History tab of the artifact dialog and the page of one execution share the markup and rendering of a
step (`static/js/tasks/history-step.js`, template `components/history_step_template.html`). Everything a
step shows comes from what ran, so it is set with `textContent` only.

- **A new fact on a step.** Add the column to `RunNodeResult` (migration), the field to `ExecutionStepRead`
  (`engine/schemas.py`) and fill it in `RunEngine._record`; then show it in `stepFacts` or the template.
  Steps are written by the engine as the run proceeds, so older executions will lack the value: the field
  must be optional.
- **A new fact on an execution.** Same for the `Execution` model and `ExecutionRead`; the list, the History
  tab, the global page and the MCP tool read the same schema. If it should be filterable on the global page,
  extend `engine/history_query.py` (and its index, see migration 0025) and `static/js/executions/filters.js`.
- **The flow view.** The path through the pipelines is not stored: `engine/flow.py` replays it over the
  frozen snapshot with the engine's rules, and `static/js/execution/` draws it on the editor's canvas. A
  change of how the engine walks (a new kind of main-line node) must be mirrored in `flow.py`
  (`tests/test_execution_flow.py` runs real pipelines and checks the replayed path). New node kinds in action definitions
  need nothing here except the step icon.
- **Snapshots are frozen.** What the replay and the view need from a node must be in the snapshot
  (`engine/snapshot.py`); executions frozen earlier lack new fields, so `flow.py` fills in defaults
  (`_graphs`). Never read the live graph to explain an old execution.
- **Retention** is in `engine/history.py` (one place); see the [execution history guide](execution-history.md).

## Rules for any change

- Server rule and browser mirror are written once each; keep them in step (`canFeed` mirrors `connect_error`).
- Colours only as tokens (`static/css/tokens.css`); class prefix `ge-` for the graph editor.
- No inline scripts in templates: the default Content-Security-Policy is `script-src 'self'`.
- Unused code is quarantined, not left behind (`quarantine.json`, see [CONTRIBUTING](../../.github/CONTRIBUTING.md)).
- Run `ruff`, `mypy` and `pytest` ([testing guide](testing.md)) before the change is done; run the browser
  tests before a push.
