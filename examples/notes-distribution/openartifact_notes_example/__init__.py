"""An example distribution: one entry in the navigation, one route, one tab on a page, one tool, one command and its texts in two languages.

It is not part of the OpenArtifact wheel or image. Install it next to the application to see how a distribution is added
(see ``README.md``)::

    pip install ./examples/notes-distribution
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from openartifact.agents.tool_slot import SLOT as AGENT_TOOLS_SLOT
from openartifact.agents.tool_slot import ToolEnv, ToolFunction, ToolSpec
from openartifact.navmodel import NavLinkEntry
from openartifact_core import (
    Command,
    Distribution,
    DistributionContext,
    PageComponent,
    contribute_assets,
    contribute_command,
)
from openartifact_core.routers import ROUTERS_SLOT
from openartifact_notes_example import board, dialog, editor, executions, lists, system

NAME = "notes"
VERSION = "0.1.0"
#: Distribution 0 declares the slot of the navigation; whoever fills it has to need that distribution.
NAV_SLOT = "openartifact.nav"
#: ... and the region of the tabs of the personal settings (a page region, ADR-131 addendum 18).
SETTINGS_TABS_SLOT = "openartifact.settings.tabs"
#: ... the blocks inside a tab of it, the blocks of the providers and credentials pages and the pages of the handbook (add. 23).
SETTINGS_SECTIONS_SLOT = "openartifact.settings.sections"
PROVIDERS_SECTIONS_SLOT = "openartifact.providers.sections"
PROVIDERS_ROW_ACTIONS_SLOT = "openartifact.providers.row-actions"
CREDENTIALS_SECTIONS_SLOT = "openartifact.credentials.sections"
#: ... and the modules that run on every page (add. 24).
SHELL_MODULES_SLOT = "openartifact.shell.modules"
HANDBOOK_SLOT = "openartifact.handbook.documents"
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


distribution = Distribution(NAME, VERSION, register, needs=("openartifact",))
