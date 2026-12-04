# Example distribution: notes

A small distribution for OpenArtifact that shows how a separately installed package adds to the application
([ADR-131](../../docs/architecture/adr/131-core-distributions-slots-and-discovery.md), guide [extending](../../docs/guides/extending.md)).
It is **not** part of the OpenArtifact wheel, the Docker image or the default install.

## What it shows

- an entry point in the group `openartifact.distributions` (`notes = openartifact_notes_example:distribution`), see `pyproject.toml`;
- a `Distribution("notes", "0.1.0", register, needs=("openartifact",))` whose hook fills five slots:
  - a navigation entry `notes` in `openartifact.nav` with order 250, so it sits between Pipeline (200) and Executions (300);
  - a router with `GET /notes` in the core slot `http.routers`;
  - a tab "Notes" with its panel in the page region `openartifact.settings.tabs` (order 250: between Storage and Execution of Settings > Personal), two templates through `contribute_assets`, and a client module (`static/notes/settings-tab.js`) the page runs when it loads and that fills one line of the panel (see [Extend a page](../../docs/guides/extending.md));
  - a block in the Assistant tab (`openartifact.settings.sections`), one on the providers page and one on the credentials page, a button in the row of every provider (`openartifact.providers.row-actions`, a module only) and a page of the handbook (`openartifact.handbook.documents`, `handbook/notes-overview.md`; see [Extend a page](../../docs/guides/extending.md));
  - a button in the toolbar of the graph editor (`openartifact.editor.toolbar`) and a block in the settings window of a node (`openartifact.editor.inspector-panels`, a module only);
  - a column on the list of agents (`openartifact.lists.columns`, a module only, for the lists named in its `config["lists"]`) and a check that makes a startup finding (`openartifact.system.findings`, a function; its findings carry the name of the distribution);
  - a read tool `list_notes` in the slot `openartifact.agent-tools` of distribution 0: a `ToolSpec` whose function has typed arguments (the input
    schema), offered to the assistant, to the agents of a run and to the MCP server (`/mcp`, `tools/list`);
  - translations (`nav.notes.label`, `nav.notes.tooltip`, `notes.settings.*`, English and German) through `contribute_assets`.

## Install

Into the environment the application runs in, then restart it:

```bash
pip install ./examples/notes-distribution
openartifact registry        # the tree shows the entries "from notes"
```

The sidebar then reads Board, Pipeline, Notes, Executions, Settings (German: "Notizen"), `/notes` answers and Settings > Personal has a Notes tab.
Remove it with `pip uninstall openartifact-notes-example`.

## The layout file

`layout.yaml` is a layout of the installation: per slot id, the keys that come first, in that order. Point the setting at it:

```bash
OPENARTIFACT_LAYOUT=examples/notes-distribution/layout.yaml
```

`openartifact.nav: [notes, board]` moves Notes to the first place, then Board; everything else keeps its order.

## Rules the name follows

A distribution is called `[a-z][a-z0-9-]{0,31}` and not like a key group of distribution 0 (`personal`, `run`, ...). Keys it stores in
`app_settings` start with `notes.`; tables of a migration chain it brings would start with `notes_`.

The test `tests/test_example_distribution.py` loads this package from its source path, without installing it.
