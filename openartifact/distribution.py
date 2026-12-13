"""The OpenArtifact distribution: today's application, registered into the core (ADR-131).

It is announced in the entry-point group :data:`ENTRY_POINT_GROUP` (``pyproject.toml``) and also passed by the application
itself, so it is there even when the installed metadata is older than the code. Its ``register`` hook fills the slots of the
core with the entries of the sidebar and the panel of the shell, and declares and fills the slots of the artifact dialog's
rail, which belong to this distribution and not to the core.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from pathlib import Path

from openartifact.agent_tools import contribute_agent_tools
from openartifact.app_services import contribute_services
from openartifact.background import contribute_background
from openartifact.cli_commands import contribute_commands
from openartifact.config import Settings
from openartifact.event_catalogue import contribute_events
from openartifact.graph import kind_slots
from openartifact.handbook import documents as handbook_documents
from openartifact.http_routes import contribute_routers
from openartifact.http_stack import contribute_http_stack
from openartifact.lifecycle import contribute_lifecycle
from openartifact.mcp_slots import contribute_mcp
from openartifact.migrations import contribute_migrations
from openartifact.navmodel import (
    NAV_SLOT as NAV_SLOT,  # re-exported: defined next to the navigation model
)
from openartifact.navmodel import (
    NavActionEntry,
    NavDividerEntry,
    NavEntry,
    NavFieldEntry,
    NavGroupEntry,
    NavLinkEntry,
    NavPanelEntry,
)
from openartifact.ui import forms as form_manifests
from openartifact.ui.regions import agent_editor as agent_editor_regions
from openartifact.ui.regions import artifact_dialog as artifact_dialog_regions
from openartifact.ui.regions import board as board_regions
from openartifact.ui.regions import credentials as credentials_regions
from openartifact.ui.regions import editor as editor_regions
from openartifact.ui.regions import executions as executions_regions
from openartifact.ui.regions import lists as lists_regions
from openartifact.ui.regions import providers as providers_regions
from openartifact.ui.regions import settings as settings_regions
from openartifact.ui.regions import shell as shell_regions
from openartifact.ui.regions import system as system_regions
from openartifact.version import __version__
from openartifact_core import (
    CORE_API_VERSION,
    SETTINGS_SLOT,
    Distribution,
    DistributionContext,
    EnvSettings,
    FailClosedError,
    LayoutFile,
    Refusal,
    Registry,
    contribute_assets,
    discover,
    load,
    new_registry,
    read_layout_file,
)
from openartifact_core.loader import Discovered
from openartifact_core.shell import (
    SCRIPTS_SLOT,
    STYLES_SLOT,
    ShellAsset,
    ShellComponent,
    region_slot,
)

logger = logging.getLogger(__name__)

NAME = "openartifact"
#: The entry-point group distributions are announced in (the core takes the name of the group as an argument).
ENTRY_POINT_GROUP = "openartifact.distributions"
#: The three groups of the rail of the artifact dialog; each is a slot of this distribution (``artifact-dialog.rail.<group>``).
RAIL_GROUPS = ("fields", "custom", "actions")
RAIL_SLOT = f"{NAME}.artifact-dialog.rail."
#: The slot of the main navigation (``NAV_SLOT``) is defined next to the navigation model and imported above.
#: The first segments of the keys this distribution keeps in ``app_settings`` (``personal.theme``, ``board.sort``, ``run.max_steps``,
#: ...). A distribution is not allowed to be called like one: its own keys start with ``<name>.`` and must never meet these.
RESERVED_KEY_SPACES = (
    "assistant",
    "board",
    "cards",
    "execution",
    "handbook",
    "history",
    "personal",
    "run",
    "storage",
    "ui",
)


#: The navigation entries that are ``locked`` (``(parent, key)``): without them nobody reaches the settings or the credentials.
LOCKED_NAV = (("", "settings"), ("settings", "credentials"))


def rail_slot(group: str) -> str:
    return f"{RAIL_SLOT}{group}"


def _sidebar(ctx: DistributionContext) -> None:
    ctx.declare_additive(
        NAV_SLOT,
        description="the entries of the main navigation; below each, a slot for its sub-entries",
        arrangeable=True,  # the layout file may order and hide the entries; the slots below them inherit it
    )
    pages: list[tuple[str, NavEntry, int]] = [
        ("", NavLinkEntry("board", "board", "/"), 100),
        ("", NavLinkEntry("pipeline", "pipeline", "/pipelines"), 200),
        ("", NavLinkEntry("executions", "list", "/executions", paths=("/artifacts",)), 300),
        ("", NavLinkEntry("settings", "settings", "/settings/providers"), 400),
        # the one entry of the assistant (card #273, ADR-125): after a divider, no page of its own; it toggles the panel of the shell
        ("", NavDividerEntry("div-assistant"), 900),
        ("", NavPanelEntry("assistant", "message", "assistant-panel"), 1000),
        ("pipeline", NavLinkEntry("actions", "action", "/actions"), 100),
        ("pipeline", NavLinkEntry("guards", "shield", "/guards"), 200),
        ("pipeline", NavLinkEntry("agents", "agent", "/agents"), 300),
        ("settings", NavLinkEntry("providers", "plug", "/settings/providers"), 100),
        ("settings", NavLinkEntry("credentials", "key", "/settings/credentials"), 200),
        ("settings", NavLinkEntry("personal", "user", "/settings/personal"), 400),
    ]
    for parent, entry, order in pages:
        slot = f"{NAV_SLOT}/{parent}" if parent else NAV_SLOT
        # the way to the settings and the credentials is never hidden; the other entries are a matter of the user interface only
        level = "locked" if (parent, entry.key) in LOCKED_NAV else "hidable"
        ctx.contribute(slot, entry.key, entry, order=order, adapt=level)
        if isinstance(
            entry, NavLinkEntry
        ):  # a page may have sub-entries, which anyone who needs this distribution can add
            ctx.declare_nested(slot, entry.key, description=f"the sub-entries of {entry.key}")


def _rail(ctx: DistributionContext) -> None:
    for group in RAIL_GROUPS:
        ctx.declare_additive(
            rail_slot(group),
            description=f"the entries of the rail of the artifact dialog: {group}",
            arrangeable=True,
        )
    rail: list[tuple[str, NavEntry, int]] = [
        ("fields", NavFieldEntry("lane", "columns"), 100),
        # the state of the card (ADR-097) sits after the lane; its label is the title the board gives the field, set by static/js/tasks/state-field.js
        ("fields", NavFieldEntry("state", "flag", dot=False), 150),
        # the labels of the card (ADR-098): any number of them, picked in a list that stays open (static/js/tasks/label-picker.js)
        ("fields", NavFieldEntry("labels", "tags", dot=False), 170),
        # the parent is always the last field of this group, above the divider; the entries from here on are offered while a card is created too (its values are
        # collected and go with the one create request, ADR-114); only Archive, Delete and Remove from archive need a saved artifact
        ("fields", NavFieldEntry("parent", "parent", dot=False), 200),
        ("fields", NavDividerEntry("div-fields"), 300),
        ("fields", NavFieldEntry("pipeline", "pipeline"), 400),
        # the card fields the selected pipeline needs (ADR-116, addendum 3): an entry with sub-entries like Fields, between Pipeline and Stage;
        # it is drawn only when the pipeline needs one (static/js/tasks/main.js, ``neededRail``)
        ("fields", NavGroupEntry("needed", "tag"), 450),
        ("fields", NavFieldEntry("stage", "layers"), 500),
        ("fields", NavFieldEntry("action", "action"), 600),
        ("custom", NavDividerEntry("div-custom"), 100),
        ("custom", NavGroupEntry("fields", "tag"), 200),
        # pin the card to the top of its lane (ADR-108); its words turn into "Unpin card" while it is pinned (static/js/tasks/artifact-dialog.js)
        ("actions", NavActionEntry("pin", "pin", toggle=True), 30),
        # the files its Workbench nodes kept with the card (ADR-123): a read-only explorer, also for an archived card; while a card is created it opens the
        # files that go with it (static/js/tasks/workbench-draft-view.js)
        ("actions", NavActionEntry("workbench", "folder"), 40),
        # watch the card (ADR-149): a small window of the kinds of change the person wants to be told about; its words turn into "Watching" while the
        # card is watched (static/js/tasks/card-watch.js)
        ("actions", NavActionEntry("watch", "bookmark", toggle=True, only="edit"), 35),
        ("actions", NavActionEntry("archive", "inbox", only="edit"), 50),
        ("actions", NavActionEntry("delete", "trash", danger=True, only="edit"), 100),
        # only drawn in the read-only window of an archived card, in the place of Delete (static/js/tasks/artifact-dialog.js)
        ("actions", NavActionEntry("unarchive", "inbox", only="edit"), 110),
    ]
    for group, entry, order in rail:
        ctx.contribute(rail_slot(group), entry.key, entry, order=order)


# ── assets (ADR-131, addendum 3): the directories of this distribution, merged by the core ─────────────────────────────────


def _assets(ctx: DistributionContext) -> None:
    """Translations, page templates and static files of this distribution; it comes first (order 100), so its files win."""
    package = Path(__file__).parent
    contribute_assets(
        ctx,
        locales=package / "i18n" / "locales",
        templates=package / "templates",
        static=package / "static",
        order=100,
    )


# ── end of assets ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────


# ── the forms slot (ADR-131, addendum 4) ───────────────────────────────────────────────────────────────────────────────
#: The slot of the form manifests, declared by this distribution: a contribution is a directory of ``<name>.yaml`` manifests, a
#: manifest object or an iterable of them. The shipped directory is this distribution's own contribution.
FORMS_SLOT = f"{NAME}.forms"


def _forms(ctx: DistributionContext) -> None:
    ctx.declare_additive(
        FORMS_SLOT,
        description="the form manifests of the configuration windows: a directory of manifests or manifest objects",
    )
    ctx.contribute(FORMS_SLOT, NAME, form_manifests.FORMS_DIR, order=100)


def _manifests_of(value: object) -> dict[str, form_manifests.FormManifest]:
    if isinstance(value, Path):
        return form_manifests.read_all(value)
    if isinstance(value, form_manifests.FormManifest):
        return {value.name: value}
    if isinstance(value, Iterable):
        found: dict[str, form_manifests.FormManifest] = {}
        for item in value:
            if not isinstance(item, form_manifests.FormManifest):
                raise form_manifests.FormError(f"{item!r} is no form manifest")
            found[item.name] = item
        return found
    raise form_manifests.FormError(f"{value!r} is neither a directory nor a form manifest")


class FormsError(FailClosedError):
    """A contribution to the forms slot that cannot be read or whose name is taken (fail closed, ADR-131 add. 15)."""


def forms_of(registry: Registry) -> dict[str, form_manifests.FormManifest]:
    """The forms of one application: the shipped ones (``FORMS``) and the contributions of the other distributions in the order
    of the slot. A name that is already taken (by a shipped form or an earlier contribution) and a contribution that cannot be read
    raise a :class:`FormsError` that names the distribution (fail closed: the host refuses it as a whole, or does not start), so the
    result is the same on every start. The result belongs to this registry alone: ``FORMS`` itself is never changed."""
    found = dict(form_manifests.FORMS)
    owner = dict.fromkeys(found, NAME)
    if not registry.has_slot(FORMS_SLOT):
        return found
    for contribution in registry.contributions(FORMS_SLOT):
        if contribution.value == form_manifests.FORMS_DIR:
            continue  # the shipped forms, already there
        who = contribution.distribution
        try:
            offered = _manifests_of(contribution.value)
        except (form_manifests.FormError, OSError) as error:
            raise FormsError(
                who,
                f"forms of {who} cannot be read ({type(error).__name__}: {error})",
                summary=f"its forms cannot be read ({type(error).__name__})",
            ) from error
        for name, manifest in offered.items():
            if name in found:
                raise FormsError(
                    who,
                    f"form {name!r} of {who} refused: the name is taken by {owner[name]}",
                    summary=f"its form {name!r} has a name that {owner[name]} has taken",
                )
            found[name] = manifest
            owner[name] = who
    return found


# ── end of the forms slot ──────────────────────────────────────────────────────────────────────────────────────────────


def _shell_assets(ctx: DistributionContext) -> None:
    """What every page loads (ADR-131, addendum 9): the global stylesheets and module script, and the windows every page carries."""
    for order, (name, stage) in enumerate(
        (
            ("tokens", "bare"),
            ("base", "bare"),
            ("components", "bare"),
            ("forms", "bare"),
            ("layout", "bare"),
            ("modal", "shell"),
            (
                "management",
                "late",
            ),  # the long rows of the overlay for endings by the system (ADR-106)
        ),
        start=1,
    ):
        ctx.contribute(
            STYLES_SLOT, name, ShellAsset(f"/static/css/{name}.css", stage), order=order * 100
        )
    ctx.contribute(SCRIPTS_SLOT, "main", ShellAsset("/static/js/main.js"), order=100)
    # the dialogs of every page: the reader (ADR-096), the help of a setting and the system's report (ADR-106)
    for order, name in ((100, "reader"), (200, "help"), (300, "system")):
        ctx.contribute(
            region_slot("windows"),
            name,
            ShellComponent(f"components/{name}_modal.html"),
            order=order,
            adapt="locked"
            if name == "system"
            else "ordered",  # the system's report and the start findings are always reachable
        )


def register(ctx: DistributionContext) -> None:
    """Fill the slots: the main navigation, the rail of the artifact dialog, the forms, the HTTP routers, the kinds of nodes, and the components of the shell's regions."""
    _sidebar(ctx)
    _rail(ctx)
    _assets(ctx)

    _forms(ctx)
    contribute_routers(ctx)
    contribute_http_stack(ctx)
    contribute_mcp(
        ctx
    )  # the tools, the instructions and the gate of the core's MCP server (ADR-131, add. 28)
    contribute_lifecycle(ctx)
    contribute_background(ctx)
    contribute_migrations(ctx)
    ctx.contribute(SETTINGS_SLOT, NAME, EnvSettings(Settings, host=True), order=100)
    contribute_services(ctx)
    contribute_agent_tools(ctx)
    contribute_commands(ctx)
    contribute_events(ctx)
    kind_slots.declare(ctx)
    # the main navigation lives in the region "navigation" of the shell; its entries are the slot NAV_SLOT
    ctx.contribute(
        region_slot("navigation"),
        "main-navigation",
        ShellComponent("components/sidebar.html"),
        order=10,
        adapt="locked",  # it holds the way to the settings
    )
    # the header of every page with the shell (title, language, theme, sign-out): a component of the region "header"
    ctx.contribute(
        region_slot("header"),
        "page-header",
        ShellComponent("components/header.html"),
        order=100,
        adapt="locked",  # it holds the sign-out
    )
    # the assistant panel (card #273, ADR-125): a component of the region "panels"; it is no part of the core
    ctx.contribute(
        region_slot("panels"),
        "assistant",
        ShellComponent("components/assistant_panel.html", "/static/css/assistant.css"),
        order=100,
        adapt="hidable",  # with the module "assistant" of openartifact.shell.modules and the navigation entry: its user interface only
    )
    _shell_assets(ctx)
    shell_regions.contribute(ctx)  # the tools of the header and the modules of every page
    settings_regions.contribute(
        ctx
    )  # the tabs and the blocks of the personal settings (page regions)
    handbook_documents.declare(ctx)  # the pages other distributions add to the handbook
    providers_regions.contribute(
        ctx
    )  # the blocks of the providers page and the actions of a provider's row
    credentials_regions.contribute(ctx)  # the blocks of the credentials page (additive only)
    executions_regions.contribute(
        ctx
    )  # the executions list and the flow of one execution (page regions)
    editor_regions.contribute(ctx)  # the toolbar and the windows of the graph editor (page regions)
    lists_regions.contribute(ctx)  # the tabs, columns and row buttons of the four list pages
    agent_editor_regions.contribute(ctx)  # the tabs and the side blocks of the agent editor
    board_regions.contribute(
        ctx
    )  # the toolbar, menu, card parts and actions, lane tools and windows of the board
    artifact_dialog_regions.contribute(
        ctx
    )  # the tabs, blocks and footer of the artifact dialog, the tabs of the card rules, the field types
    system_regions.contribute(ctx)  # the sections of the system's window (a region of every page)


