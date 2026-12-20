# ADR-131: Core, distributions, slots and discovery

**Status:** Accepted (closed 2026-12-04: no further addenda)  
**Date:** 2026-12-03  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-066](066-modular-navigation.md) (the machinery of the navigation moves into the core; the entries are registered by a distribution)  
**Amended by:** [ADR-132](132-the-layout-file-arranges-only-arrangeable-slots.md) (supersedes §2 and addendum 19 on the reach of the layout file), [ADR-133](133-one-refusal-rule-for-every-slot-and-for-discovery.md) (the refusal rule), [ADR-134](134-a-file-and-a-translation-key-belong-to-one-distribution.md) (ownership of files and texts), [ADR-135](135-the-public-surface-of-distribution-0-is-one-module.md) (public surface, contract version)  
**Implemented in:** `openartifact_core/` (`contract.py`, `registry.py`, `loader.py`, `shell.py`, `layout.py`, `assets.py`, `routers.py`, `lifecycle.py`, `http_stack.py`, `migrate.py`), `openartifact/distribution.py`, `openartifact/navmodel.py`, `openartifact/web/navigation.py`, `openartifact/web/assets.py`, `openartifact/http_routes.py`, `openartifact/lifecycle.py`, `openartifact/background.py`, `openartifact/http_stack.py`, `openartifact/migrations.py`, `openartifact/start_check.py`, `openartifact/graph/kind_slots.py`, `openartifact/agents/tool_slot.py`, `openartifact/agent_tools.py`, `openartifact/agents/board_tool_names.py`, `openartifact/agents/board_toolbox.py`, `openartifact/api/system.py`, `openartifact/cli.py` (`registry`), `openartifact/migrate.py`, `openartifact_core/services.py`, `openartifact/app_services.py`, `templates/base.html`, `pyproject.toml` (entry-point group, wheel packages)  
**Relates to:** [ADR-182](182-a-card-waits-for-its-children-and-is-woken-by-them.md) (the kind `wait_children` is the first one added after addendum 7: the test of the kinds against revision 0102 names the historical 34)  
**Affected chapters:** [building block view 5.8](../arc42/05-building-block-view/05.08-core-and-distributions.md), guide [extending](../../guides/extending.md), [API reference](../../guides/api-reference.md)

> **Closed (2026-12-04).** This ADR takes no further addenda. Later decisions on the core and the distributions get ADRs of their own
> (ADR-132 to ADR-135 are the first). Statements in the addenda below that later decisions made false carry a dated note next to them;
> the text itself is kept as it was decided.

## Current state (summary)

- **Two layers.** The core (`openartifact_core`) holds the registry, the loading of distributions and the hosts of the page shell, the HTTP
  stack, the lifecycle, the migrations, the settings, the services, the command line, the MCP server and the event bus; it imports and names
  no distribution. The application is distribution 0 (`openartifact/distribution.py`) and registers itself like any other.
- **The slots** are generated, not listed here: the [slot reference](../../reference/slots.md) (`tools/slot_reference.py`, checked against the
  registration by `tests/test_slot_reference.py`) gives every slot with its owner, whether it is arrangeable, its description and the built-in
  contributions with order and adapt level. On 2026-12-04: 80 slots, 23 of the core and 57 of distribution 0, among them 35 page regions on
  ten page ids.
- **Refusals** ([ADR-133](133-one-refusal-rule-for-every-slot-and-for-discovery.md)): a foreign failure in any slot of the core, in a slot of
  distribution 0 or at discovery refuses that distribution as a whole (a startup finding); distribution 0's or the core's own failure stops the
  start (exit code 2). The one exception: a foreign migration chain that breaks a rule or fails stops the run of the migrations with one
  sentence and the exit code 2, and so the start. A step or task that fails in the lifespan is contained (addendum 15). Where addenda 3 to 7
  and 10 say that a contribution is "refused with a log line" or "skipped", that is the state before addendum 15.
- **Files and texts** ([ADR-134](134-a-file-and-a-translation-key-belong-to-one-distribution.md)): a template, a static file and a text key
  belong to one distribution; a later one that brings the same is refused.
- **Layout file** ([ADR-132](132-the-layout-file-arranges-only-arrangeable-slots.md)): it orders and hides only in arrangeable slots (the
  slots of the user interface); the adapt level of a contribution says whether the file may hide it (`hidable`); `locked` and `ordered`
  differ in nothing else. Hiding is UI only.
- **Public surface and versions** ([ADR-135](135-the-public-surface-of-distribution-0-is-one-module.md)): another distribution imports
  `openartifact.extension` and the public names of `openartifact_core`; `CORE_API_VERSION` is `1.1`; the surface of distribution 0 follows
  the application's version, a foreign distribution pins one minor version.
- **The acting person** is resolved inside distribution 0 (`openartifact/identity.py`), not by a slot (addendum 17).
- **Not slots:** the settings and the registry on `app.state` (set by the host before the services), the keys of distribution 0's settings,
  its table names (one `Base`), the authentication, the state of the process (runs, quota), and the page templates and page scripts, which name
  their own modules. Replaceable slots and groups exist in the registry but no slot uses them and they are not part of the offered contract.
- **Guide:** [extending](../../guides/extending.md), including trust. The two rules for authors (`register` and the build functions run more
  than once per start; one process carries one application) are in [arc42 chapter 11](../arc42/11-risks-and-technical-debt.md).

## 1. Context

The application knew every one of its parts by name: the registry of the navigation was built with a fixed list of entries, the
page shell included the assistant panel by name, and the rail of the artifact dialog was a constant of the generic navigation
code. A part could not be added, replaced or left out without editing the code that draws the page.

## 2. Decision

Two layers in one repository and one wheel.

- **The core** (`openartifact_core`) is minimal. It owns the registry, the loading of distributions and a *screen renderer*: a page
  shell with neutral regions. It knows **no** distribution: no name, no list, no import. A test walks the syntax tree of every
  file of the core and fails on an import of a distribution or on a distribution name in any file. The core runs alone: with no
  distribution its navigation is empty and its regions are empty.
- **A distribution** is a name, a version, the range of the contract it was written for, the names of the distributions it
  needs, and a `register(context)` hook. The application itself is distribution 0 (`openartifact/distribution.py`): it
  registers itself into the core like any other. The dependency points only toward the core.
- **Discovery** is the entry-point group of the host (`openartifact.distributions`; the core takes the group as an argument, so it
  carries no name), plus distributions passed explicitly (tests, and the application itself, so that stale installed metadata
  cannot leave the application without its own navigation).
- **Order and refusals.** Distributions load dependencies first, otherwise in the order given. A distribution is refused, with a
  logged sentence and without stopping the core, when: its name is taken or reserved; its range of the contract does not contain
  `CORE_API_VERSION`; a distribution it needs is missing or was refused; its needs form a cycle; its hook raises (then every
  declaration and contribution it made is taken back). What needs a refused distribution is refused in turn.
- **Slots.** A slot is a named hook-in point. *Additive*: many contributions, each with a key (unique in the slot), a number and
  the distribution that made it. *Replaceable*: one provider; the declaring side may ship a default, one distribution replaces
  it, a second replacement is refused.
- **Ids.** A slot a distribution declares is `<distribution>.<name>` (`openartifact.nav`); the core's are
  `shell.region.<name>`. The slot below a contribution is `<slot>/<key>` (`openartifact.nav/board`): registration in registration.
  A contribution may declare such a slot for its own sub-contributions; a slot does not know who fills it.
- **Ownership.** Whoever fills a slot another distribution declared has to need that distribution (directly or through others);
  otherwise the contribution, and so the distribution, is refused. The slots of the core are free to all.
- **Order.** Every contribution has a number (`order`, today's numbers are kept; equal numbers are fine). The order of a slot is a
  total order that never depends on discovery or registration: `(number, distribution name, key)`. Discovery itself is
  deterministic too: distributions load dependencies first, otherwise sorted by name. An optional *layout* of the installation
  (the setting `OPENARTIFACT_LAYOUT`, a YAML or JSON file: per slot id a list of keys) puts the keys it lists first, in its order;
  keys or slots it names that do not exist are ignored with an INFO log. The layout belongs to the composition, not to a
  distribution and not to the core's code. The order is resolved once, when the registry is frozen at the start; a frozen
  registry takes nothing more. Without the setting nothing changes.
  *Superseded 2026-12-04 by [ADR-132](132-the-layout-file-arranges-only-arrangeable-slots.md): the layout file reaches only the slots declared
  arrangeable (the slots of the user interface); an entry for any other slot is not applied and is a startup finding.*
- **Groups.** A distribution may declare a group in a slot (`declare_group(slot, key, order=N)`) and contribute several entries to it
  (`group=key`, each with an inner order). The single entries and the groups sort by `(number, distribution name, key)`; a group
  is one item, never split by entries of other distributions, its members go by `(inner order, key)`. The layout may name a
  group key like an entry key. Keys are unique in a slot, groups included; a duplicate refuses the later distribution in the
  deterministic load order, with a logged sentence. The entries of the application stay single, so others can go between them.
  *Corrected 2026-12-04: no slot is replaceable and no group is declared; both exist in the registry but are not part of the offered contract
  ([ADR-135](135-the-public-surface-of-distribution-0-is-one-module.md)).*
- **Regions.** The core shell has the regions `navigation`, `header`, `panels` and `windows` (slots `shell.region.<name>`; `windows` and `header` by addendum 9). A component is a template
  and a stylesheet. The application's main navigation is a component of `navigation`; the assistant panel is a component of
  `panels`; the global dialogs are components of `windows`; all are contributed by the application's distribution. Strict CSP stays: no inline script, stylesheets by link.
- **Navigation.** (Moved to distribution 0 by addendum 2.) The machinery (entry classes, order, `visible_when`, the active entry) was the core's generic code. The entries are
  contributions to `openartifact.nav` (and to `openartifact.nav/<key>` for sub-entries) and, for the rail of the artifact dialog,
  to `openartifact.artifact-dialog.rail.<group>`: the rail belongs to the application, not to the core.
- **Introspection.** `openartifact registry [--json]`, `GET /api/system/registry` (operator, read-only) and one log line at the
  start show the distributions in load order with what they need, every slot with owner, contributions (distribution, number,
  resolved position and what decided it: `layout`, `number` or `tie-break`) and what was refused or ignored.

## 3. Consequences

- A distribution can add an entry between existing ones by number, below one (the slot of its sub-entries, with a declared need), or
  a component to a region, without a change of the code that draws the page; the installation's layout can reorder it. The rendered pages are byte-identical to before; a golden file (`tests/fixtures/shell_golden.json`) checks it.
- `openartifact/web/navigation.py` keeps its names for existing callers.
- The kinds of entries the artifact dialog draws (field, action, group) were in the core; addendum 2 moved them. Assets, forms, routers, start and stop,
  node kinds (in the code), migrations, the global files of the shell, background tasks, middleware, error handlers and single routes
  became slots later (addenda 3 to 10). What is still hard-wired is in the table below.
- No version negotiation beyond a range; no unloading at run time; the contribution is a Python object, not data.

## Addendum 2: the navigation model belongs to distribution 0

**Decision by evidence.** Nothing in `openartifact_core` uses navigation semantics: `registry.py`, `loader.py`, `contract.py`, `layout.py`
and `shell.py` never import `navigation.py` (only `openartifact/distribution.py`, `openartifact/web/navigation.py` and tests did). The
core only knows slots, contributions, groups and regions. So the core keeps **no** navigation model: the module moved, unchanged in
behaviour, to `openartifact/navmodel.py` (entry classes `NavLinkEntry`, `NavFieldEntry`, `NavActionEntry`, `NavGroupEntry`,
`NavPanelEntry`, `NavDividerEntry`, the drawn items, `NavigationRegistry` with `fill`, `build`, `active_key`). `from
openartifact.web.navigation import ...` keeps working for all callers. The markup `templates/components/nav.html` stays with the
application. The fallback numbering of `fill` for a layout that overrides the numbers is now `position * 100`, in line with the
convention below.

**Public interface of distribution 0.** The slots of distribution 0 are an interface for other distributions, just like the core's:
`openartifact.nav`, its nested slots `openartifact.nav/<key>`, the rail slots `openartifact.artifact-dialog.rail.<group>`
(`fields`, `custom`, `actions`) and the slots it declared later: `openartifact.forms` (addendum 4) and the four node slots (addendum 7). They are versioned with the application's version (a distribution
that fills them says so with `needs=("openartifact",)`; a removed or renamed slot or key is a breaking change of the application's
version, a new slot or entry is not). The core's own version (`CORE_API_VERSION`) covers only the contract and the core slots.

*Corrected 2026-12-04 ([ADR-135](135-the-public-surface-of-distribution-0-is-one-module.md)): what another distribution imports is the module
`openartifact.extension` (and the public names of `openartifact_core`); all slots of distribution 0 are listed in the generated
[slot reference](../../reference/slots.md).*

**Order convention.** The order numbers of distribution 0 are in hundreds: Board 100, Pipeline 200, Executions 300, Settings 400,
the assistant divider 900, the assistant 1000; sub-entries and the rail likewise (Lane 100, State 150, Labels 170, Parent 200 ...).
The gaps are room for other distributions: an entry with 250 lies between Pipeline and Executions. The rule is the core's, unchanged:
the order of a slot is `(order, distribution name, key)`, equal numbers are fine, a group sorts as one item with its number, and the
installation's layout wins over the numbers. The relative order of the entries did not change (the golden file stayed identical).
Numbers of the shell regions (`shell.region.*`) are the core's slots and were left as they are.

## Addendum 3: assets (translations, templates, static files)

A distribution brings its own texts, page templates and static files through three slots the core declares itself:
`assets.locales`, `assets.templates` and `assets.static` (`openartifact_core/assets.py`). A distribution contributes at most one
directory (a `Path`) to each, under the key of its own name (`contribute_assets(ctx, locales=..., templates=..., static=..., order=...)`).
Distribution 0 contributes its existing directories with order 100, so it comes first; a distribution that names no number gets 1000.
The core contributes nothing itself. The order of the slots is the usual one, so the merge is the same on every start.

- **Translations** (`<code>.json`, flat keys): the union. A key that two distributions define is a conflict, and the **later**
  distribution (in the order of the slot) is refused its translations as a whole, in every language, with an error in the log that
  names the keys and the first owner; the earlier one keeps its keys. Reason for refusing rather than letting the first win: a text
  under one key has one meaning in the code that asks for it, so a silent winner would show the wrong sentence on a page nobody
  looks at, and a half-accepted file leaves a language half-translated. Keys that start with `_` (`_name`) are metadata of a file;
  there the earlier distribution wins and nothing is refused. An unreadable file refuses that distribution's texts the same way.
  The refusal covers the translations only; the distribution itself and its other contributions stay.
- **Templates**: one search path over the directories in order; the first directory that has a name wins.
- **Static files**: one URL prefix, `/static`, resolved over the directories in order; the first directory that has the relative
  path wins. A path that leaves a directory is never served from it (as before). Cache headers (`Cache-Control: no-cache`) and
  the CSP (`script-src 'self'`) are unchanged: every file comes from the application's own origin.
