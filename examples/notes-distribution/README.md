# Example distribution: notes

A small distribution for OpenArtifact that shows how a separately installed package adds to the application
([ADR-131](../../docs/architecture/adr/131-core-distributions-slots-and-discovery.md),
[ADR-135](../../docs/architecture/adr/135-the-public-surface-of-distribution-0-is-one-module.md), guide
[extending](../../docs/guides/extending.md), [slot reference](../../docs/reference/slots.md)).
It is **not** part of the OpenArtifact wheel, the Docker image or the default install.

## What it shows

- an entry point in the group `openartifact.distributions` (`notes = openartifact_notes_example:distribution`), see `pyproject.toml`;
- imports of distribution 0 only from its public module `openartifact.extension`, and of the core only its public names (`openartifact_core`);
- the versions it works with: `openartifact~=X.Y.Z` in `pyproject.toml` (one minor version of the application) and
  `core=">=1.1,<2"` in its `Distribution` (the range of the core's contract);
- a `Distribution("notes", "0.1.0", register, core=">=1.1,<2", needs=("openartifact",))` whose hook fills 27 slots:
  - slots of the core:
    - a router with `GET /notes` in `http.routers`;
    - a command `notes-count` in `cli.commands` (`openartifact notes-count` prints the number of notes);
    - its texts in English and German (keys `notes.*`, and `nav.notes.*` for its navigation entry), its templates and its static files
      under its own name (`templates/notes/`, `static/notes/`) in `assets.locales`, `assets.templates` and `assets.static`, through
      `contribute_assets`;
  - slots of distribution 0:
    - a navigation entry `notes` in `openartifact.nav` with order 250, so it sits between Pipeline (200) and Executions (300);
    - a tab "Notes" with its panel in `openartifact.settings.tabs` (order 250: between Storage and Execution of Settings > Personal) and a
      client module (`static/notes/settings-tab.js`) the page runs when it loads and that fills one line of the panel;
    - a block in the Assistant tab (`openartifact.settings.sections`), one on the providers page (`openartifact.providers.sections`), a
      button in the row of every provider (`openartifact.providers.row-actions`, a module only) and a block on the credentials page
      (`openartifact.credentials.sections`);
    - a page of the handbook (`openartifact.handbook.documents`, `handbook/notes-overview.md`);
    - a module that runs on every page with the shell (`openartifact.shell.modules`);
    - a tile, a filter, a column and a row action on the executions page (`openartifact.executions.summary`,
      `openartifact.executions.filters`, `openartifact.executions.columns`, `openartifact.executions.row-actions`) and a register in the
      flow of one execution (`openartifact.execution-flow.panels`);
    - a button in the toolbar of the graph editor (`openartifact.editor.toolbar`) and a block in the settings window of a node
      (`openartifact.editor.inspector-panels`, a module only);
    - a column on the list of agents (`openartifact.lists.columns`, a module only, for the lists named in its `config["lists"]`);
    - a chip on every card (`openartifact.board.card-parts`) and an item in the board's menu (`openartifact.board.menu`);
    - a tab in the artifact dialog (`openartifact.artifact-dialog.tabs`) and a field type of the fields editor
      (`openartifact.artifact-fields.field-types`);
    - a check that makes a startup finding (`openartifact.system.findings`, a function; its findings carry the name of the distribution);
    - a read tool `list_notes` in `openartifact.agent-tools`: a `ToolSpec` whose function has typed arguments (the input schema), offered to
      the assistant, to the agents of a run and to the MCP server (`/mcp`, `tools/list`).

`tests/test_example_distribution.py` compares the slots listed here with the ones the example registers.

## Install

Into the environment the application runs in, then restart it:

```bash
uv pip install ./examples/notes-distribution
openartifact registry        # the tree shows the entries "from notes"
```

The sidebar then reads Board, Pipeline, Notes, Executions, Settings (German: "Notizen"), `/notes` answers and Settings > Personal has a Notes tab.
Remove it with `uv pip uninstall openartifact-notes-example`.

The requirement `openartifact~=X.Y.Z` names one minor version of the application: `X.Y.Z` and the later patch versions of `X.Y`. The
number is in `pyproject.toml` only; the release of the application writes its version there, and `tests/test_extension_facade.py`
checks it.

## The layout file

`layout.yaml` is a layout of the installation: per arrangeable slot id, the keys that come first, in that order. Point the setting at it:

```bash
OPENARTIFACT_LAYOUT=examples/notes-distribution/layout.yaml
```

`openartifact.nav: [notes, board]` moves Notes to the first place, then Board; everything else keeps its order.

## Rules the name follows

A distribution is called `[a-z][a-z0-9-]{0,31}` and not like a key group of distribution 0 (`personal`, `run`, ...). Keys it stores in
`app_settings` start with `notes.`; tables of a migration chain it brings would start with `notes_`.

The tests load this package from its source path, without installing it.