DISTRIBUTION = Distribution(
    name=NAME,
    version=__version__,
    register=register,
    core=f">={CORE_API_VERSION},<2",
)


def build_core(
    extra: Iterable[Distribution] = (),
    *,
    discovery: bool = False,
    layout: Mapping[str, list[str]] | None = None,
    hide: Mapping[str, list[str]] | None = None,
    refuse: Mapping[str, str] | None = None,
) -> Registry:
    """A core registry with this distribution and ``extra`` ones loaded, and frozen. With ``discovery`` the distributions the
    installed packages announce are loaded too; one of the name already given is skipped (this distribution is always the one in
    the code). ``layout`` is the installation's list of keys per slot that come first, ``hide`` the keys it hides per slot (ADR-131, add. 19). ``refuse`` names distributions to leave out, each with the sentence
    that says why (the application's own build uses it, ADR-131 add. 10)."""
    given = [DISTRIBUTION, *extra]
    not_loaded: list[Refusal] = []
    if discovery:
        names = {d.name for d in given}
        found = discover(ENTRY_POINT_GROUP)
        given += [d for d in found if d.name not in names]
        # an entry point that did not load is a refusal like any other (ADR-131, add. 15); a stand-in for discover may return a list
        not_loaded = found.refused if isinstance(found, Discovered) else []
    registry = new_registry()
    registry.refused.extend(not_loaded)
    load(registry, given, layout=layout, hide=hide, reserved=RESERVED_KEY_SPACES, refuse=refuse)
    return registry


def read_layout_file_of(path: str) -> LayoutFile:
    """The layout file of the setting ``OPENARTIFACT_LAYOUT``: empty without one, and empty (with an error in the log) for a file
    that cannot be read, so a bad file never stops the start."""
    if not path:
        return LayoutFile({}, {})
    try:
        return read_layout_file(Path(path))
    except ValueError:
        logger.error("the layout %s is ignored", path, exc_info=True)
        return LayoutFile({}, {})


def read_layout_of(path: str) -> dict[str, list[str]]:
    """The order of the layout of the setting ``OPENARTIFACT_LAYOUT`` (see :func:`read_layout_file_of`)."""
    return read_layout_file_of(path).order
