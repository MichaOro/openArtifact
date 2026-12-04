"""The core: a registry of slots that distributions fill, and nothing that knows a distribution (ADR-131).

The core holds the contract (:mod:`.contract`), the slots and their contributions (:mod:`.registry`), the loading of
distributions in dependency order (:mod:`.loader`), the regions of the page shell (:mod:`.shell`) and the merging of the assets of
distributions (:mod:`.assets`), the HTTP routers they add (:mod:`.routers`) the steps of start and stop and the background tasks (:mod:`.lifecycle`), the middleware, error handlers and routes of the HTTP stack (:mod:`.http_stack`) and the migration chains of distributions with the runner that upgrades them (:mod:`.migrate`) and the environment settings of distributions (:mod:`.settings`) and the services of the application (:mod:`.services`) and the commands of the command line (:mod:`.cli`) and the MCP server host with its tools and gates (:mod:`.mcp`) and the in-process event bus with its catalogue (:mod:`.events`). It holds no navigation: the model of the navigation is distribution 0's.
It imports nothing of any distribution; a distribution imports the core. A test (``tests/test_core_independence.py``)
keeps it so.
"""

from __future__ import annotations

from openartifact_core.assets import (
    LOCALES_SLOT,
    STATIC_SLOT,
    TEMPLATES_SLOT,
    MergedLocales,
    contribute_assets,
    directories,
    file_conflicts,
    log_shadowed,
    merge_locales,
)
from openartifact_core.cli import (
    COMMANDS_SLOT,
    Command,
    commands_of,
    contribute_command,
    help_text,
)
from openartifact_core.contract import (
    ADAPT_LEVELS,
    CORE_API_VERSION,
    Distribution,
    DistributionContext,
    FailClosedError,
    Refusal,
    accepts_core,
)
from openartifact_core.events import (
    EVENTS_SLOT,
    Event,
    EventBus,
    EventCatalogueError,
    EventType,
    build_event_bus,
    event_stream,
    listen,
)
from openartifact_core.events import (
    catalogue_of as event_catalogue_of,
)
from openartifact_core.events import (
    contribute_event as contribute_event,
)
from openartifact_core.http_stack import (
    ERROR_HANDLERS_SLOT,
    MIDDLEWARE_SLOT,
    ROUTES_SLOT,
    ErrorHandler,
    Middleware,
    StackError,
    include_routes,
    install_error_handlers,
    install_middleware,
)
from openartifact_core.layout import LayoutFile, read_layout, read_layout_file
from openartifact_core.lifecycle import (
    BACKGROUND_STEP,
    LIFECYCLE_SLOT,
    TASKS_SLOT,
    BackgroundTask,
    Step,
)
from openartifact_core.loader import discover, load
from openartifact_core.mcp import (
    GATE_SLOT as MCP_GATE_SLOT,
)
from openartifact_core.mcp import (
    INSTRUCTIONS_SLOT as MCP_INSTRUCTIONS_SLOT,
)
from openartifact_core.mcp import (
    TOOLS_SLOT as MCP_TOOLS_SLOT,
)
from openartifact_core.mcp import (
    McpError,
    McpTool,
    McpToolSet,
    Tool,
    build_mcp_app,
    contribute_gate,
    contribute_tool,
    install_mcp,
)
from openartifact_core.migrate import (
    MIGRATIONS_SLOT,
    Chain,
    MigrationError,
    downgrade_all,
    downgrade_chain,
    upgrade_all,
)
from openartifact_core.regions import (
    PageComponent,
    RegionError,
    check_regions,
    declare_region,
    page_modules,
    region_styles,
    template_functions,
)
from openartifact_core.registry import (
    Contribution,
    Registry,
    RegistryError,
    Slot,
    format_tree,
    new_registry,
)
from openartifact_core.routers import ROUTERS_SLOT, RouterError, build_routers, include_routers
from openartifact_core.services import (
    SERVICES_SLOT,
    Service,
    ServiceError,
    build_services,
    services_of,
)
from openartifact_core.settings import (
    SETTINGS_SLOT,
    EnvSettings,
    SettingsError,
    claimed_names,
    prefix_for,
    read_env_settings,
)

__all__ = [
    "ADAPT_LEVELS",
    "BACKGROUND_STEP",
    "COMMANDS_SLOT",
    "CORE_API_VERSION",
    "ERROR_HANDLERS_SLOT",
    "EVENTS_SLOT",
    "LIFECYCLE_SLOT",
    "LOCALES_SLOT",
    "MCP_GATE_SLOT",
    "MCP_INSTRUCTIONS_SLOT",
    "MCP_TOOLS_SLOT",
    "MIDDLEWARE_SLOT",
    "MIGRATIONS_SLOT",
    "ROUTERS_SLOT",
    "ROUTES_SLOT",
    "SERVICES_SLOT",
    "SETTINGS_SLOT",
    "STATIC_SLOT",
    "TASKS_SLOT",
    "TEMPLATES_SLOT",
    "BackgroundTask",
    "Chain",
    "Command",
    "Contribution",
    "Distribution",
    "DistributionContext",
    "EnvSettings",
    "ErrorHandler",
    "Event",
    "EventBus",
    "EventCatalogueError",
    "EventType",
    "FailClosedError",
    "LayoutFile",
    "McpError",
    "McpTool",
    "McpToolSet",
    "MergedLocales",
    "Middleware",
    "MigrationError",
    "PageComponent",
    "Refusal",
    "RegionError",
    "Registry",
    "RegistryError",
    "RouterError",
    "Service",
    "ServiceError",
    "SettingsError",
    "Slot",
    "StackError",
    "Step",
    "Tool",
    "accepts_core",
    "build_event_bus",
    "build_mcp_app",
    "build_routers",
    "build_services",
    "check_regions",
    "claimed_names",
    "commands_of",
    "contribute_assets",
    "contribute_command",
    "contribute_event",
    "contribute_gate",
    "contribute_tool",
    "declare_region",
    "directories",
    "discover",
    "downgrade_all",
    "downgrade_chain",
    "event_catalogue_of",
    "event_stream",
    "file_conflicts",
    "format_tree",
    "help_text",
    "include_routers",
    "include_routes",
    "install_error_handlers",
    "install_mcp",
    "install_middleware",
    "listen",
    "load",
    "log_shadowed",
    "merge_locales",
    "new_registry",
    "page_modules",
    "prefix_for",
    "read_env_settings",
    "read_layout",
    "read_layout_file",
    "region_styles",
    "services_of",
    "template_functions",
    "upgrade_all",
]