- A name that exists in several template or static directories is not an error (the later file is never reached, so no distribution
  can replace one of an earlier one by accident), but it is logged once at the start as a warning.

*Superseded 2026-12-04 by [ADR-134](134-a-file-and-a-translation-key-belong-to-one-distribution.md): a template, a static file and a text key
belong to one distribution, the host first and then the load order (never the order number of the slot); a later distribution that brings
the same path or key is refused as a whole, and the warning about shadowed files is gone. Since addendum 15 a key conflict refuses the
whole distribution, not only its translations.*
- The host installs the result when the application is built (`openartifact/web/assets.py`): the merged dictionaries into
  `openartifact.i18n`, the directories into the Jinja environment, the static directories into the mount. The browser still gets its
  dictionary inline with the page (now the merged one); only the Node unit tests read `en.json` of distribution 0 directly.
- Introspection needs nothing new: the three slots show in `openartifact registry` and `GET /api/system/registry` like any slot.
- Consequences: the translations, the rendered pages and sampled static files are byte-identical to before (`tests/test_assets_golden.py`,
  `tests/fixtures/assets_golden.json`). The installed texts and the template loader are process-wide, like the `templates` object;
  an application built later installs its own.


## Addendum 4: the forms are a slot of distribution 0

The form manifests (`ui/forms/*.yaml`, ADR-062) are a concept of distribution 0, not of the core. Distribution 0 therefore declares the
additive slot `openartifact.forms`; a contribution is a directory of manifests, a `FormManifest` or an iterable of them, and distribution 0
contributes its shipped directory (key `openartifact`, order 100). The slot is part of its public interface (see addendum 2).

**Minimal and safe.** `ui.forms.FORMS` stays what it was: the shipped manifests, read at import, so every existing caller
(`personal_settings`, tests) works unchanged. The forms of an *application* are `openartifact.distribution.forms_of(registry)`, computed
once at the start from the frozen registry and kept in `app.state.forms`; `/api/forms`, `/api/forms/{name}` and `/api/ui-layouts/forms/{name}`
read it. `FORMS` is never changed, so several apps in one process do not share contributions (tested). A name that is already taken (a
shipped form always wins, then the earlier contribution in slot order) is refused with an error in the log naming both sides; an unreadable
contribution is logged and skipped, it never stops the start. Contributed forms get their texts in English from the manifest; locale keys
of a distribution are a later step with the translations. The golden file `tests/fixtures/forms_golden.json` proves that the API and the
personal defaults are unchanged.

**Done later.** The settings manifests of the node kinds (`graph/nodes/*.yaml`) became a slot with the node kinds (addendum 7, A4).

## Addendum 5: the HTTP routers are a slot of the core

