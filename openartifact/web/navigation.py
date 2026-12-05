"""The navigation of the web interface (ADR-066, ADR-131).

The model (entries, registry, order, active entry) is this distribution's, in ``openartifact.navmodel`` (the core holds no navigation)
and is re-exported here, so that callers keep their import. Here are also the three groups of the rail of the artifact dialog (:data:`RAIL_GROUPS`, lists ``rail:<group>``),
:class:`NavigationRegistry` that builds the rail, and :func:`build_registry`, the navigation of a core registry. The entries
themselves are registered by ``openartifact/distribution.py``.
"""

from __future__ import annotations

from typing import Any

from openartifact import navmodel
from openartifact.distribution import NAV_SLOT, RAIL_GROUPS, build_core, rail_slot
from openartifact.navmodel import (
    ROOT,
    NavAction,
    NavActionEntry,
    NavDivider,
    NavDividerEntry,
    NavEntry,
    NavField,
    NavFieldEntry,
    NavGroup,
    NavGroupEntry,
    NavItem,
    NavLink,
    NavLinkEntry,
    NavPanel,
    NavPanelEntry,
    Visible,
)
from openartifact_core import Registry

#: The root of the sidebar: the core's root of a navigation tree.
SIDEBAR = ROOT

__all__ = [
    "RAIL_GROUPS",
    "SIDEBAR",
    "NavAction",
    "NavActionEntry",
    "NavDivider",
    "NavDividerEntry",
    "NavEntry",
    "NavField",
    "NavFieldEntry",
    "NavGroup",
    "NavGroupEntry",
    "NavItem",
    "NavLink",
    "NavLinkEntry",
    "NavPanel",
    "NavPanelEntry",
    "NavigationRegistry",
    "Visible",
    "build_registry",
]


class NavigationRegistry(navmodel.NavigationRegistry):
    """The core's registry plus the rail of the artifact dialog: three lists ``rail:<group>`` of :data:`RAIL_GROUPS`."""

    def register(self, entry: NavEntry, *, parent: str = ROOT, order: int | None = None) -> None:
        """As the core's; a ``rail:`` parent has to name a group of :data:`RAIL_GROUPS`."""
        if parent.startswith("rail:") and parent.removeprefix("rail:") not in RAIL_GROUPS:
            raise ValueError(f"unknown rail group {parent!r}: use rail:<{'|'.join(RAIL_GROUPS)}>")
        super().register(entry, parent=parent, order=order)

    def build_sidebar(self, context: dict[str, Any] | None = None) -> list[NavItem | NavDivider]:
        """The sidebar for a page."""
        return self.build(SIDEBAR, context)

    def build_rail(
        self, context: dict[str, Any] | None = None
    ) -> dict[str, list[NavItem | NavDivider]]:
        """The rail of the artifact dialog: the groups that have something to draw, with their entries."""
        groups = {name: self.build(f"rail:{name}", context) for name in RAIL_GROUPS}
        return {name: items for name, items in groups.items() if items}


def build_registry(core: Registry | None = None) -> NavigationRegistry:
    """The navigation of a core registry: its sidebar slot and the rail slots. Without one, the registry of this distribution
    alone (what the application ships); an application passes its own, with every distribution it loaded."""
    registry = core if core is not None else build_core()
    navigation = NavigationRegistry()
    navigation.fill(registry, NAV_SLOT)
    for group in RAIL_GROUPS:
        navigation.fill(registry, rail_slot(group), root=f"rail:{group}")
    return navigation
