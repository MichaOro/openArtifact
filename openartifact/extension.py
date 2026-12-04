"""The public surface of distribution 0 for other distributions: the ids of its slots and the types of the values they take.

A name of ``openartifact`` is public only if it is listed in ``__all__`` here (the core's public names are those of
``openartifact_core.__all__``). Everything else under ``openartifact.*`` is internal and may change. The surface follows the version of
the application; a distribution that uses it pins a range of that version.

This module only re-exports names of distribution 0; it holds nothing of its own. What a slot takes: ``NAV_SLOT`` a
``NavLinkEntry``, ``AGENT_TOOLS_SLOT`` a ``ToolSpec``, ``FINDINGS_SLOT`` a check (``CheckContext`` -> ``Finding``s), ``HANDBOOK_SLOT``
a directory of pages, every other slot (a page region) an ``openartifact_core.PageComponent``.
"""

from __future__ import annotations

from openartifact.agents.tool_slot import SLOT as AGENT_TOOLS_SLOT
from openartifact.agents.tool_slot import ToolEnv, ToolFunction, ToolSpec
from openartifact.distribution import NAV_SLOT
from openartifact.handbook.documents import SLOT as HANDBOOK_SLOT
from openartifact.navmodel import NavLinkEntry
from openartifact.startup_findings import CheckContext, Finding
from openartifact.ui.regions.artifact_dialog import DIALOG_TABS_SLOT as ARTIFACT_DIALOG_TABS_SLOT
from openartifact.ui.regions.artifact_dialog import FIELD_TYPES_SLOT as ARTIFACT_FIELD_TYPES_SLOT
from openartifact.ui.regions.board import CARD_PARTS_SLOT as BOARD_CARD_PARTS_SLOT
from openartifact.ui.regions.board import MENU_SLOT as BOARD_MENU_SLOT
from openartifact.ui.regions.credentials import SECTIONS_SLOT as CREDENTIALS_SECTIONS_SLOT
from openartifact.ui.regions.editor import INSPECTOR_PANELS_SLOT as EDITOR_INSPECTOR_PANELS_SLOT
from openartifact.ui.regions.editor import TOOLBAR_SLOT as EDITOR_TOOLBAR_SLOT
from openartifact.ui.regions.executions import COLUMNS_SLOT as EXECUTIONS_COLUMNS_SLOT
from openartifact.ui.regions.executions import FILTERS_SLOT as EXECUTIONS_FILTERS_SLOT
from openartifact.ui.regions.executions import PANELS_SLOT as EXECUTION_FLOW_PANELS_SLOT
from openartifact.ui.regions.executions import ROW_ACTIONS_SLOT as EXECUTIONS_ROW_ACTIONS_SLOT
from openartifact.ui.regions.executions import SUMMARY_SLOT as EXECUTIONS_SUMMARY_SLOT
from openartifact.ui.regions.lists import COLUMNS_SLOT as LISTS_COLUMNS_SLOT
from openartifact.ui.regions.providers import ROW_ACTIONS_SLOT as PROVIDERS_ROW_ACTIONS_SLOT
from openartifact.ui.regions.providers import SECTIONS_SLOT as PROVIDERS_SECTIONS_SLOT
from openartifact.ui.regions.settings import SECTIONS_SLOT as SETTINGS_SECTIONS_SLOT
from openartifact.ui.regions.settings import TABS_SLOT as SETTINGS_TABS_SLOT
from openartifact.ui.regions.shell import MODULES_SLOT as SHELL_MODULES_SLOT
from openartifact.ui.regions.system import FINDINGS_SLOT

__all__ = [
    "AGENT_TOOLS_SLOT",
    "ARTIFACT_DIALOG_TABS_SLOT",
    "ARTIFACT_FIELD_TYPES_SLOT",
    "BOARD_CARD_PARTS_SLOT",
    "BOARD_MENU_SLOT",
    "CREDENTIALS_SECTIONS_SLOT",
    "EDITOR_INSPECTOR_PANELS_SLOT",
    "EDITOR_TOOLBAR_SLOT",
    "EXECUTIONS_COLUMNS_SLOT",
    "EXECUTIONS_FILTERS_SLOT",
    "EXECUTIONS_ROW_ACTIONS_SLOT",
    "EXECUTIONS_SUMMARY_SLOT",
    "EXECUTION_FLOW_PANELS_SLOT",
    "FINDINGS_SLOT",
    "HANDBOOK_SLOT",
    "LISTS_COLUMNS_SLOT",
    "NAV_SLOT",
    "PROVIDERS_ROW_ACTIONS_SLOT",
    "PROVIDERS_SECTIONS_SLOT",
    "SETTINGS_SECTIONS_SLOT",
    "SETTINGS_TABS_SLOT",
    "SHELL_MODULES_SLOT",
    "CheckContext",
    "Finding",
    "NavLinkEntry",
    "ToolEnv",
    "ToolFunction",
    "ToolSpec",
]