The hard-wired list of `include_router` calls in `app.py` is now the additive slot `http.routers`, which belongs to the core
(`openartifact_core/routers.py`). A contribution is an `APIRouter` (prefix, tags, dependencies and the rest are the router's own) or a
factory `(app) -> APIRouter`, or a factory that answers with a list of routers. Factories are called once, while the application is
built, after its services exist (`build_routers`); the host includes the result in the order of the slot (`include_routers`).

**The order is the contract.** Starlette tries the routes in the order they were included, so the order numbers matter. Distribution 0
contributes its 37 routers in `openartifact/http_routes.py` with numbers 100, 200, ... that reproduce the old include order exactly
(the open health route first, the page routes last). The gaps are room for other distributions. The golden file
`tests/fixtures/routes_golden.json` (`tests/test_routes_golden.py`) pins the whole route table in order (path, methods, name,
endpoint, `include_in_schema`, tags, dependencies, response codes), the mounts and the hash of the OpenAPI document; it was written
before the change and is unchanged by it. The router of the guards, which was included with the shared `GATED` responses, is wrapped
in a router that carries them, with the same result.

**Refusal.** A factory that raises, a value that is neither router nor factory and a factory that answers with something else are
refused with an error in the log naming `distribution/key`; the application starts without that contribution.
`GET /api/system/registry` and `openartifact registry` list the routers with key, order and owner like every slot.

**Done later.** The middleware chain, the exception handlers and the `/mcp` route became slots of their own (addendum 10); `app.py` keeps
the `/static` mount.

## Addendum 6: start and stop are a slot of the core

What `app.py` did between the lock of the data directory and the service is now the additive slot `lifecycle.steps`, which belongs to
the core (`openartifact_core/lifecycle.py`). A contribution is a `Step(name, start, stop=None)` with async `start(app)` and
`stop(app)`. The host's lifespan is `with process_lock.hold(...): async with lifecycle.run(app, registry): yield`. `run` starts the
steps in the order of the slot, yields while the service runs, and stops them in the reverse order. Distribution 0 contributes its
body in `openartifact/lifecycle.py` as eight steps, 100 apart: `warnings` (100), `database` (200), `security` (300), `recover`
(400), `guard_views` (500), `handbook` (600), `tasks` (700) and `mcp` (800). Their stops are the stops of the old body in the same
order: `mcp` leaves the MCP lifespan first, `tasks` cancels the loops and waits for them, `handbook` unbinds, `recover` stops the
assistant, the engine and the event bus, `database` logs and disposes the engine. The golden test `tests/test_lifecycle_golden.py`
records every call of start and stop and was written before the change; it is unchanged by it.

**Failure behaviour is the old one, on purpose.** After a failed start the application never cleaned up: nothing but the lock (the
host's, released by its `with`) is undone. `run` keeps that: a `start` that raises is logged (`lifecycle step <distribution>/<name>
failed to start (...); the steps before it are not stopped, the later ones do not start`) and passes on; there is no `try/finally`,
no `AsyncExitStack`. A `stop` that raises is logged likewise and the steps before it in the order of stopping stay unstopped. A
contribution that is no `Step` is refused with an error in the log and the start goes on. The one step that needs a context (the MCP
lifespan) enters it in its `start` and leaves it in its `stop`, in the same task. Cleaning up after a failed start would be a
behaviour change and is a decision of its own.

**For other distributions.** A step takes a number between two of distribution 0 (250: after the database, before the security
events) or after the last (900: the first to stop). The introspection (`openartifact registry`, `GET /api/system/registry`) lists the
steps like any slot. `tests/test_lifecycle_slot.py` shows a fake distribution with a step between two steps, one that fails at the
start and one at the stop.

**Left for later.** The wiring of `app.state` (the services) is not part of the lifecycle and is still built in `_create_app`; a slot
for services with dependencies is a bigger step. (The loops of the `tasks` step became contributions of their own in addendum 10.)


## Addendum 7: node kinds are open in the code and in the database

`NodeKind` stays what it is: the set of the kinds of distribution 0 (34 values). What changed is that nothing in the code needs a kind to be
a member of it any more.

> **Note (2026-12-13, [ADR-182](182-a-card-waits-for-its-children-and-is-woken-by-them.md)):** the set grew by one kind, `wait_children` (35 values). The check constraint
> that the revision before 0103 holds lists the 34 kinds of the day it was removed, and the test that compares the two names those 34 (ADR-182 §3).

**Done.** (A0) `tests/test_node_kinds_golden.py` with `tests/fixtures/node_kinds_golden.json` fixes the kinds of the enum, the manifests, the
registry and the executors, the kinds listed by the check constraint `ck_graph_nodes_kind` of the database as it was before 0103 (the last revision that has it), a hash of the node part
of the OpenAPI document and a hash of `GET /api/node-types`. (A1) `graph.node_types.kind_of(name)` is the one place that turns a name
into a kind: a member of the enum if it is one, else the plain string if a distribution registered it in `NODE_TYPES`, else `ValueError`
as before. (A2) `NODE_TYPES` and `EXECUTORS` are keyed by `str` (a `StrEnum` member equals and hashes like its value); `NodeType.kind` and
`Endpoint.kind` are `NodeKind | str`; the lookup of the kinds with a result in `GraphRepository` reads the registry instead of iterating the
enum, so a registered kind is no longer skipped (same list for today's kinds, tested). (A3) the request and response schemas
(`NodeCreate.kind`, `NodeRead.kind`) validate against the registry; an unknown kind fails with the same `enum` error and text, the OpenAPI
enum lists the registry's kinds (the built-in ones first, in the order of the enum, so the document is unchanged today).

**Done in A4.** Distribution 0 declares four additive slots in `graph/kind_slots.py`: `openartifact.node-manifests` (a directory of
manifests, a `NodeManifest` or an iterable of them), `openartifact.node-executors` (key = kind; an executor or a `Registered`),
`openartifact.node-validators` (key = the name written as `check:`) and `openartifact.node-client-functions` (key `<category>.<name>`).
Distribution 0 contributes its own 34 kinds, its executors, rules and functions through them (order 100); they are still loaded into
`NODE_TYPES`, `EXECUTORS`, `VALIDATORS` and `CLIENT_FUNCTIONS` at import, so every existing caller is unchanged, and `kinds_of(registry)`
skips them and builds only what other distributions added (nothing global is written). Manifests are read with the extra rules and
functions in a context variable (`manifest.extra_names`), so the shipped tables are never changed. `app._create_app` calls
`kind_slots.activate(...)`, which puts those extras into `NODE_TYPES`/`EXECUTORS` and takes out the extras of the application activated
before: the kinds of one application do not leak into the next one built in the same process (a process holds one active set; two
applications serving at the same time with different distributions would share the last one). A duplicate kind name is refused with an
error in the log (the first by slot order wins; a second executor for a kind is refused by the registry); a manifest of an extra kind
names its menu cluster freely (a new one is appended after the shipped ones). The `behaviour` stays closed (eight values, a `Literal` of
the manifest), so there is no slot for behaviours. With only distribution 0 the golden tests (node kinds, OpenAPI, `/api/node-types`) are
unchanged. The editor needs no JS for a kind of an existing behaviour; a client function a manifest names must exist in the editor's JS,
and a kind that needs its own view has to register it there (`registerView`), which is not part of the slot.

**Done in the database.** (A5) Migration `0103_open_node_kinds` removes the check constraint `ck_graph_nodes_kind` of `graph_nodes` (a batch rebuild of the table; the
guard views are dropped before and made again at the start, as in every rebuild since 0066), so a node of a kind of another distribution can be
stored. No table of known kinds and no trigger replaces the check: the application decides.

* **Write.** A node is stored only if its kind is registered in the running registry, the same answer for the kinds of distribution 0 and for
  every other one: the schemas of the API (`KindName`) refuse a name nobody registers with the error the enum gave, and
  `GraphRepository.add_node`, the only place that creates a node by hand (the API, the assistant tools and the MCP tools go through it), refuses
  it as well (`NodeError`). The copy of a stored draft (the restore of a version) writes the kinds that version holds, as before.
* **Read.** A stored node whose kind is not registered (a distribution was removed later) is kept as it is and treated as a node of an
  unknown kind: the API reads it back (`StoredKindName` passes the plain name on, the documented schema is unchanged), `node_types.node_type`
  gives it the `unknown_type` (label "Unknown kind '...'", no ports, no settings, in no scope, so nothing can be connected to it), the check of
  a graph (`preflight`) reports it as the error `unknown_kind` (which blocks a draft run and needs an acknowledgement to publish), and a
  run that reaches it (a published version) fails the step with a clear reason instead of passing it over. Versions and the history keep the data.
* **Downgrade.** `0103` down puts the check back with the 34 kinds of distribution 0 and **refuses** (a `RuntimeError` naming the kinds, nothing
  deleted, the revision stays) while a node of another kind is stored.
* `alembic check` is unaffected: the model never declared the constraint (Alembic does not compare check constraints).
* The column stays `VARCHAR(16)` in the model; SQLite does not enforce the length, and a kind name is up to 32 characters (the manifest rule).

## Addendum 8: the migrations are chains, one per distribution

The migrations of a distribution are a **chain** of its own: a directory of Alembic revisions, **its own version table** and the
`MetaData` of its tables. The core declares the additive slot `db.migrations` (`openartifact_core/migrate.py`); a contribution is a
`Chain(name, script_location, version_table, metadata, only_model_tables=False, needs=())`. The runner `upgrade_all(registry)` runs the
chains one after the other: in the order of the slot, each after the chains it `needs`; two chains with one version table or one
directory, a need that is not contributed, needs in a circle and a value that is no `Chain` are refused with a `MigrationError`. *(Corrected 2026-12-04, [ADR-133](133-one-refusal-rule-for-every-slot-and-for-discovery.md): a `MigrationError` refuses no distribution; `python -m openartifact.migrate` stops with one sentence and the exit code 2, and the start check stops the start.)* For
each chain it builds an Alembic `Config` whose `attributes` carry `target_metadata`, `version_table` and `only_model_tables`, and calls
`command.upgrade`. The `env.py` of `alembic/` reads these attributes; without them (`alembic upgrade head` on the command line) it
takes today's values, so the command works as before.

**Distribution 0** contributes its chain (`openartifact/migrations.py`, order 100): `alembic/`, `Base.metadata` and the version table
`alembic_version`, whose name and content are unchanged (one row, `0103`). `python -m openartifact.migrate` (new) builds the core and
calls the runner with `alembic.ini` for the logging; the entrypoint of the image runs it under the lock of the data directory instead
of `alembic upgrade head`. With distribution 0 alone the result is the same: the golden test `tests/test_migration_golden.py`, written
before the change, pins the schema after `upgrade head` (`sqlite_master` with normalised SQL), the content of `alembic_version` and
that a database at head is not written (bytes and modification time), for the Alembic command and for the runner alike.

**The rule of the chains: a chain never rebuilds, renames or drops a table of another chain.** It may read it and point a foreign key
at it (as a string in the migration; the metadata of the chains are separate). A rebuild of a table (SQLite `batch_alter_table`)
drops the views and the foreign keys that point at it, so only the chain that owns the table may do it. A chain that is not the first
sets `only_model_tables`: the tables of the others in the database are then not reported as removed. Tables of another chain carry the
prefix of their distribution by convention. `tests/test_core_migrate.py` runs a test-only second chain (a temporary directory with
its own version table `alembic_version_extra` and a table with a foreign key to `tasks`) after distribution 0's: its tables are added,
the schema of distribution 0 and its `alembic_version` stay as they were, and a second run writes nothing.

**Start check, check and downgrade (step B3/B4).** `start_check.problem` keeps judging chain 0 exactly as before (`alembic_version`, the same
messages and the same hint `alembic upgrade head`); only when chain 0 is at its head it also asks every other chain
(`other_chains_problem`): a chain without a row or behind its head says *The database is not up to date for the migration chain 'x'
(revision r, expected h). Run: python -m openartifact.migrate*, a revision its scripts do not know says the database comes from a newer version of
that chain. `current_revision` and `database_state` take the version table as an optional argument (default `alembic_version`). The
guard views read chain 0 only, on purpose: their `SINCE` revisions are chain 0's. **`alembic check` of chain 0** leaves out the tables of
the other chains (`foreign_tables_of`: their model tables and version tables; the runner passes them in `attributes`, on the command line
the `env.py` works them out from the installed distributions, only when it compares), so a table of another chain is never reported
as removed; chain 0 still reports a table it dropped from its own models. `tests/test_core_migrate_chains.py` proves it with a second
chain applied, and that the same check without the filter fails. **Downgrade:** `downgrade_all(registry)` takes the chains back in the
reverse order of the upgrade, `downgrade_chain(registry, name, revision)` one chain; the command `python -m openartifact.migrate
downgrade <chain> <revision>` refuses while a chain that needs it still has revisions. There is no command that empties every
chain (removed by the owner's decision: not needed in operation, destructive); tests call `downgrade_all` directly. **Rebuilds:** `alembic/env.py` runs without `PRAGMA foreign_keys`; a rebuild (`batch_alter_table`) of a chain 0
table that another chain points at then keeps the rows and the reference (pinned by a test). With enforced keys the drop of the old
table cascades into the other chain's rows. So the rule is also a duty of chain 0: **it does not rebuild a table other chains reference
without a note in the migration and in the changelog** (the tables other chains point at are the ones named in their migrations).

**Done since:** every chain is part of the start check (above). **Left for later.** The lifecycle step `database` does not migrate (it never did: the application reports an unmigrated database
and stops); only the command and the entrypoint run the chains. A distribution announcing its chain in the `Distribution` contract
(instead of contributing it in `register`) is not built. A removed distribution leaves its tables and its version table; nothing
cleans them up.

## Addendum 9: global stylesheets, module scripts and windows of the shell are slots

`base.html` and `base_bare.html` no longer name the global files. Two additive slots of the core, `shell.styles` and
`shell.scripts`, take a `ShellAsset(url, stage)`; the URL must lie under `/static/` (the policy is `script-src 'self'`, no inline
script), otherwise the construction raises and the distribution is refused. *(Completed 2026-12-04, ADR-133: the parts of the shell regions and the values of `shell.styles` and `shell.scripts` are checked when the application is built, `check_shell`; a wrong one refuses its distribution.)* The stylesheet stages `bare` (also the sign-in page),
`shell` (before the stylesheets of the components of the regions) and `late` (after them) keep the old cascade order; the order of
the contributions is the order of the links. The dialogs every page carried (reader, help, system) are components of a third region,
`shell.region.windows`, drawn after the icons and before the scripts. Distribution 0 contributes exactly what was hard-wired
(`tokens`, `base`, `components`, `forms`, `layout`, `modal`, `management`; `main.js`; the three dialogs). The rendered HTML of every
page is byte-identical (`tests/test_assets_golden.py` unchanged). `tests/test_shell_assets.py` loads a test-only distribution with one
stylesheet, one module script and one window and checks order and policy; the window rule (`unknown_windows` in
`tests/test_window_rule.py`) checks the windows of the region of any distribution.

**The header.** The page header (`components/header.html`: title, language, theme and sign-out buttons) is one component of a fourth
region, `shell.region.header`, drawn by `base.html` at the same place (inside `.main`, before `<main>`). Distribution 0 contributes
it as `page-header` (100); the rendered HTML of every page stays byte-identical (golden tests unchanged). Its tool buttons are no
slot: they are three fixed buttons bound to `main.js` modules, and a slot for them would have no second user yet.

**Left as it is.** `static/js/main.js` imports this application's own modules; it belongs to distribution 0 and stays one file. The
blocking `theme.js` and the `i18n` data block stay in `base_bare.html`. The page's own module (`{% block scripts %}`) and the
page-specific stylesheets (`{% block page_styles %}`) are still named by the page templates, which are distribution 0's pages.
Windows of a page (the ids in the page templates, `MANIFEST_WINDOWS`) are not global and stay with their pages.

## Addendum 10: background tasks, middleware, error handlers and single routes are slots

What `app.py` still wired by hand around the routers is now four additive slots of the core. **The host keeps** what is genuinely generic:
the factory itself, the `FastAPI` object, the services on `app.state` (wired together, a bigger step), the lifespan's lock of the data
directory, the build of the MCP server (it needs the services; it is `app.state.mcp_app`) and the `/static` mount: the mount only
serves the directories the core merged (slot `assets.static`) and comes after the routers, a position no slot offers; a mount slot would
have one user.

- **`lifecycle.tasks`** (`openartifact_core/lifecycle.py`): a contribution is a `BackgroundTask(name, run, enabled=None)`; `run(app)`
  returns the coroutine (called when the tasks start, so a test can replace what it calls), `enabled(app)` says whether the task runs at
  all. The core ships the step functions `start_background` and `stop_background` (and `BACKGROUND_STEP`); the distribution decides
  where they sit in `lifecycle.steps`. Distribution 0's step `tasks` (700) uses them: the tasks start there, after the steps before it,
  and **exactly as before the MCP lifespan is entered after them and left before they are cancelled**. They are created in the order of the
  slot and cancelled in the same order (not reversed, as the old body did), then awaited together with `gather(..., return_exceptions=True)`
  so a loop does not hold a database connection when the engine is disposed. Distribution 0 contributes `storage` (100), `queue_watch`
  (200) and `sweeper` (300, only with an interval above 0, `openartifact/background.py`). The old body created the sweeper first; it only
  sleeps at first, so the difference cannot be seen and the cancellation order, which can, is kept. `tests/test_lifecycle_golden.py` is
  unchanged. A value that is no `BackgroundTask` is refused with a log line.
- **`http.middleware`** (`openartifact_core/http_stack.py`): a contribution is a `Middleware(cls, options)`, the options a mapping or a
  function `(app) -> mapping`. **The order of the slot is the order a request meets them, the smallest number outermost**; the core
  adds them to Starlette in the reverse order (Starlette wants innermost first), so the effective stack is the one the numbers read
  like. Distribution 0: `security-headers` (100), `host-check` (200), `body-limit` (300), `cross-site-guard` (400), `access-gate` (500),
  `audit-trail` (600, innermost). Starlette's own `ServerErrorMiddleware` stays outside them and `ExceptionMiddleware` inside.
- **`http.error_handlers`**: an `ErrorHandler(exception, make)`, `make(app)` returns the handler. Registered in the order of the slot:
  validation (100), refusal (200), application error (300), configuration error (400), unexpected error (500, it needs the settings
  and the header policy, which is why the handlers are made from the application). The handlers moved to `openartifact/http_stack.py`
  unchanged and still log under the logger name `openartifact.app`.
- **`http.routes`**: a Starlette route or a function `(app) -> route`, appended before the routers are included, so it is tried before
  every router. Distribution 0 contributes `/mcp` (100).

**Fail closed.** Unlike a router, a middleware, handler or route that cannot be built (wrong value, a function that raises) is never
skipped: a stack without its security middleware must not run. Since addendum 14 the failure is attributed to the distribution that
made the contribution (`StackError`, a `FailClosedError`): a **foreign** distribution is refused as a whole and the application starts
without it, a failure of distribution 0 or of the core is no start. (Background tasks follow the lifecycle's rule: a wrong value is
refused with a log line.) Contributions show in the introspection like any slot.

The golden `tests/test_host_stack_golden.py`, written before the change, pins the middleware as registered and as built (class names,
options), the map of exception handlers (order and function name; the module of a handler is not pinned), the position of `/mcp`, and
the answers (status, headers, body shape) to a page, an API call, a missing path, a rejected input, each of the four error kinds
(also with the token and debug on), a foreign host, a body that is too large, a cross-site request and `/mcp`. The route golden
(`tests/test_routes_golden.py`) and the lifecycle golden are unchanged. `tests/test_host_stack_slots.py` shows a test-only
distribution that adds a middleware (a header on every answer, also on what the host check refuses), an error handler, a route and
three tasks (started and cancelled in order, one not enabled).

**Left for later.** The `/static` mount (see above); a task that fails is not
restarted and a task that ends on its own is not noticed (as before).

## Addendum 11: settings of distributions

The `Settings` class of distribution 0 (`openartifact/config.py`, env prefix `OPENARTIFACT_`) was the only place where environment
names were declared, and the start finding "unknown setting" compared every `OPENARTIFACT_*` name against it. Two things were open:
a distribution had no place for settings of its own, and the keys in `app_settings` had no namespace.

- **Slot `settings.env`** (`openartifact_core/settings.py`): a contribution is an `EnvSettings(model, host=False)`, a pydantic settings
  model, contributed under the distribution's own name. The model has its own `env_prefix`, which the core derives from the name:
  `<root><NAME>_` (`NAME` upper case, `-` and `.` as `_`). The root is the prefix of the host's own model. The core cannot name a
  distribution, so the host marks its contribution with `host=True` (at most one) and the others are measured against it. A prefix
  off the rule, a second host, a model without a host and a name claimed by two models are refused (`SettingsError`) when the claims
  are read, which the start does first. *(Corrected 2026-12-04, ADR-133: `SettingsError` is a `FailClosedError`; a foreign model that breaks the rule or cannot be read refuses its distribution, the host's own failure stops the start.)* `read_env_settings` reads every model once at start and `app.state.env_settings` holds the
  instances by distribution name; an instance that exists already is used as it is.
- **Distribution 0's `Settings` stays exactly as it is** and is contributed as the host's own (`host=True`, order 100), keeping the
  prefix `OPENARTIFACT_` and every name it has. The application passes the `Settings` it was made with to `read_env_settings`, so there
  is one instance, not a second read. Not contributing it was the alternative; contributing it makes the host the root of the rule
  and lets the introspection and the start finding treat all models alike.
- **Start finding.** `known_names`, `unknown_settings` and `collect` take the registry (optional); the names a model claims (prefix and
  field) are known. A name with a distribution's prefix that is not a field of its model is still reported, with a "did you mean" from
  all known names. With only distribution 0 the findings are byte-identical (`tests/test_settings_golden.py`, written before the change,
  with the misspelled names the browser tests use).
- **Introspection** (`openartifact registry`, `GET /api/system/registry`): a list `settings` with distribution, prefix, `host` and the
  names of the fields, and a section in the text. Never a value.
- **Namespace of `app_settings`** (`openartifact/settings_keys.py`): distribution 0 keeps its keys (no data change). Every other
  distribution starts its keys with `<name>.`; `settings_key` makes such a key, `check_settings_key` refuses one outside the
  namespace, and both refuse a key longer than the column (64). Personal settings: `personal.<field>` for distribution 0 (unchanged),
  `<name>.personal.<field>` for others (`personal_key`; the form comes through the forms slot). **A distribution must not be named
  like a key group of distribution 0** (`personal`, `run`, ...); the loader checks this (see addendum 13).
- **Done in addendum 17:** the personal settings are bound to the acting person (`personal.<person>.<field>`).

## Addendum 12: services

The ~25 services that `_create_app` wired onto `app.state` are a slot of the core, `app.services` (`openartifact_core/services.py`).

- **Slot and contract.** A contribution is a `Service(name, build)`; `build(app)` returns the object stored as `app.state.<name>`.
  `build_services(app, registry)` runs once in `_create_app`, after the registry is frozen (and after the assets, forms, navigation and node
  kinds, which are results of the registry and no services), and builds in the order of the slot. A service may read every earlier one from
  `app.state`. What a builder hands on as a function (the board tools of a run, the artifacts of a node) reads later services when it is
  called, as before.
- **Fail closed.** (Since addendum 14 the failure refuses the foreign distribution as a whole instead of stopping the start; distribution 0's still stops it.) Services are not optional (unlike a router or a form): a name that is already on `app.state`, a name that is no plain
  attribute name, a value that is no `Service` and a `build` that raises stop the start with a `ServiceError` naming the distribution and
  the service. A distribution cannot replace a service of another; it must take a new name.
- **Introspection.** The slot shows in `openartifact registry` and `/api/system/registry` with the key, the order and the owner of each
  contribution; `services_of(registry)` returns `(distribution, name)` and never an object.
- **Distribution 0** (`openartifact/app_services.py`, one builder per service) contributes its services 100 apart in the order they were
  wired in: `event_bus`, `security_log`, `startup_findings`, `handbook_lock`, `secret_store`, `credentials`, `comments`, `activity`,
  `observe`, `telemetry`, `engine`, `assistant_board`, `assistant_notices`, `storage`, `guards`, `artifacts`, `artifact_fields`, `agents`,
  `providers`, `runtimes`, `oidc`, `sessions`, `mcp_app`. The wiring is unchanged; `mcp_app` (the MCP server) is a service too, it only needs
  the earlier ones. `app.py` now sets `app.state.settings` and builds the registry, then runs the slot, then installs middleware, handlers
  and routes.
- **Stays in `app.py`**, because it is not a service or the services need it first: `app.state.settings` (every builder reads it; it cannot
  come out of the slot because a contribution is made before any settings exist), `app.state.core` (the registry the slot is read from),
  and `forms`, `navigation` and the node kinds (results of the registry that other code reads; they have no dependency on a service).
- **One deliberate difference in the order.** Before, the first seven services were made before the registry and `settings` between
  `providers` and `runtimes`. Now `settings`, `core`, `forms` and `navigation` come first and the services follow in their old order. No
  service reads the registry while it is built, and the middleware and the lifespan only run later, so nothing observable changes;
  `tests/test_services_golden.py` records the names, the types and this order.
- **Tests.** `tests/test_services_golden.py` (names, qualified types, order of `app.state`), `tests/test_services_slot.py` (hundreds, a test-only
  distribution adds a service that reads `event_bus`, visible on its own app only; a taken name, a name of the host, a failing build and a
  value that is no service stop the start). The golden tests of routes, host stack, lifecycle, assets, forms, node kinds and migrations are unchanged.

**Left for later.** The settings (the `Settings` class and `app.state.settings`) are the next step and the host would then read them from
a slot of their own; a service cannot be replaced by another distribution, only added (a replaceable service would be a different slot).

## Addendum 13: example and naming rules

A distribution that is added from outside was proven to work end to end (installed as its own package, announced in the entry-point
group, with a navigation entry, a router and translations). The proof is now in the repository and the names it relies on have rules.

- **Example** (`examples/notes-distribution/`): the package `openartifact_notes_example` with its own `pyproject.toml` (hatchling) and
  the entry point `notes = openartifact_notes_example:distribution`. It contributes the entry `notes` to `openartifact.nav` (order 250,
  between Pipeline and Executions), a router with `GET /notes`, and `nav.notes.label`/`nav.notes.tooltip` in English and German; a
  `layout.yaml` shows the layout file (`openartifact.nav: [notes, board]`). It is **not** part of the wheel (`packages` names only
  `openartifact` and `openartifact_core`), not in the image (the `.dockerignore` is an allow-list) and not in the default install. It is
  linted and type-checked with the rest of the repository. `tests/test_example_distribution.py` loads it from its source path (no
  installation) and checks the order of the navigation, the route, the German label, the owner in the registry tree and the layout.
- **Name of a distribution** matches `[a-z][a-z0-9-]{0,31}` (`NAME_PATTERN` in `openartifact_core/loader.py`): the name becomes a prefix
  of keys, tables and environment names, so it has to be safe in all of them. A name that does not match is refused with a logged
  sentence that names the pattern. `openartifact` stays valid.
- **Reserved names.** `load(..., reserved=...)` takes names the host keeps for its own key spaces; a distribution called like one is
  refused (log and registry). The core carries no list: distribution 0 passes `RESERVED_KEY_SPACES`
  (`openartifact/distribution.py`): the first segments of the keys it keeps in `app_settings` today (`assistant`, `board`, `cards`,
  `execution`, `handbook`, `history`, `personal`, `run`, `storage`, `ui`). A test checks that the keys in the code stay inside the list.
- **Table namespace.** Every table of the metadata of a chain that does not belong to the host starts with `<name>_` (`-` as `_`:
  `table_prefix`). `chains_of` checks this before anything runs and raises `MigrationError` that lists the tables without the prefix
  (so `upgrade_all`, `downgrade_all` and the commands refuse alike). *(Corrected 2026-12-04: the commands stop with one sentence, see the note in addendum 8.)* Distribution 0 is exempt: the host is the distribution whose
  settings model is contributed with `host=True` (addendum 11), and its tables keep their names. The version table of a chain is not
  covered by the rule; its name is the chain's own (`alembic_version_<name>` by convention).

## Addendum 14: refusals are visible, and a foreign distribution that cannot be built is refused whole

**Decision of the owner.** The fail-closed slots stay fail closed (security before availability), but a failure must not be only a line in the
container log: it appears where the application already shows problems of the start to the operator, the startup findings (card #295;
ADR-101 and ADR-106 addenda).

- **Every refusal is a finding.** Each entry of `Registry.refused` (any slot, any reason: a name, the range of the core, a missing need, a cycle,
  a failing `register`, a duplicate key, and the new one below) becomes the finding `distribution_refused` with severity `warning`, the
  distribution as subject, and a sentence with its name, version and the registry's reason (first line, at most 300 characters)
  (`startup_findings.collect`, `distribution_refused`). It is identified by its fingerprint like any finding: the same refusal is one row and keeps
  its acknowledgement over restarts, and when the refusal is gone the unacknowledged row is deleted at the next start. It is no runtime
  code: a start knows the refusals, so it may delete a finding that is gone.
- **A foreign distribution that cannot be built is refused whole.** The services, middleware, error handlers and routes need the application
  (`(app) -> ...`), so they are built after the registry is frozen. A contribution that fails there raises a `FailClosedError`
  (`ServiceError`, `StackError`) that names the distribution. `app._create_app` then builds again from the start with `build_core(refuse={name: sentence})`:
  the loader refuses that distribution before it registers anything (so no route, service, asset, kind or migration chain of it is there; the ones that
  need it are refused too, "which was refused") and the application starts without it. This keeps "fail closed" for its traffic and puts
  the refusal into the registry (`openartifact registry`, `GET /api/system/registry`, the start line) and so into the findings. The sentence
  carries the kind of the error, never its text (the text may hold a value); the full text with the traceback is in the log. A build is repeated once per
  failing foreign distribution; the translations and templates of a build are those of the process and the last build installs its own.
- **The host and the core stay fatal.** The same failure in a contribution of distribution 0 or of the core is a `StartRefusedError`; `create_app` (what
  uvicorn calls) writes one sentence (`OpenArtifact cannot start: ... (made by <name>, which is the host or the core: it is never left out)`) to the log
  and to stderr and ends with the exit code 2, like `start_check.py` does for a data directory (ADR-101).
- **Left as it was (until addendum 15).** The factory of a router was skipped with a log line, and a step or task of the lifecycle that fails, a
  form name that is taken and a navigation entry were no refusals of the distribution. Addendum 15 changes that.

Tests: `tests/test_refusals_as_findings.py` (foreign middleware factory, wrong middleware value, error handler and service: the distribution is refused,
none of its routes or services is there, the finding is on the API with no value of the error; the ones that need it follow; another reason (duplicate key);
the finding goes away with the refusal; the host failing is exit code 2 with one sentence; without a refusal no finding), `tests/test_services_slot.py`
and `tests/test_host_stack_slots.py` (moved from "stops the start" to "refuses the distribution", the slot functions alone still raise), `tests/js/findings-model.test.mjs`.

## Addendum 15: one refusal rule for every slot

**Decision of the owner.** Addendum 14 applied the rule "a foreign distribution that cannot be built is refused whole, a failure of the host or the
core is no start" to the services, the middleware, the error handlers and the routes. The same rule now holds for every other slot, so that a
contribution is never silently dropped and never half there.

- **Mechanism.** Each slot function that builds contributions raises a `FailClosedError` subclass that names the distribution (and a summary with the
  kind of the error, never its text): `RouterError` (`openartifact_core/routers.py`), `LifecycleError` (`lifecycle.check`, called when the application is
  built), `FormsError` (`distribution.forms_of`), `NavigationError` (`navmodel.NavigationRegistry.fill`), `KindsError` (`graph/kind_slots.py`) and
  `AssetsError` (`web/assets.install_assets`). `app._create_app` already builds again without the distribution (a foreign one) or ends with
  `StartRefusedError` and the exit code 2 (distribution 0, the core). The functions alone raise; the refusal is the host's.
- **What is a failure, per slot.** See the table in [extending](../../guides/extending.md#when-a-contribution-fails). In short: a router factory that raises or
  answers with no router, a value that is neither router nor factory; a form that cannot be read or whose name is taken; a navigation contribution that
  is no entry or whose key is taken; a manifest that cannot be read, a kind whose name is malformed or taken, a rule or client function that is
  malformed or taken, an executor of no known kind or that cannot be called; a translation file that cannot be read or defines a key that an earlier
  distribution defines, a template, static or translation directory that is missing; a lifecycle step or task that is none.
  *Completed 2026-12-04 by [ADR-133](133-one-refusal-rule-for-every-slot-and-for-discovery.md): the shell regions and global files, `settings.env`,
  `cli.commands`, `mcp.instructions` and discovery follow the same rule; a migration chain stops the run instead.*
- **Steps and tasks that fail at the start (the lifespan).** The lifespan runs after the application is built and frozen, so a refusal as a whole
  (which rebuilds the application) is not possible there without a restart. The defensive minimum, in `openartifact_core.lifecycle.run(..., host=...)`:
  a step whose `start` raises, or a task whose `enabled` or `run` raises, **of a foreign distribution** is contained: the error is logged, the steps of
  that distribution that already started are stopped at once (in reverse order, a failing stop is logged), its tasks are cancelled, its later steps and
  tasks never start, the other distributions and the host go on. The sentence is the kind of the error. `run` hands the failures to the host,
  which records the finding `distribution_start_failed` (severity warning, headline in `de` and `en`, `findings-model.js`) by recording the whole set of the start again. What cannot be undone at that point stays:
  the routes, pages, forms and kinds of the distribution are there (they were built before the lifespan). The finding says it did not start completely.
  A step or task of the host (distribution 0) fails as before: the error is logged and passes on, nothing before it is stopped. Without a `host`
  (the core alone) every failure passes on. A *stop* that fails is unchanged (logged, passes on).
- **Owner decisions that changed old tests** (`tests/test_routers_slot.py`, `test_forms_slot.py`, `test_node_kinds_slots.py`, `test_lifecycle_slot.py`,
  `test_host_stack_slots.py`): a skipped router factory, a skipped form, a logged kind, a skipped non-step or non-task, and a foreign step that ended the
  application are now the refusal or the containment above; no assertion was weakened, the old expectation was replaced by the new rule.
- **Not changed.** The log line for a template or static file of a later distribution that is shadowed (it is no failure: the first wins); *(superseded 2026-12-04 by ADR-134: such a distribution is refused)* a
  task that fails while the application is running (it is not a start failure); the start with distribution 0 only has no finding.

Tests: `tests/test_refusal_all_slots.py` (per slot family a foreign distribution: router factory and wrong value, forms, navigation entry and key, node
kind, executor without kind, translations, asset directory, background task: refused whole with a finding; a foreign task that fails at the start is
contained; the host's own failure of each family is exit code 2 with one sentence; the golden case has no finding), `tests/test_lifecycle_slot.py` (foreign
step: contained, stopped at once, others unaffected, finding; host step: as before), `tests/js/findings-model.test.mjs`.

## Addendum 16: the tools of the assistant, the agents and the MCP server are a slot of distribution 0

**Before.** A distribution could add pages, APIs and kinds of nodes but no tool. Three hard-wired places held the tools: the names and the
classification of the board tools in `agents/board_tool_names.py` (`READ_TOOLS`, `WRITE_TOOLS`, `RUN_ONLY_TOOLS`, `ASSISTANT_EXCLUDED_TOOLS`), the
tools of the assistant in `assistant/registry.py` (`ASSISTANT_READ_TOOLS`, `ASSISTANT_WRITE_TOOLS`), and a loop plus fifteen decorators in
`api/mcp.py` (`build_mcp`). The agent node *OpenArtifact MCP*, the assistant (`assistant/session.py`) and the MCP server all took the board tools from
`BoardTools` (`api/board_tools.py`).

**Decision.** One slot of distribution 0, `openartifact.agent-tools`, additive. A contribution is a `ToolSpec` (`agents/tool_slot.py`): name (= the
key), description, `classification` (`read`, `write` or `run_only`), `surfaces` (some of `assistant`, `agents`, `mcp`) and `factory`.
`factory(env)` takes a `ToolEnv` (the surface, the actor's name, a way to a database session, inside a run the execution id) and returns an **async
function with typed arguments**: the input schema is derived from it by the very mechanism the board tools use (the MCP SDK's), so the three surfaces
see one schema. Distribution 0 contributes its 43 board tools (`BOARD_SPECS`, the factory is `None`: the tool is a method of `BoardTools`) and its 30
tools of the assistant (named by `agent_tools.py`, implemented in `assistant/`) in exactly the order the surfaces listed them, 100 apart. The old
constants are views: `board_tool_names.py` derives `READ_TOOLS`, `WRITE_TOOLS`, `BOARD_TOOLS`, `RUN_ONLY_TOOLS`, `ASSISTANT_EXCLUDED_TOOLS` from `BOARD_SPECS`
(the callers did not change).

**Foreign tools.**

- **Where they appear.** After distribution 0's tools on each surface, in the order of the slot among themselves: `allowed_tools()` of the assistant,
  the *Tools to include* of the agent node (and the rule `board_tool_names` that checks the names), `tools/list` of the MCP server. Distribution 0's own
  order is unchanged whatever number a foreign tool uses.
- **Names.** The key is the name and has to be `[a-z][a-z0-9_]{0,47}`. A name distribution 0 uses (board tool, tool of the assistant: the registry's rule
  "a key is in a slot once" refuses the distribution) or that is one of the tools only the MCP server has (`MCP_ONLY_TOOLS`), or that an earlier distribution
  uses, is refused. A tool without function or description is refused. The refusals but the first are `ToolSlotError`s (`FailClosedError`): the
  application is built again without that distribution (addendum 14) and the refusal is the startup finding `distribution_refused`. The registry's own
  refusal (the duplicate key) is the same finding.
- **Classification is enforced by the surfaces, not by the tool.** A spec says `read`, `write` or `run_only` and nothing else; there is no way to say "exempt".
  On every surface a tool that is not `read` is built with `Tool.writes = True` (`agents/board_toolbox.py`): the agent node holds it back while *Allow writes*
  is off and a dry run does not run it; the assistant lists it as a write tool (`write_tools()`), freezes and offers it only with *Allow writes*, spends the write
  budget of the session on every call (`limit_board_tools`), tells the security log `assistant.tool_write` after a successful call and `assistant.tool_refused`
  for a refused one (`AuditedToolbox`), and frames **every** answer of a tool of another distribution as data (`frame_added_tools`; it is not known to carry no text of
  others). A `run_only` tool is allowed on the surface `agents` only. On the MCP server a call needs the API token like any tool; the HTTP stack's audit
  trail records the request. The MCP server has no read-only mode of its own today (a decision still open); a foreign write tool is registered like the board's write tools and so is
  subject to whatever gate the server later gets.
- **Not slots.** The tools only the MCP server has (`get_stop_switch`, the storage, secret, agent, provider, guard and observe tools, `heartbeat`) need
  its services and stay in `build_mcp`; their names are reserved. The agent tool nodes of other kinds (HTTP, Code, search, MCP clients) are node kinds
  (addendum 7), not tools of this slot. A foreign tool gets no event bus and no services: only the session, and what its distribution keeps in its own closure.

Tests: `tests/test_agent_tools_golden.py` (written before the change: per surface the names in order, descriptions, input schemas and writes flag of the assistant, the
agent node and `tools/list`, plus the constants; unchanged after, `tests/fixtures/agent_tools_golden.json`), `tests/test_agent_tools_slot.py` (distribution 0's
slot in order, the constants as views, a read and a write tool visible on the surfaces they name, held back without *Allow writes*, dry run, assistant frame,
audit and write limit, the refusals as findings), `tests/test_example_distribution.py` (`list_notes`).

## Addendum 17: the acting person is resolved by distribution 0 itself, the personal settings belong to a person

**Decision of the owner.** (a) The personal settings are bound to the acting person, existing values are moved to it. (b) Authentication stays what it
is (one operator, the environment token, a browser session, managed tokens); what is new is one place that answers *who is the acting person*.

- **The person.** `ActingPerson(id, name)` (`openartifact/identity.py`): a stable id (`[a-z0-9][a-z0-9_-]{0,23}`: it is one segment of a key in
  `app_settings`, so it has no dot and is short) and a display name. Distribution 0's default person is the operator, **`owner`** ("Owner"): the
  same person for the environment token, a signed-in browser (also an SSO session) and an installation without a token.
- **The resolver.** `openartifact/identity.py` answers the question in one place, by a function `(Evidence) -> ActingPerson | None`. `Evidence` is
  what the gate found: how the request got in (`admin`, `session`, `managed`, `open`), the name of a managed token, the SSO subject, and the request
  headers. The default returns the operator for `admin`, `session` and `open` and **nobody** for `managed`: a token that is no person (an integration,
  an external agent, the MCP token) stays what it is today and does not become the operator. It is distribution 0's own seam, no slot of the registry.
- **When.** Once per request, by the gates of `security.py` (`AccessGate`, `require_api_token`, `TokenProtected`) right after they let the request in
  (`establish_person`); the answer is the context variable `identity.acting_person`. The resolver never decides whether a request may come in
  (that is, as before, the gate), only whom it acts as. A resolver that raises or answers something that is no `ActingPerson` leaves
  the request **without a person** (logged, no value written); that grants nothing and refuses writing personal settings (403), reading answers the
  operator's values as for an integration.
- **Core or distribution 0?** The core has no sign-in, no tokens and no settings of a person; the question only exists where an application
  authenticates, so it is answered in distribution 0 (`openartifact/identity.py`). The resolver sees credentials (headers); it is trusted like middleware.
- **Personal settings.** Key `personal.<person>.<field>` (`<name>.personal.<person>.<field>` for another distribution; `personal_key(dist, field,
  person)`), chosen over a new table because `app_settings` stays the one place of settings (same API, same cleaning, same backup) and the exact keys
  are read with an `IN` list (an `_` in an id is no `LIKE` wildcard). `personal_settings.load/save` take the person; by default the acting person, and the
  operator where nobody acts (a run, a background task, a managed token). **The engine's limits are the operator's:** the runner (parallel limit, quota,
  decimal separator frozen into a run) and the storage policy read the operator's settings explicitly, and a `PUT` of another person does not move the
  engine. Which of these should be per person once there are several is a later decision.
- **Migration 0104** moves every `personal.<field>` to `personal.owner.<field>` and every `<name>.personal.<field>` to `<name>.personal.owner.<field>`
  (only rows with exactly one segment after `personal.`; a second run moves nothing; if the new key exists, the old row, written by an older application,
  wins). The downgrade moves the rows of `owner` back and refuses (nothing deleted) while another person has settings. `app_settings` is only updated,
  never rebuilt, so the guard views are no obstacle (tested with views installed).
- **Not changed.** The format of the audit trail (`security.actor()`), of the activity and of the author of a comment is unchanged; the person is not
  written there yet (old rows stay readable by construction). The assistant, external agents and MCP act as before.
- **Tests.** `tests/test_acting_person_golden.py` (API answers and rendered page, written before the change and unchanged after),
  `tests/test_acting_person.py` (default resolver, ids, two persons with separate settings (the resolver stood in for in the test), no person, failing resolvers, an async one,
  the migration both ways with guard views, the API after the
  migration). Changed tests: the head revision (`0104`) in `test_core_migrate*.py` and the golden schema (only the version and its digest), and
  `personal_key` in `test_settings_slots.py` takes the person (the key shape changed on purpose).

## Addendum 18: page regions

The shell had regions (addendum 9); the content of a page did not: every page template hard-coded its tabs, buttons and windows. Step 1 of the
extension of distribution 0 as a base gives the page its own regions, with **one** page migrated as proof.

- **Core** (`openartifact_core/regions.py`): `PageComponent(template, stylesheet="", module="", config=None)` (frozen; `stylesheet` and `module`
  are URLs under `/static/` by the rules of `ShellAsset`, checked by the shared `check_static_url`); `declare_region(ctx, slot, page, description,
  contract)` declares an additive slot of the distribution and keeps the page id and the contract (`Slot.meta`, shown in the slot's description
  in `openartifact registry` and `GET /api/system/registry`, so the API schema does not change); the template functions `region(slot)` (the parts in
  order), `render_region(slot)` (their templates drawn in the context of the page) and `region_styles(page_id)`. The core names no distribution.
- **Page assets.** A route passes a `page_id`; `base.html` links the stylesheets of the regions of that page after the stylesheets of the shell and
  before `{% block page_styles %}`. A page without region stylesheets emits nothing, byte for byte.
- **Refusal.** After the assets are installed, `check_regions` checks that every part is a `PageComponent` and its template exists; a part of a
  foreign distribution that is not raises `RegionError` (a `FailClosedError`), the distribution is refused as a whole and the refusal is a startup
  finding (addendum 14). Distribution 0 failing the check is no start.
- **Adaptation.** Reading a region goes through one function (`regions.components`); that is where hide and replace will act when contributions
  get an adapt level. Nothing of it exists yet; a part cannot be hidden or replaced.
- **Proof page.** The tabs of Settings > Personal: the slot `openartifact.settings.tabs` (page id `settings.personal`), built-ins `general` 100,
  `storage` 200, `execution` 300, `runtimes` 400, `assistant` 500. A component's template draws the tab button, `config["panel"]` names the
  template of its panel. The markup is the old markup moved into `templates/regions/settings/<key>.html` and `<key>_panel.html`; the rendered pages
  are byte-identical in English and German. The contributions live in `openartifact/ui/regions/settings.py` (called from `register()`); not under
  `web/` because the import rule keeps distribution 0 from importing the web layer. The contract of the region (the `role`, `data-tab`, `aria-controls`,
  `st-panel-<name>` hooks that `components/tabs.js` reads) is in the slot's description.
- **Example.** `examples/notes-distribution/` adds a Notes tab with its panel at order 250.

Tests: `tests/test_page_regions.py` (URL rules, declaration and description, a foreign part at its number with `t()` and its stylesheet on its page
only, layout, refusal of a wrong value and of a missing template as finding), `tests/test_example_distribution.py`. Known: `tests/test_assets_golden.py`
fails at its translations part on the tip before this step (one key more than the golden); the pages were compared against the tip separately.

## Addendum 19: adapt levels and the `hide` section of the layout file

Distribution 0 is meant to be a base that others extend and adapt. Step 0 of that plan gives the *operator* a way to take parts of the user interface
away, and every contribution a way to say how far that may go. Distributions adapting each other (`ctx.adapt`) is a later step and not part of this one.

- **Level.** `ctx.contribute(slot, key, value, order=..., group=..., adapt=...)`; `Contribution.adapt` is one of `ADAPT_LEVELS`:
  `locked` (never hidden), `ordered` (the default and what every contribution was until now: the layout may reorder it), `hidable` (the layout
  may hide it) and `replaceable` (hidable, and meant to be replaced by one other contribution; the replacing comes with `ctx.adapt`).
  An unknown level refuses the distribution with a sentence like any other wrong call to the registry.
  *Corrected 2026-12-04: the only reader of the level is the hide check of the layout file, so `locked` and `ordered` differ in nothing else
  and `replaceable` behaves as `hidable`; replacing was not built.*
- **`hide` in the layout file** (`OPENARTIFACT_LAYOUT`, `openartifact_core/layout.py`): `hide: {slot id: [keys]}` next to the order lists; `hide` is the one
  name the file reserves. `read_layout_file` returns `LayoutFile(order, hide)`, `read_layout` still the order only. A wrong shape is a sentence (the
  file is ignored as before).
- **One read point.** `Registry.freeze(layout, hide)` removes the hidden keys before it arranges the slot, so `Registry.contributions(slot)` (what the
  navigation, the page regions through `regions.components`, the shell regions and every other reader call) never returns them; `Registry.hidden(slot)`
  lists them. Hiding a key of a group removes that member only.
- **What is not applied.** A key whose level is `locked` or `ordered`, a key that does not exist, a slot that does not exist and a slot with one provider
  stay as they are; `Registry.hide_refused` records slot, key and
  reason, the log says it at WARNING, and the start finding `layout_hide_refused` (warning, subject `<slot> <key>`) names it. It is a finding, never a
  refusal of a distribution. The finding uses the generic headline *System finding* with the sentence of the server, so that no text key (and no golden
  of the translations) changes.
  *Superseded 2026-12-04 by [ADR-132](132-the-layout-file-arranges-only-arrangeable-slots.md): order lists and `hide` apply only to arrangeable
  slots; an entry for another slot is the same finding (`layout_hide_refused`, also for an order list).*
- **Order rule for `locked`.** A group sorts as one item and its members are not listable by the layout (the rule since addendum 2): a locked member cannot
  be moved out of its group. A layout may still move a locked single entry or a group as a whole; `locked` is about being there, not about the place.
- **Hide is UI only.** It changes what the pages draw and what the navigation and the page regions list. APIs, permissions, the data and the routes behind a
  hidden page are untouched; hiding is never a security control. Whoever needs to forbid something uses permissions, not the layout file.
- **Distribution 0.** Locked: the navigation entries `settings` and `settings/credentials`, the shell components `main-navigation` (it holds the way to the
  settings) and `page-header` (the sign-out), the window `system` (the system's report, which holds the start findings), the routers `secrets`, `credentials`,
  `sessions`, `session-check`, `security-events`, `startup-findings` and `system` and the services `security_log`, `startup_findings`, `secret_store`, `credentials`, `oidc`
  and `sessions`. Hidable: the navigation entries `board`, `pipeline`, `executions`, `assistant` (with its divider) and the sub-entries `actions`, `guards`,
  `agents`, `providers`, `personal`, and the personal settings tabs `storage`, `execution`, `runtimes`, `assistant` (not `general`). Everything else stays
  `ordered`. Not contributions today and so not in the list: the STOP banner (markup in `base.html`), the Changes and History tabs (parts of their pages)
  and the start findings (a section of the system window). They are locked by being no slot at all; when they become regions they start `locked`.
  `tests/test_adapt_levels.py` pins both lists.
- **Pages.** The script of the personal settings builds a panel only when its element is in the page, so a hidden tab leaves a working page. The other
  page scripts name their elements and modules directly; a hidable part of another page needs the same care (the next steps of the plan).
- **Seen.** `openartifact registry` (text) shows `[hidable]` etc. on contributions that are not `ordered`, a section *hidden by the layout* and one for the
  *layout hides not applied*; the summary line counts them. `openartifact registry --json` and `GET /api/system/registry` keep their schema (the
  routes golden pins the OpenAPI document); the level is available as `Registry.describe(adaptation=True)`.
- **Not done.** `CORE_API_VERSION` stays `1.0` (a bump would change a pinned value; the argument `adapt` is optional and ignored by nobody). *(Corrected 2026-12-04, ADR-135: `CORE_API_VERSION` is `1.1`.)* The levels
  of the rail entries, the shell modules and the other page regions follow with their steps.

Tests: `tests/test_adapt_levels.py` (every level, an unknown level, hide of hidable and replaceable keys, what cannot be hidden with its reason, the group
rule, the layout file shape, the audit of the locked and hidable lists, the personal settings tab and a navigation entry gone from the pages, the findings,
the text of the registry); the goldens (assets, shell, routes, services) are unchanged.

## Addendum 20: client modules of a page region

A page region (addendum 18) fills the HTML; a page also has a script that builds what the parts need. Step 2 of the extension of distribution 0 as a base
makes `PageComponent.module` work: the page runs the modules of other distributions next to its own parts.

- **Client slot.** `openartifact/static/js/registry.js`: `runSlot(slot, { builtins, ctx })` runs the built-in parts (factories the page imports statically, by
  key) and the foreign modules of the manifest in the manifest's `order` (parts it does not name follow: built-ins, then modules), `import()`s each module
  and calls `export default (ctx, config)`. `ctx` is the facade the page documents for its slot plus `key` and `uiApi`. A module that does not load, has no
  default function or throws is caught, logged (`console.error`: the client has no other logging yet) and skipped; the page is never broken by it. A built-in
  that throws is not caught (the page's own bug). `UI_API_VERSION` (1) is exported and sent in the manifest (`api`); a test pins both sides to the same number.
- **Manifest.** `openartifact_core.page_modules(registry, page)` builds, per region of the page that has at least one part with a `module` from a distribution
  other than the region's owner, `{entries: [{key, module, config, order}], hidden: [], replaced: {}, order: [every key of the region]}`;
  `openartifact/ui/modules.py` wraps it as `{"api": UI_API_VERSION, "slots": {...}}`. `base_bare.html` emits it as a data block after the dictionary
  (`<`, `>`, `&` escaped), **only when there is one**: distribution 0 alone changes no page by a byte (assets and shell golden unchanged). No inline script
  exists, so the content security policy is unchanged (the modules are files under `/static/`). `check_regions` refuses a distribution whose part has a
  `module` and a `config` that is not JSON.
- **Not yet.** `hidden` and `replaced` are in the format and empty; the client reads nobody's. They come with the adapt levels.
- **Proof.** `settings/personal-page.js` runs `runSlot("openartifact.settings.tabs", ...)` with the factories of `settings/personal-panels.js` (storage,
  execution, runtimes, assistant panels as they were built before; `general` has none). The list of built-in keys is `settings/personal-tabs.js`;
  `panelFactories` refuses to run if its factories are not exactly those, and `tests/test_page_modules.py` compares the list with the server's region.
  The facade of this slot: `root`, `tabs` (`select`, `setVisible`), `banner`, `request`, `t` and `panel(key)` (the tab's panel element). The page now takes
  the tab names for `#hash` from the DOM, so the hash of a foreign tab opens it.
- **Example.** The Notes tab of `examples/notes-distribution/` has `static/notes/settings-tab.js`, which fills one line of its panel.

Tests: `tests/js/registry.test.mjs`, `tests/js/personal-tabs.test.mjs`, `tests/test_page_modules.py` (manifest only on a delta, escaping, no inline script,
parity of both sides), `tests/test_example_distribution.py`, and in the browser `tests/e2e/test_personal_settings.py` (the module of the example ran, a
module that fails to load is skipped).


## Addendum 21: the executions page and the flow panel are slots

Step 7 of the extension of distribution 0 as a base. The executions list (`/executions`) is a table that the server draws (header, row template) and
the page script fills; the flow page of one execution has a side panel with registers. Both are made of parts now (regions, addendum 18; client slots,
addendum 20), so another distribution that needs `openartifact` adds a tile, a filter, a column, a row action or a register without editing them.

- **Regions** (page ids `executions` and `execution-flow`, `openartifact/ui/regions/executions.py`, one line in `register()`; the routes pass `page_id`):
  | Slot | Built-ins (order) | A part is |
  |---|---|---|
  | `openartifact.executions.summary` | running 100, failed_24h 200, done_24h 300, total 400 | the button of a tile (`data-summary=<key>`, `data-summary-value`) |
  | `openartifact.executions.filters` | search 100, pipeline 200 (place `bar`), status 300, started_by 400, kind 500, ended 600, started 700 (place `panel`) | a field of the filter form (inputs named like their query parameter); `config["place"]` is `bar` or, by default, `panel` |
  | `openartifact.executions.columns` | select 100, status 200, artifact 300, number 400, pipeline 500, time 600, duration 700, origin 800, steps 900, note 1000, actions 1100 | the header cell (the template) and the cell of the row template (`config["cell"]`, a `td` with `data-column=<key>`) |
  | `openartifact.executions.row-actions` | stop 100, delete 200 | one button in the actions cell (`data-row-action=<key>`) |
  | `openartifact.execution-flow.panels` | overview 100, trace 200, context 300 | the tab and the tab panel (`config["panel"]`) of a register |
- **Golden first.** The markup of every built-in part moved verbatim into `templates/regions/executions/<area>/<key>.html` and
  `templates/regions/execution_flow/<key>[_panel].html` (the partials carry their own indentation; `{% endfor %}` stands in front of the next line), so
  `/executions` and `/artifacts/x/executions/x` render byte for byte as before: `tests/test_assets_golden.py` is unchanged and green; a diff of the two
  pages before and after is empty. The actions cell is the region of the row actions (`render_region`), so the row template is the same text.
- **Client slots.** `executions/page.js` loads the four slots (`executions/parts.js`, `loadParts`, before the page object is built) and gives the page's
  components what they return; `flow-page.js` loads the panel slot. The built-in columns and row actions are the factories of `executions/columns.js`
  (what `ExecutionTable.#fill` did in one function, now one small function per part, called in the order of the slot; the table's own constructor still
  works without parts). The built-in tiles are those of `summary.js`; the built-in filters are the model `Filters` and the `FilterBar` (their factories give
  nothing); the built-in registers are drawn by `FlowPanel` (their factories give nothing). Each list of built-in keys is in a file without a DOM
  (`executions/slots.js`, `execution/flow-slots.js`) and the factories refuse to run when their keys are not exactly those. A foreign part that fails to
  load or throws (also later, in `fill`, `run`, `value`, `mayInclude`, `render`) is logged and skipped: the row, the page and the other parts go on.
- **The facade `ctx`** (versioned with `UI_API_VERSION`, 1): every slot of the executions page gets `t`, `request`; `row-actions` also `reload()`; the
  flow's panels get `t`, `request`, `panel(key)`, `show(key)`. What a module returns: a column `{fill(cell, execution)}`, a row action
  `{fill(button, execution), run(execution)}`, a tile `{filters, value(summary)}`, a filter `{params, mayInclude(execution, values)}`, a register
  `{render({execution, visit, selected})}`. The full text is the comment of the two slot files and the guide.
- **Filters.** `Filters` has `extra`: `{<parameter>: [value...]}`; the parameters a filter module names are read from the address (`fromSearch(search,
  params)`), written back as repeated parameters and added to the query of the list call. An address without them is as before. The API of the list
  decides what a parameter means: one it does not know it ignores (the distribution that adds the filter brings the router that serves it).
- **Flow register in the address.** `#<key>` of a foreign register opens it (the panel reads the names from the tabs it has, no longer a fixed list of three).
- **Parity.** `tests/test_executions_slots.py` reads the built-in keys of the five JS lists in node and compares them with the server's regions.

Not here: hide and replace of a built-in part (adapt levels), and a server filter parameter (a distribution brings its own router).

Tests: `tests/test_executions_slots.py` (built-ins in hundreds, no manifest with distribution 0 alone, a test distribution's five parts in order in both pages and in
both manifests, parity), `tests/js/executions-parts.test.mjs` (built-ins alone, foreign parts in order with the facade, every kind of failure
isolated, extra filters, a foreign tile), `tests/test_example_distribution.py` (the example's five parts), in the browser `tests/e2e/test_executions_slots.py`
(the example's parts in the page and the flow, a module that cannot load is skipped, distribution 0 alone has no manifest) and the existing
`tests/e2e/test_executions.py`, `test_execution_flow.py`, `test_execution_trace.py` unchanged.

## Addendum 22: the commands of the command line and the event catalogue

Two small seams of distribution 0 as a base, in one step.

### Part A: `cli.commands` (a slot of the core)

- **Where.** In the core, because a command line with commands and no distribution at all makes sense (a host may only have commands). The
  rule of the base layer: a slot belongs to the core only if it makes sense with no distribution.
- **Contribution.** `openartifact_core/cli.py`: `Command(name, help, run)` with `run(args: list[str]) -> int` (the exit status). The key is the
  name; `contribute_command(ctx, command, order=...)` also checks the shape (`[a-z][a-z0-9-]{0,31}`, never a leading dash; one line of help).
  `commands_of(registry)` reads them in the order of the slot, `help_text(...)` renders the list. *(Corrected 2026-12-04, ADR-133: a value that is no `Command` of its key's name raises `CommandError`, which refuses the distribution.)*
- **Distribution 0** (`openartifact/cli_commands.py`): `registry` (100), `rekey` (200), `backup` (300), `restore` (400), `external` (500), the order
  of the old dispatcher. Each function imports what it needs when it runs and reads the settings through `openartifact.cli.get_settings` at that
  moment, so what the commands do and when they read the configuration is as before (`tests/test_cli_commands_golden.py`, written first).
- **Dispatch.** `openartifact.cli.main`: when the first argument is a word that is no option, the core is built with discovery (as `registry` always
  did) and the command of that name runs with the rest of the arguments; no such command: the server starts, as ever (an unknown word, `-v` or the
  arguments of a test runner never were a usage error). `registry` is the one command that prints the whole tree.
- **New, the only visible addition.** `openartifact help` (also `--help`, `-h`) prints the usage and the commands with their one line. Until now these
  words started the server.
- **Collisions.** The name is the key, so a name that is taken (by distribution 0 or an earlier distribution) is the registry's refusal of a double
  key: the distribution that came second is refused as a whole with the usual sentence. The command line runs without the application, so there is no
  startup finding: every refusal is printed on stderr (`the distribution X V is refused: ...`) and the other commands still work. A name of a wrong
  shape refuses the distribution in the same way (its `register` hook fails).

### Part B: `openartifact.events` (a slot of distribution 0)

*Moved to the core as `events.types` by addendum 30.*

- **Where.** In distribution 0: the bus, its event types and the page client that listens are all distribution 0's; the core has no events.
- **Contribution.** `openartifact/event_catalogue.py`: `EventType(name, description, payload, browser)`; the key is the name. `payload` is a sentence (the
  keys, or the name of the model); `browser` says whether the page client listens (`EVENT_TYPES` of `static/js/tasks/events.js`). Distribution 0 declares its
  39 types (orders 100, 200, ...); `tests/test_event_catalogue_golden.py` pins the catalogue to the publish calls and to the client's list with the same
  reading the event contract uses, so a new type has to be declared or the test fails.
- **Foreign events.** `contribute_event(ctx, event)`: the name starts with `<distribution>.` (else the distribution is refused, its `register` hook
  fails), and `browser` must be false: the client's list is a static file and is not filled from the catalogue yet (open point). A declaration made
  around the helper (a plain `ctx.contribute`) is a `EventCatalogueError` (fail closed, addendum 14): `catalogue_of(core)` is called when the application
  is built, so the distribution is refused as a whole.
- **Listening.** Any declared type can be listened to with the subscription the bus has: `bus.subscribe()` gives the queue of every event, the type is
  `event.type`. Nothing new.
- **Publishing an undeclared name** is never refused and changes nothing at runtime. In debug mode (`OPENARTIFACT_DEBUG`) the application's bus knows the
  catalogue and logs one warning per undeclared name (`EventBus(declared=...)`); the default bus checks nothing.
- **Visible.** `openartifact registry` lists the slot with its contributions and, in the text form, a section "event catalogue" (name, who declared it,
  browser or server, the sentence). The JSON form is the tree as before.

Open: a foreign event cannot reach the browser until the client's list is built from the catalogue (the page module registry of addendum 20 is the
natural place); the payload is a sentence, not a schema.

Tests: `tests/test_cli_commands_golden.py`, `tests/test_cli_commands_slot.py`, `tests/test_event_catalogue_golden.py`,
`tests/test_event_catalogue_slot.py`, `tests/test_example_distribution.py` (`notes-count`), and `tests/test_core_registry.py` (the core slot list).

## Addendum 23: the settings pages are extension points

Step 4 of the extension of distribution 0 as a base (settings pages). Each slot follows the pattern of addendum 18: `openartifact/ui/regions/<page>.py`
with `contribute(ctx)`, one line in `register()`, the route passes `page_id`, the markup of the built-in parts is moved verbatim into
`templates/regions/<page>/...` so that every page of distribution 0 alone stays byte-identical (`tests/test_assets_golden.py`, unchanged).

- **`openartifact.settings.sections`** (region of `settings.personal`, server and client). A block inside a tab: `config["tab"]` names the tab (a built-in one or
  one a distribution added); the panel templates of the tabs draw the blocks of their tab at the end of the panel, in the order of the slot; a part without a
  tab is drawn nowhere. Built-ins: `storage-database` (the database column of the Storage tab) and `handbook` (the Handbook block of the Assistant tab), both
  `hidable`; the form sections of a tab stay the business of the forms slot. The two panels were already built by `at(selector, ...)`, which gives `null`
  for a block that is not there, so hiding one leaves the rest of the page working. The page runs `runSlot` for the slot after the tabs (same facade as the tabs);
  the built-ins have no module of their own.
- **`openartifact.providers.sections`** (region of `settings.providers`, server and client): the blocks in the content of the page, above the dialogs. Built-in:
  `providers` (new button, introduction, list, empty line), `ordered`.
- **`openartifact.providers.row-actions`** (client slot with a server declaration, additive): a part is a module whose default export `(ctx, config)` returns
  `provider => button | null`; it is called each time the list is drawn, an action that throws is skipped. Built-ins `test` 100, `refresh-models` 200, `edit` 300,
  `delete` 400, all `ordered` (the client reads no `hidden` yet, so no built-in row action is hidable). `ctx` is `{t, request, banner, reload, icon, tool, act}`.
  A part that is only a module names the empty template `regions/module_only.html` (`ui/regions/providers.MODULE_ONLY`).
- **`openartifact.credentials.sections`** (region of `settings.credentials`, server only, additive only): the built-in block `credentials` (the tabs and the two
  tables) is `locked`: it cannot be hidden by the layout (a `layout_hide_refused` finding), and nothing of the page is replaceable. The page runs no module of a
  part: it sees no credential data. The types of a credential are not a slot.
- **`openartifact.handbook.documents`** (data, additive): a contribution is a `Path` to a directory of `<id>.md` pages with the front matter of every handbook
  page; the id starts with `<distribution>-` (so it cannot clash). `openartifact/handbook/documents.py` reads and checks them at the start of the application
  (`HandbookDocumentsError`, fail closed: the distribution is refused as a whole); `sync` writes them together with the pages of the repository on the next
  *Update handbook* (`app.state.handbook_documents`), and a set in the table that lacks one of them, or holds an older text, is not "up to date" even when the
  repository's ETag matches. Nothing is written at the start of the application (as before); `search_docs` and `read_doc` find the pages like any other.
  A distribution cannot change or hide a page of the repository.
- **Tests.** `tests/test_settings_page_slots.py` (a distribution adds into each slot, the layout hides a built-in block, the locked credentials block cannot be
  hidden, parity of the keys of both sides, the handbook documents and the sync), `tests/test_adapt_levels.py` (the lists of locked and hidable keys),
  `tests/test_example_distribution.py`, and in the browser `tests/e2e/test_personal_settings.py` (a hidden tab leaves no console error and the other tabs work),
  `tests/e2e/test_agents.py` (a row action of the example).
- **Example.** `examples/notes-distribution/` adds a block in the Assistant tab, one on the providers and one on the credentials page, a row action and a handbook
  page `notes-overview`.

## Addendum 24: the header tools and the modules of every page are slots

Step 3 of the extension of distribution 0 as a base (the shell). `components/header.html` drew three buttons and `static/js/main.js` imported the modules of every page by name;
both are made of parts now, and a distribution can add to them. Every page with the shell stays byte-identical (`tests/test_assets_golden.py`: only the entry of `js/main.js`
in its list of static files changed, the file being rewritten on purpose; the rendered pages and `tests/test_shell_golden.py` are unchanged).

- **Small core fix first.** A `PageComponent` may have `template=""` when it has a `module`: a part that is only a client module, for which the server draws nothing.
  `region(slot)` (what every page loops over) leaves such a part out, `check_regions` does not look for its template, and a part with neither template nor module is still refused at
  its construction. This replaces the workaround of addendum 23 (`providers.MODULE_ONLY`, the empty template `regions/module_only.html`), which is gone; the built-in row actions of the
  providers page name the page script that draws them as their module (the manifest lists foreign parts only).
- **The page id `shell`.** Both slots are regions of the page `shell` (`openartifact/ui/regions/shell.py`, one line in `register()`). `base.html` links the stylesheets of the page `shell`
  on every page with the shell, and the manifest of the page `shell` is emitted on those pages too (`page_modules_json(page_id, 'shell')`, switched on by `with_shell` in `base.html`; the
  sign-in page is not one of them). With distribution 0 alone there is still no manifest.
- **`openartifact.shell.header-tools`** (server and client). The header is still one locked component `page-header` of the core's region `shell.region.header`; its tools are a region *inside* it
  (`<div class="app-header__tools">`), so the core stays neutral and knows no tool. A part is a template that draws one element plus, optionally, a module. Built-ins: `language` 100, `theme` 200
  (`hidable`), `signout` 900 (`locked`; its template draws the form only when authentication is on). `main.js` binds the language menu and the theme button as the factories `language`
  and `theme` (`signout` is a plain form); every line tolerates a button that is not there. ctx is `{t, request}`.
- **`openartifact.shell.modules`** (client slot with a server declaration, parts without template). Built-ins: `stop-banner` 100 and `system-overlay` 200 (`locked`), `assistant` 300 (`hidable`; it is the five
  modules panel, chat, history, dock and ui-context, run in that order). `main.js` no longer imports them statically: each factory is a dynamic `import()`, so a hidden part is never loaded. A
  foreign distribution adds a module that runs on every page (order after the built-ins by default); ctx is `{t, request}` plus `key` and `uiApi`.
- **`hidden` works now.** `page_modules` puts the keys the layout hides into `hidden` and a region with a hidden part is a delta (the manifest is emitted); `registry.js` `planSlot` does not run a built-in
  that is listed there. The other client slots get this too; the personal settings tabs, which tolerated a missing panel before, now also skip the factory. `replaced` stays empty.
- **Hiding the assistant** hides its user interface only. Three parts belong to it and are hidden one by one: the module (`openartifact.shell.modules: [assistant]`), its panel (the component `assistant` of
  `shell.region.panels`, now `hidable`) and its entries in the navigation. Its API, the agent tools and the MCP server stay. A page that registers a screen reader (`assistant/ui-context.js`) still loads that
  one module by its own static import, so the board and the editors keep telling the assistant what they show when it is asked through the API. A hidden assistant leaves no console error
  (`tests/e2e/test_shell_slots.py`).
- **Locked list.** New: `openartifact.shell.header-tools/signout`, `openartifact.shell.modules/stop-banner` and `/system-overlay`. Hidable: `.../language`, `.../theme`, `openartifact.shell.modules/assistant`
  and `shell.region.panels/assistant`. The STOP banner's markup is still in `base.html` (it is no region; its module is the locked part). `tests/test_adapt_levels.py` pins both lists.
- **Example.** `examples/notes-distribution/` adds the module `static/notes/everywhere.js` to `openartifact.shell.modules`; it marks `<html data-notes-seen>`.
- **Evidence for two changed tests.** `tests/test_example_distribution.py` said the board has no manifest and the executions page has four slots with a foreign module; with the example's module on every
  page both now also carry `openartifact.shell.modules`. The assertions were adapted to say exactly that; nothing else was loosened.

Tests: `tests/test_shell_slots.py` (distribution 0 alone, a tool and a module added, the layout hides a tool and the assistant and the manifest says so, locked parts are refused, parity of the built-in keys with
`static/js/shell-parts.js`), `tests/js/shell-parts.test.mjs`, `tests/test_page_regions.py` (a part that is only a module), `tests/test_adapt_levels.py`, and in the browser `tests/e2e/test_shell_slots.py`
(the module runs on every page, a hidden assistant leaves no console error and the header, the STOP banner and the system window still work).

## Addendum 25: the list pages, the agent editor and the system window are extension points

Steps 9 and 10 of the extension of distribution 0 as a base. Each part follows addenda 18 to 23: `openartifact/ui/regions/<page>.py`, one line in `register()`,
the route passes `page_id`, markup moved verbatim into `templates/regions/<page>/...`; `tests/test_assets_golden.py` is unchanged and green (every page of
distribution 0 alone is byte-identical, also `/pipelines`, `/actions`, `/guards`, `/agents`, `/agents/x` and the system window of every page).

- **List pages: one slot per concept, not per list.** `openartifact.lists.tabs`, `.columns`, `.row-actions` (page id `lists`, which the four list routes pass). The four
  pages are one component (`management-page.js`, ADR-069) and differ only in what an entry is, so a slot per list would be twelve contracts for one; a part names its
  lists in `config["lists"]` (none: all) and a part for two lists is one contribution. Built-in keys are `<list>.<name>` (`pipelines.overview`, `agents.changes`), so a
  layout and the registry tell them apart; the orders are in hundreds per list. The pages draw only a frame on the server, so these are client slots with a server
  declaration like `openartifact.providers.row-actions`; a part is a `PageComponent("", module=...)` (no template, addendum 24; a built-in part names the script `components/list-parts.js`). The manifest of every list page carries the parts of the four
  lists; `components/list-parts.js` keeps those for its list. A tab module returns `entry => {label, render, disabled?} | null`, a column `entry => string | Node | null`
  (added to the line of facts), a row action `entry => {icon, label, run} | null` (a button after the pencil and the bin). `ManagementPage` gets the optional
  `columns` and `rowActions`; a page whose manifest names nothing for its list gets `null` and runs the code it ran before.
- **Levels.** The `versions` and `changes` tabs of every list are `locked` (the trail of what was published and the audit trail, ADR-126). Since addendum 24 the client
  reads `hidden`: the tabs `graph` and `usage` (pipelines, actions), `usage` (guards, agents) and `preview` (guards) are `hidable` (`tabsOf` leaves out a built-in that is
  not in the plan; the panel opens the first tab that is there, and `onShow` of the Versions tab falls back the same way). `overview`, the facts and the pencil and bin
  are drawn by the page itself and stay `ordered`. A hidden tab is a reason for the manifest (`manifestFor` keeps a slot with a hidden part).
- **Agent editor.** `openartifact.agent-editor.tabs` (page id `agent-editor`): `prompts` 100, `inputs` 200, `limits` 300 (ordered: the script binds their fields),
  `versions` 400 (locked, it shows where the agent is used and what was published); `openartifact.agent-editor.sections` (the side column): `status` 100, `options` 200
  (ordered), `quick-test` 300 (`hidable`). Markup in `regions/agent_editor/`; the page runs `runSlot` for both (facade `{root, agentRef, tabs, t, request, panel}`). The
  editor's script does without the Quick test block (no `[data-quick-test]`: no option switch for it, no preview button). The read-only version window is not a
  slot: its tabs are drawn from the data (`version-view.js`) and show the published trail, so they would be locked.
- **System window.** `openartifact.system.sections` is a region of the page id `shell` (addendum 24: the page that every page with the shell has, whose styles and
  manifest are on each of them): one mechanism for "on every page", no second page id in the core. Built-ins `executions` 100 and `findings` 200 are `locked` (what the system reports cannot be hidden). A foreign section is an element and a module; the window
  (`system-overlay.js`, `system-model.js`) puts it after the built-in ones in the order of the slot, opens for its items, closes when no section has any, and
  isolates every call into it. Closing never acknowledges a foreign section unless it says so. Without a manifest the window starts synchronously as before.
- **Startup findings.** `openartifact.system.findings` holds the checks: a `check(CheckContext(settings, names, registry))` returning `Finding`s. The five built-in
  checks (`unknown-settings` 100, `security` 200, `runner-directory` 300, `distributions-refused` 400, `layout-hide` 500, all `locked`) give the findings in the order
  `collect` always gave. A check of another distribution runs after them (at its number), is stamped with the distribution (the code is `<distribution>:<code>`, which is
  also how a stored finding keeps it without a new column; the sentence starts "The distribution X reports:") and may make at most 50 findings; a check that
  raises, returns something that is not an iterable of `Finding` or uses another severity than `warning` and `notice` is isolated: one warning finding
  `<distribution>:check_failed` (kind of the error and its first line only) and the start goes on. The window words these findings with its generic headline.
- **Example.** `examples/notes-distribution/` adds a column on the agents list and a check (`notes:folder_missing`).
- **Not done.** The list slots do not hide or replace a built-in part (no client reads `hidden`); the toolbar tabs of the Actions page (pipeline or guard
  actions) are not a slot; the graph editor is a later step.

Tests: `tests/test_list_slots.py`, `tests/test_agent_editor_slots.py`, `tests/test_system_slots.py` (built-ins and their levels, no manifest alone, a foreign part
in its place, the layout refused where locked, the checks and their isolation, parity with the JS key lists), `tests/js/list-parts.test.mjs`,
`tests/js/system-model.test.mjs`, `tests/test_adapt_levels.py` (the audit lists), `tests/test_example_distribution.py`, and in the browser
`tests/e2e/test_agents.py` (the example's column and finding) with the existing e2e files of the pages unchanged.

## Addendum 26: the graph editor is made of parts

Step 8 of the extension of distribution 0 as a base. The editor of pipelines and actions (`/pipelines/<x>`, `/actions/<x>`; page id `editor`) had its bar and its
dialogs in one template and its registers, blocks and menus in code. Six slots of distribution 0 make them parts that another distribution (which needs
`openartifact`) adds to, and the layout file hides what is `hidable`. The server part and the client part are two commits.

- **Server regions** (`openartifact/ui/regions/editor.py`, one line in `register()`; the routes pass `page_id`):
  | Slot | Built-ins (order, adapt) | A part is |
  |---|---|---|
  | `openartifact.editor.toolbar` | all 100, back 200, publication 300 (locked), spacer 500 (ordered), zoom-out 600, zoom-label 700, zoom-in 800, zoom-fit 900 (the others hidable) | one element in `div.ge-bar`; the spacer pushes what follows to the right edge |
  | `openartifact.editor.windows` | settings 100, new 200, guard 300, credential 400, node-window 500, guard-attach 600, confirm 700, history-rows 800 (all locked) | one `<dialog>` (or the row template) with an id the page script finds |
  The markup of every built-in part moved verbatim into `templates/regions/editor/{toolbar,windows}/`, so both editor pages are byte for byte as before (`tests/test_assets_golden.py`
  is unchanged and green; a diff of the two pages before and after is empty).
- **Client slots** (declared by the same module with module-only built-ins, so the order, `hide` and the manifest work as everywhere; the keys are in `static/js/editor/slots.js`, a test
  compares both sides):
  | Slot | Built-ins (order, adapt) | A foreign part's module returns |
  |---|---|---|
  | `openartifact.editor.tabs` | settings 100 (ordered), dry-run 200, mock 300, observe 400 (hidable) | `{label, applies?(node, type), render(node)}`: a register of the settings window |
  | `openartifact.editor.inspector-panels` | title 100, settings 200 (locked), guards 300 (ordered) | `{applies?, render(node)}`: a block; one before `guards` in the order is drawn with the settings, one after it below the guards |
  | `openartifact.editor.node-window-tabs` | main 100, settings 200 (locked) | `{label, applies?, build({node, type, editor, source, confirm, status}) -> {element, focus?, dirty?, save?}}`: a register of the node window; Done saves it after the kind's own |
  | `openartifact.editor.canvas-menu` | edit 100, settings 200, delete 800 (ordered); rename 300, copy 400, cut 500, duplicate 600, guard 700 (hidable) | `{label, icon?, shortcut?, danger?, applies?, disabledReason?, onSelect(node, targets)}`: an entry of the menu of a node |
  The toolbar and the windows also run their modules (once, on load) with `{t, request, root, bar, kind, id, graph()}`. `editor-main.js` runs all six through `parts.js` (`runSlot`) *before* the editor
  is built; the editor gets the lists and the built-in logic stays code of the editor, keyed. A built-in that is hidden is not in the list: no Dry run register (the Trigger window is plain again), no
  Mock register, pencil or pin, no observe store (no eye), no menu entry. A foreign part that fails to load or throws (also in `applies`, `render`, `build`, `save`) is logged and skipped.
- **What `tabs` means.** The registers of the settings window are two groups in the code (the Trigger's Inputs and Dry run, any other node's Settings and Mock); a generic strip (`inspector.js`) builds
  both, with the same markup and ids as before, and adds the foreign registers that apply to the node. `settings` is the first register of either (Inputs for the Trigger); `observe` is the observe
  mode (the eye in the corner of the canvas and its part of the Dry run register). The *Versions* of a graph are the publication mark of the toolbar (`publication`, locked: the way to what was published); the
  *Versions* tab belongs to the list page. The Conditions of the If node are the node window's `main` register (locked).
- **The `+` menu.** The clusters of the palette are additive across the manifest directories of `openartifact.node-manifests` without a new slot: a directory may bring its own `_menu.yaml` whose `groups`
  are added after those of distribution 0 (a name two directories list is one cluster; a cluster a manifest names but nobody lists is added last), and a kind's `menu.group` puts it there. Placeholders
  (`_menu.yaml` `placeholders`) are distribution 0's alone. `tests/test_editor_slots.py` pins this.
- **Scripts tolerate hidden parts.** `editor.js` does nothing for a toolbar part that is not there (zoom, the label, the way back), and `navigation.js` is only called when the link is.
- **Locked list.** New: `openartifact.editor.toolbar/publication`, every `openartifact.editor.windows` part, `openartifact.editor.inspector-panels/{title,settings}`,
  `openartifact.editor.node-window-tabs/{main,settings}`. Hidable: the toolbar's all, back and four zoom parts, `openartifact.editor.tabs/{dry-run,mock,observe}`, and the canvas menu's rename, copy, cut,
  duplicate and guard (their keys stay). `tests/test_adapt_levels.py` pins both lists (entries added, none removed).
- **Example.** `examples/notes-distribution/` adds a button to the toolbar (between the publication mark and the spacer) and a block in the settings window of a node.

Not here: replacing a built-in part, and the guard editor window's own parts (the library of guards belongs to the list pages).

Tests: `tests/test_editor_slots.py` (distribution 0 alone: built-ins in hundreds, no manifest, regions declared, parity with `slots.js`; a foreign part in its place on both pages and in the manifest; the layout hides and
cannot hide locked parts; the clusters), `tests/js/editor-parts.test.mjs`, `tests/test_example_distribution.py`, `tests/test_adapt_levels.py`, and in the browser `tests/e2e/test_editor_slots.py` (the example's button and
block work; with hidden parts the editor has no console error and zoom, publication mark and menu still work) next to the unchanged editor files.

## Addendum 27: the board is an extension point

Step 5 of the extension of distribution 0 as a base. Each part follows addenda 18 to 25: `openartifact/ui/regions/board.py` (one line in `register()`), the route passes
`page_id="board"`, markup moved verbatim into `templates/regions/board/`. The board `/` is byte-identical in English and German with distribution 0 alone
(`tests/test_assets_golden.py`: the page hashes are unchanged; the one entry that changed is the sampled file `js/tasks/main.js`, which was rewritten on purpose), and it has
no manifest.

- **Two regions the server draws.** `openartifact.board.toolbar` (the strip above the lanes): `search` 100 and `menu` 300 (`ordered`, the page script reads the search box and
  the menu holds the board's settings), `add-lane` 200 (`hidable`); a part is a template that draws one element of the strip, with an optional module (facade `{board, toolbar,
  t, request}`). `openartifact.board.windows`: the windows of the page in the order they had (`add-lane`, `card-rules`, `delete-lane`, `delete-task`, `delete-execution`,
  `delete-comment`, `rename-upload`, `delete-upload`, `answers`, `fields`; hundreds). All `ordered` (the script opens them by id) except `fields` (`hidable`): the script builds
  the fields editor only when its window is there, and the menu item goes with it. The windows of the artifact dialog (`create_task_modal.html`, the children and workbench
  windows) are not part of the region; the delete and answer confirmations stand in it because the byte order of the page keeps them between the other windows. The artifact
  dialog is the next step and may take them over.
- **Four client slots** (parts without a template, like addendum 24): `openartifact.board.menu` (the items of the board's options menu: `fields` 100, `reorder-lanes` 200,
  `archive` 300 hidable, `settings` 400 ordered), `.card-parts` (what a card shows besides its title and body: `chips` 100, `marks` 200, both hidable), `.card-actions` (the buttons of a
  card: `delete` 100, hidable) and `.lane-tools` (the items of a lane's menu: `rename` 100 and `delete` 300 hidable, `settings` 200 ordered). `static/js/tasks/board-parts.js` holds their
  ids and built-in keys (a test compares them with the server) and `planParts`, `menuItems`.
- **Planned once, called per card.** The board draws many cards, so a part never costs an import per card. `tasks/main.js` plans each slot once when the page loads (`planParts`
  runs the registry's `runSlot`: a foreign module is imported there, once, and its default export `(ctx, config)` returns a function) and hands the plans to the board
  (`board.setParts`) and to the lane menu (`laneControls.setTools`); the cards load after the plans are made, and cards that are already there are drawn again once. A card
  then costs a loop over the functions of the foreign parts (nothing when there are none); `board.js` has no `import()`, a test pins that. A foreign card part is a function
  `(task, card) => chip | chip[] | null` with `chip = {text, tone?, hex?, title?}`, drawn after the card's own chips; a card action is `(task) => {icon, label, run(task)} | null`,
  drawn as a small button in the card's corner (a click on it is not a click on the card); a menu part is `() => item | item[] | null` with `item = {label, icon?, onSelect()}` (the lane
  tool gets `{id, title}`). A part that throws is logged and skipped for that card or menu; the board never breaks.
- **Hidden parts.** `hidden` of the manifest (addendum 24) is read: a built-in the layout hides is not in the plan. A hidden `chips` part draws no state, label or question chip; a
  hidden `marks` part draws no colour, format or done mark of the card rules; the hidden bin is removed from the cards and the Delete key does nothing (the key is part of the bin;
  hide is a view, the API and the permissions are unchanged); hidden menu items and lane items are left out; a hidden `add-lane` draws no button (the lane menu and the API remain).
  The delete and archive buttons of the artifact dialog are the next step's. Nothing on the board is `locked`: it shows neither the audit trail nor permissions.
  `tests/test_adapt_levels.py` pins the new hidable list.
- **Not done.** `openartifact.board.bulk-actions` is not created: the board has no bulk bar (`components/bulk-bar.js` belongs to the executions page, whose own slots are addendum 21).
  `openartifact.board.modules` (the page wiring of `tasks/main.js`) is not created: `main.js` is one 780-line wiring of the board, the dialog, the answer windows and the events, in
  which every object reads the others; a slot for it would be a facade of all of them and cannot be minimal. It is a task for the dialog step or later. `replaced` stays empty.
- **Example.** `examples/notes-distribution/` adds a chip on every fifth card and an item "Notes" in the board's menu.
- **Evidence for one changed test.** `tests/test_example_distribution.py` said the board has only the module that runs on every page; with the example's two parts the board's manifest
  also carries `openartifact.board.card-parts` and `.menu`. The assertion says exactly that; nothing else was loosened.
- **Timing.** 200 cards, Chromium, medians of 12 to 16 loads per run: the part of the load from the end of the card list's response to the 200th card in the DOM was 66 ms and 72 ms
  after, 65 ms and 76 ms before; the whole load to the 200th card 760 ms before (744 to 761), 730 to 800 ms after (the differences are within the noise between runs).

Tests: `tests/test_board_slots.py` (built-ins, orders and levels, no manifest alone, a foreign element in the toolbar, the layout hides hidable parts and is refused where `ordered`,
parity with `board-parts.js`, one plan per slot and no import in `board.js`), `tests/js/board-parts.test.mjs`, `tests/test_adapt_levels.py`, `tests/test_example_distribution.py`,
and in the browser `tests/e2e/test_board_slots.py` (the example's chip and menu item, a trimmed board without console errors) beside the unchanged e2e files of the board.

## Addendum 28: the MCP server belongs to the core

Step M1 of the migration. "API and MCP must exist in the core but without function; the sum of all MCP functions from the distributions makes the MCP scope." The API already worked that way (the
core slot `http.routers`, empty without distributions); the MCP server did not: `api/mcp.py` (`build_mcp`) built it in distribution 0, which also contributed the `/mcp` route.

**Before.** `build_mcp(...)` made an `MCPServer("OpenArtifact", instructions=...)`: the board tools (one `BoardTools` set, without the run-only `ask_yes_no`), the tools of the server alone (stop switch, storage,
secrets, agents, providers, guards, observe mode, `heartbeat`; those that depend on a service only when it exists) and the MCP surface of `openartifact.agent-tools` (`foreign("mcp")`).
It was the service `mcp_app` (`streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")`), mounted by the route `mcp` of `http.routes` behind `TokenProtected` (API token or a managed token of the
scope `mcp`), and its lifespan was the step `mcp` (order 800). No resources and no prompts are registered (the capabilities say so, both lists are empty), so there are no slots for them.

**After.** `openartifact_core/mcp.py` hosts the server; three additive slots of the core:

| Slot | A contribution is | Rule |
|---|---|---|
| `mcp.tools` | `McpTool(name, make(app), description=None)` (`contribute_tool`: the name is the key) or `McpToolSet(make(app) -> [Tool])` for names known only when the application is built | `make(app)` runs once when the server is built (after the services) and returns the async function with typed arguments (the input schema comes from its signature, the description from its docstring unless given) or `None` (the tool is not offered). The order of the slot is the order of `tools/list`. |
| `mcp.instructions` | a text | joined with one space in the order of the slot; the server's name is the title of the application |
| `mcp.gate` | a function `(app, asgi_app) -> asgi_app` (`contribute_gate`: `locked`) | all gates apply, the first of the slot is outermost: a gate can only make the entry stricter |

With no distribution the server exists with zero tools (`build_mcp_app`), and it is **not served**.

*Corrected 2026-12-04 (ADR-133): a contribution to `mcp.instructions` that is no text raises `McpError`, which refuses the distribution.*

**Security decisions.**
- *Fail closed, the core has no authentication.* `install_mcp(app, registry, server)` mounts `/mcp` only when `mcp.gate` has at least one contribution; without one nothing is mounted, a warning is logged and
  `openartifact registry` prints `mcp server: NOT served: no distribution provides a gate ...` (with a gate: `served at /mcp behind N gate(s) from ...`). The route is mounted before the routes of `http.routes` and the routers, at the place
  `/mcp` always had (`tests/test_host_stack_golden.py` is unchanged).
- *The gate is an additive slot, not a replaceable one.* A replaceable slot of the core could be filled by any distribution (a foreign one that sorts before `openartifact` would make distribution 0's own `replace` fail, and a
  foreign one could swap the gate for a permissive one). With an additive chain nobody can remove or loosen a gate; a foreign gate only adds a condition. Distribution 0's gate (`api-token`: `TokenProtected` as before, the API token or a managed
  token) is `locked`, so the layout's `hide` cannot hide it: it is a finding `layout hides not applied` (`tests/test_mcp_slots.py`). Hiding stays a user-interface matter and is no security control.
- *Calls keep their protections.* Nothing of a tool changed: the same functions with the same guards (`guarded`, `BoardTools`, the observe and stop-switch rules) and the audit trail of the HTTP stack, which sees the request
  before the gate. `tests/test_mcp_golden.py` pins `initialize`, `tools/list` byte for byte (names, order, descriptions, input schemas), a read and a write call and the answers of the gate (no token, a wrong token).
- *Refusals.* A tool key is its name, so a name another distribution has is the registry's refusal of the later distribution (a finding); a name that collides inside a set, a value that is no tool, a tool that cannot be made and a gate that is no
  function raise `McpError` naming the distribution that made it, and the host refuses that distribution as a whole (addendum 15; `build_services` lets such an error pass instead of blaming the service's owner).

**Distribution 0.** `openartifact/mcp_slots.py` (`contribute_mcp`) contributes its instructions, the board tools (without the run-only ones) and the 15 tools of the server alone, 100 apart in today's order, then one set `agent-tools`
(`mcp.tools`, order after the last) that delivers the MCP surface of the slot `openartifact.agent-tools`, and the gate. The tool functions stay in `api/mcp.py` (`OWN_TOOLS`, `board_tool`, `slot_tools`, `gate`); `build_mcp` is gone. The slot
`openartifact.agent-tools` is unchanged for the assistant and the agents. **One source per tool:** a distribution that gives a tool the surface `mcp` there and the same name in `mcp.tools` is refused (`ToolSlotError`);
a distribution that needs only the core adds a tool to `mcp.tools` directly. The services golden and the lifecycle golden are unchanged (`mcp_app` stays the last service, `mcp` the last step; both use the core's functions). Changed tests, with the evidence:
`test_core_registry` (three new core slots), `test_host_stack_slots` (distribution 0 contributes no route any more; `/mcp` is still before `/brew`), `test_adapt_levels` (`mcp.gate/api-token` is locked), `test_import_structure`
(`openartifact.mcp_slots` is a composition module), `test_core_independence` (the core's MCP host may use the word `mcp`, a reasoned exception for `mcp.py`, `registry.py` and `__init__.py`).

**The MCP library** is a dependency of the one package today (`pyproject.toml`); the core imports it only inside `build_mcp_app`, so a core without it still loads (`tests/test_mcp_slots.py`).

Tests: `tests/test_mcp_golden.py` (before and after), `tests/test_mcp_slots.py` (the core alone: zero tools, not served; a distribution with `needs=()` adds a tool and a gate; several gates; order; a set; collisions; refusals; the gate of distribution 0 cannot be hidden;
one source per tool), `tests/test_example_distribution.py` (the example's `list_notes` is listed and answered through the new path).

## Addendum 29: the artifact dialog, the card rules and the artifact fields are extension points

Step 6 of the extension of distribution 0 as a base. Each part follows addenda 18 to 27: `openartifact/ui/regions/artifact_dialog.py` (one line in `register()`), markup moved
verbatim into `templates/regions/artifact_dialog/` and `templates/regions/card_rules/`. The dialogs are windows of the board page, so every slot has the page id `board`. The board `/`
is byte-identical in English and German with distribution 0 alone (`tests/test_assets_golden.py`: the page hashes are unchanged; the one entry that changed is the sampled file
`js/tasks/main.js`, which was extended on purpose), and it has no manifest. The rail of the dialog (`openartifact.artifact-dialog.rail.<group>`, addendum 2) is untouched.

- **Tabs are drawn twice.** A tab is two pieces of markup in two places (the button in the tab list, the panel after it), so the template of a part is included twice by the same
  loop, once with `dialog_piece == "tab"` and once with `"panel"`; a foreign tab template has the same `{% if %}`. `openartifact.artifact-dialog.tabs`: `details` 100 and `comments` 200
  (`ordered`: the dialog opens on the first and the jump from a history row to a comment needs the second), `history` 300 (`locked`: the executions and the audit trail of the card).
  `openartifact.card-rules.tabs` (the rules of a lane and of the board): `rules` 100 (`ordered`), `states`, `labels`, `sorting`, `header` (hidable, hundreds). The tab list of the
  dialog and the one of the card rules are read from the DOM by `components/tabs.js`, so a foreign tab needs no code in them; what a tab selects is the panel its button names.
- **Sections.** `openartifact.artifact-dialog.sections` are the blocks of the Details panel: `title` 100 and `body` 300 (`ordered`: the script writes into them), `labels` 200 and
  `warning` 400 (the notes of the last save; `hidable`: the script draws them only `if` the element is there). Deviation from the plan, which named "body, fields, context, activity":
  the Details tab holds none of the last three (the fields are the rail's, the context and the activity are in the History tab, which is locked as a whole), so the slot holds what the tab has.
- **Footer.** `openartifact.artifact-dialog.footer` is the footer of the read-only view: `start` 100 (Back and Start processing), `close` 200, `edit` 300, `comments-send` 400, all
  `ordered`. The Save of the form is the footer of the shared form macro, a window of its own that holds the Save and Cancel of every dialog form; it is not part of this region (so
  there is no `save` part to lock: it cannot be hidden or reordered by any layout).
- **Client modules.** A tab or a section with a module is planned once per page (`static/js/tasks/dialog-parts.js`, `planDialog`, the same `planParts` as the board) and the dialog
  calls the planned function `(task, element) => void` each time it draws a saved card (`element`: the panel `#artifact-panel-<key>` of a tab, the part's own
  `[data-artifact-section=<key>]` of a section or null); a card costs no import, a function that throws is skipped and logged. The facade is `{dialog, t, request}`.
- **Tolerant scripts.** A hidden `labels` or `warning` section is not in the markup and `artifact-dialog.js` draws neither; a hidden tab of the card rules leaves no panel and
  `card-rules-dialog.js` gives its pane an element that is not on the page, so the rest works as before (the card rules open on the first tab that is there).
- **Field types.** `openartifact.artifact-fields.field-types` is a client slot, additive only (no built-in is a part: the five types of `model.js` cannot be hidden or replaced).
  A part is a module whose default export `(ctx, config)` returns `{value, label, base, preset?}`: a preset of a built-in type, because the server knows the kinds text, number, boolean
  and choice only (`graph/field_schema.py`) and they stay the core of the data. The editor offers it after its own types; choosing it makes the field the base type with the
  settings of the preset (`max_length`, `min_value`, `max_value`, `integer_only`, `default`, `options`), and a saved field shows its base type. A type that is not usable (a value
  that is taken, a base that is no built-in type, no text) is left out. The slot is planned once when the page loads (`artifact-fields/field-types.js`).
- **Example.** `examples/notes-distribution/` adds a tab "Notes" (template for the button and the panel, module that fills it) and a field type "Percent" (a number from 0 to 100).
- **Evidence for one changed test.** `tests/test_example_distribution.py` listed the slots of the board's manifest for the example; it now also lists the two new ones. Nothing else was loosened.
- **Adapt levels.** `tests/test_adapt_levels.py`: `openartifact.artifact-dialog.tabs/history` is added to the locked list, the two sections and four card-rules tabs to the hidable list.
- **Plan.** The dialog's page wiring (`tasks/main.js`) gets one added block; the board wiring is as merged. Not measured: speed is a topic of its own; the plans are made once per
  page, and `artifact-dialog.js` has no import.

Tests: `tests/test_artifact_dialog_slots.py` (built-ins, orders and levels, no manifest alone, each tab drawn twice, a foreign block and footer element, the layout hides hidable parts
and is refused where `ordered` or `locked`, parity with `dialog-parts.js`, one plan per slot and no import), `tests/js/dialog-parts.test.mjs`, `tests/test_adapt_levels.py`,
`tests/test_example_distribution.py`.

## Addendum 30: the event bus belongs to the core

Step E1 of the migration. Owner decision: a distribution that needs only the core can declare its own events and react to any declared event, without
depending on distribution 0. Composition stays registration-based; the bus is only for reactions between distributions at run time. The same pattern as
addendum 28: the core hosts a neutral mechanism with nothing in it, the distributions fill it.

**Before.** `openartifact/events.py` held `Event`, `EventBus` and `event_stream`; the catalogue (`EventType`, `contribute_event`, `catalogue_of`) and its slot
`openartifact.events` were distribution 0's, so a foreign distribution had to need `openartifact`.

**After.** `openartifact_core/events.py` holds the bus (same semantics: process-local, bounded queues, a slow subscriber is dropped, `close()` ends all
streams, the SSE frame form), and the core slot `events.types` (additive). Helpers: `contribute_event(ctx, event, order=0, host=False)`,
`catalogue_of(registry, host=None)`, `build_event_bus(registry, host=, debug=, max_queue=, max_subscribers=)` (in debug the bus knows the catalogue and logs one
warning per undeclared name; a name is never refused) and `listen(bus, types, registry=None)`, an async iterator over the events of the given types (a type
nobody declared is a `ValueError` when a registry is given). Without distributions the slot exists and holds zero types.

**Rules.** The name of an event of a distribution starts with `<name>.`; the host (`host=True` / `host=<name>`, distribution 0) is exempt like in the table
prefix rule (addendum 13) and keeps its names. A foreign event with `browser=True` is refused (the list of the page client, `static/js/tasks/events.js`, is a static
file; filling it from the catalogue through the page manifest is **not done**: it touches the page client every page imports). A declaration around the helper is an
`EventCatalogueError` naming the distribution (addendum 14/15).

**Distribution 0.** `openartifact/events.py` re-exports the bus, `openartifact/event_catalogue.py` keeps its import path (`EVENTS`, `contribute_event`,
`catalogue_of` with the host preset) and declares its 41 types into `events.types` in today's order (100, 200, ...). The service `event_bus` keeps its name and place on
`app.state`; it is built by `build_event_bus`. Unchanged and pinned: the catalogue (names, order, flags, sentences, `tests/test_event_bus_golden.py`, written before the move), the
SSE stream, `tests/test_event_contract.py`. Changed tests, with evidence: the slot is named `events.types` and the logger and warning name the core module
(`test_event_catalogue_slot`), the services golden shows the class as `openartifact_core.events.EventBus`, `test_core_registry` lists the new core slot.

Tests: `tests/test_core_events.py` (the core alone: zero types; a distribution with `needs=()` declares, publishes, another one reacts; wrong prefix and browser claim refused;
the host is exempt; debug warning once), `tests/test_event_bus_golden.py`.

## Addendum 31: the buttons of `.card-actions` join the card's icon row (card #575, 2026-12-12)

The buttons that foreign parts of `openartifact.board.card-actions` give a card were a row of their own in the card's corner, placed at a fixed distance left
of the pin. They are now ONE entry of the card's icon row ([ADR-149 addendum 1](149-watching-a-card-keeps-what-was-missed-on-it.md)): the left-most, before the
watch icon, the pin and the bin, so the row closes up when the card has no watch icon or pin. The contract is unchanged: a part's function is called each
time a card is drawn and returns `{icon, label, run(task)}` or null, a click on its button is not a click on the card, the button stands before the card's own
bin (the element is still `.task-card__actions`), and the built-in part `delete` (the bin) stays hidable. The buttons have the size of the row
(`icon-button--sm`, before `--xs`), so every icon of the row stands on one line.
