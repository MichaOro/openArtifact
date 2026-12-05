"""An example distribution that fills 27 slots: a navigation entry, a route, a command, a tool, parts of the settings, providers,
credentials, executions, graph editor, agents list, board and artifact dialog pages and a module on every page, a page of the handbook,
a check of the startup findings, and its texts, templates and static files in two languages (``README.md`` lists every slot).

It is not part of the OpenArtifact wheel or image. Install it into the environment the application runs in and restart the application::

    uv pip install ./examples/notes-distribution

Its requirement names one minor version of the application (``openartifact~=X.Y.Z`` in ``pyproject.toml``); the release of the
application writes its version there, which ``tests/test_extension_facade.py`` checks.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from openartifact.extension import (
    AGENT_TOOLS_SLOT,
    CREDENTIALS_SECTIONS_SLOT,
    HANDBOOK_SLOT,
    NAV_SLOT,
    PROVIDERS_ROW_ACTIONS_SLOT,
    PROVIDERS_SECTIONS_SLOT,
    SETTINGS_SECTIONS_SLOT,
    SETTINGS_TABS_SLOT,
    SHELL_MODULES_SLOT,
    NavLinkEntry,
    ToolEnv,
    ToolFunction,
    ToolSpec,
)
from openartifact_core import (
    ROUTERS_SLOT,
    Command,
    Distribution,
    DistributionContext,
    PageComponent,
    contribute_assets,
    contribute_command,
)
from openartifact_notes_example import board, dialog, editor, executions, lists, system

NAME = "notes"
VERSION = "0.1.0"
LOCALES = Path(__file__).parent / "locales"
TEMPLATES = Path(__file__).parent / "templates"
STATIC = Path(__file__).parent / "static"
HANDBOOK = Path(__file__).parent / "handbook"

router = APIRouter()


@router.get("/notes", tags=["notes"])
async def notes() -> dict[str, list[str]]:
    """The one page of the example: an empty list of notes."""
    return {"notes": []}


def _list_notes(env: ToolEnv) -> ToolFunction:
    """The function of the tool: ``env`` says who asks; the typed arguments are the input schema, on every surface."""

    async def list_notes(limit: int = 20) -> dict[str, Any]:
        """The notes (none yet)."""
        return {"notes": [][:limit]}

    return list_notes


#: A read tool for the assistant, the agents of a run and the MCP server (slot of distribution 0: ``openartifact.agent-tools``).
LIST_NOTES = ToolSpec(
    "list_notes",
    "read",
    description="List the notes. The example has none yet.",
    factory=_list_notes,
)


def _notes_count(args: list[str]) -> int:
    """The command ``openartifact notes-count``: prints the number of notes (none yet) and exits with 0."""
    sys.stdout.write("0\n")
    return 0


def register(ctx: DistributionContext) -> None:
    # between Pipeline (200) and Executions (300)
    ctx.contribute(NAV_SLOT, "notes", NavLinkEntry("notes", "board", "/notes"), order=250)
    ctx.contribute(ROUTERS_SLOT, "notes", router, order=5000)
    # a tab with its panel after Storage (200) and before Execution (300) on Settings > Personal: a template for the tab, one for the panel
    ctx.contribute(
        SETTINGS_TABS_SLOT,
        "notes",
        PageComponent(
            "notes/settings_tab.html",
            module="/static/notes/settings-tab.js",  # run when the page loads (client slot, ADR-131 addendum 20)
            config={"panel": "notes/settings_panel.html", "count": 0},
        ),
        order=250,
    )
    # a command of the command line (slot ``cli.commands`` of the core, ADR-131 addendum 22): ``openartifact notes-count``
    contribute_command(
        ctx, Command("notes-count", "print the number of notes", _notes_count), order=1000
    )
    executions.contribute(
        ctx
    )  # a tile, a filter, a column, a row action and a flow register (ADR-131, addendum 21)
    editor.contribute(
        ctx
    )  # a button in the toolbar of the graph editor and a block in the settings window of a node (add. 26)
    lists.contribute(ctx)  # one column on the list of agents (ADR-131, addendum 25)
    board.contribute(
        ctx
    )  # one chip on every card and one item in the board's menu (ADR-131, addendum 27)
    dialog.contribute(ctx)  # one tab in the artifact dialog and one field type (add. 29)
    system.contribute(ctx)  # one check that makes a startup finding (ADR-131, addendum 25)
    # a block at the end of the Assistant tab, one below the providers and one below the credentials (the same partial)
    ctx.contribute(
        SETTINGS_SECTIONS_SLOT,
        "notes",
        PageComponent("notes/block.html", config={"tab": "assistant"}),
        order=300,
    )
    ctx.contribute(PROVIDERS_SECTIONS_SLOT, "notes", PageComponent("notes/block.html"), order=300)
    # a button in the row of every provider: a part that is only a module (the server draws nothing: the template is the empty one)
    ctx.contribute(
        PROVIDERS_ROW_ACTIONS_SLOT,
        "notes",
        PageComponent("", module="/static/notes/provider-action.js"),
        order=500,
    )
    ctx.contribute(CREDENTIALS_SECTIONS_SLOT, "notes", PageComponent("notes/block.html"), order=300)
    # a module that runs on every page with the shell (a part that is only a module again: no template)
    ctx.contribute(
        SHELL_MODULES_SLOT,
        "notes",
        PageComponent("", module="/static/notes/everywhere.js"),
        order=400,
    )
    ctx.contribute(
        HANDBOOK_SLOT, "notes", HANDBOOK
    )  # notes-overview.md: its id starts with the name of the distribution
    ctx.contribute(AGENT_TOOLS_SLOT, "list_notes", LIST_NOTES, order=10_000)
    contribute_assets(
        ctx, locales=LOCALES, templates=TEMPLATES, static=STATIC
    )  # the texts, in en and de, the two partials and the module of the tab


# The slots of distribution 0 (navigation, page regions, tools, handbook, checks) come from ``openartifact.extension``; whoever fills them
# has to need that distribution. ``core`` is the range of the core's contract (``openartifact_core.CORE_API_VERSION``) it is written for.
distribution = Distribution(NAME, VERSION, register, core=">=1.1,<2", needs=("openartifact",))
