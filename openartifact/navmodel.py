"""The model of the navigation of OpenArtifact (distribution 0): entries as objects in ONE registry, drawn by a template building block
(ADR-066, ADR-131 addendum 2). The core holds none of it: it knows slots and contributions, not navigation.

An entry is an object of a class that inherits :class:`NavEntry`; it is registered once with its parent and its order::

    registry.register(NavLinkEntry("reports", "report", "/reports"), parent=ROOT, order=50)

The text of an entry is the i18n key ``nav.<key>.label`` (and ``.tooltip``): the registry holds no texts. ``visible_when`` is a
plain function of the page's context (a dict with the request path); there is no expression language, and the context carries
neither a user nor rights. The page that is *active* is derived from the registry too: the entry whose ``href`` or ``paths``
is the longest prefix of the request path.

Parents: :data:`ROOT`, the key of a link (its sub-entries), or a name with a colon (``group:name``), which is a list of its
own whose keys are unique only in it. The entries come from the slots of a core registry (:meth:`NavigationRegistry.fill`):
the entries of a slot, and below each entry the slot ``<slot>/<key>`` when one was declared; a core without a distribution has
an empty navigation.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from openartifact_core.registry import Contribution, Registry

logger = logging.getLogger(__name__)

#: The root of a navigation tree. The core owns no navigation: this distribution declares the slots that feed it.
ROOT = "root"
#: The slot of the main navigation, declared by this distribution; below each entry is the slot of its sub-entries,
#: ``openartifact.nav/<key>`` (registration in registration).
NAV_SLOT = "openartifact.nav"
Visible = Callable[[dict[str, Any]], bool]


# ── What the template draws ──────────────────────────────────────────────


@dataclass(frozen=True)
class NavItem:
    """What every drawn entry has; ``kind`` tells the template which markup to use, ``key`` names its texts."""

    key: str
    icon: str
    #: The context a window of the page exists in: ``"edit"`` (a saved artifact only), ``"create"``, or ``""`` for both (ADR-114).
    only: str = ""

    kind = "item"


@dataclass(frozen=True)
class NavLink(NavItem):
    """A page. With ``children`` it is a section whose children show while the user is inside it."""

    href: str = "/"
    children: tuple[NavLink, ...] = ()

    kind = "link"

    def contains(self, active: str) -> bool:
        return active == self.key or any(child.key == active for child in self.children)


@dataclass(frozen=True)
class NavGroup(NavItem):
    """A section whose sub-entries the page fills in at run time."""

    kind = "group"


@dataclass(frozen=True)
class NavField(NavItem):
    """A value of the open artifact that is changed through a list (``data-card-field``)."""

    value: str = ""
    dot: bool = True  # the coloured dot before the value

    kind = "field"


@dataclass(frozen=True)
class NavAction(NavItem):
    """A command on the open artifact (``data-card-action``)."""

    danger: bool = False
    #: An on/off command: drawn with ``aria-pressed``, which the page sets and the shared nav style shows (ADR-114).
    toggle: bool = False

    kind = "action"


@dataclass(frozen=True)
class NavPanel(NavItem):
    """An entry that is no page: a button that opens and closes a panel over the content.

    ``panel`` is the id of the panel it controls (``aria-controls``)."""

    panel: str = ""

    kind = "panel"


@dataclass(frozen=True)
class NavDivider:
    """A line between groups of entries."""

    key: str = ""
    only: str = ""

    kind = "divider"


# ── What is registered ───────────────────────────────────────────────────


class NavEntry(ABC):
    """Abstract base of everything that can be registered. A new kind of entry subclasses it and says how it is drawn."""

    def __init__(
        self,
        key: str,
        icon: str,
        *,
        order: int = 0,
        visible_when: Visible | None = None,
        only: str = "",
    ) -> None:
        if only not in ("", "edit", "create"):
            raise ValueError(f"the navigation entry {key!r}: only= is 'edit', 'create' or empty")
        self.key = key
        self.icon = icon
        self.order = order
        self._visible_when = visible_when
        self.only = only

    def is_visible(self, context: dict[str, Any]) -> bool:
        """Whether the entry is drawn for this page. A predicate that fails hides the entry and says so in the log."""
        if self._visible_when is None:
            return True
        try:
            return bool(self._visible_when(context))
        except Exception:
            logger.warning(
                "visible_when of the navigation entry %r failed: it is hidden",
                self.key,
                exc_info=True,
            )
            return False

    @abstractmethod
    def to_item(self, children: tuple[NavItem, ...] = ()) -> NavItem | NavDivider:
        """The entry as the template draws it (``children``: its visible sub-entries)."""


class NavLinkEntry(NavEntry):
    """A page. ``paths`` are further path prefixes that belong to it (the pages of one execution belong to Executions)."""

    def __init__(
        self,
        key: str,
        icon: str,
        href: str,
        *,
        paths: tuple[str, ...] = (),
        order: int = 0,
        visible_when: Visible | None = None,
    ) -> None:
        super().__init__(key, icon, order=order, visible_when=visible_when)
        self.href = href
        self.paths = paths

    @property
    def prefixes(self) -> tuple[str, ...]:
        return (self.href, *self.paths)

    def to_item(self, children: tuple[NavItem, ...] = ()) -> NavLink:
        return NavLink(
            self.key,
            self.icon,
            href=self.href,
            children=tuple(c for c in children if isinstance(c, NavLink)),
        )


class NavGroupEntry(NavEntry):
    """A group whose sub-entries the page fills in."""

    def to_item(self, children: tuple[NavItem, ...] = ()) -> NavGroup:
        return NavGroup(self.key, self.icon, self.only)


class NavFieldEntry(NavEntry):
    """A value of the open artifact, changed through a list."""

    def __init__(
        self,
        key: str,
        icon: str,
        *,
        dot: bool = True,
        order: int = 0,
        visible_when: Visible | None = None,
        only: str = "",
    ) -> None:
        super().__init__(key, icon, order=order, visible_when=visible_when, only=only)
        self.dot = dot

    def to_item(self, children: tuple[NavItem, ...] = ()) -> NavField:
        return NavField(self.key, self.icon, self.only, dot=self.dot)


class NavActionEntry(NavEntry):
    """A command on the open artifact."""

    def __init__(
        self,
        key: str,
        icon: str,
        *,
        danger: bool = False,
        toggle: bool = False,
        order: int = 0,
        visible_when: Visible | None = None,
        only: str = "",
    ) -> None:
        super().__init__(key, icon, order=order, visible_when=visible_when, only=only)
        self.danger = danger
        self.toggle = toggle

    def to_item(self, children: tuple[NavItem, ...] = ()) -> NavAction:
        return NavAction(self.key, self.icon, self.only, danger=self.danger, toggle=self.toggle)


class NavPanelEntry(NavEntry):
    """A button of the navigation that toggles a panel; it has no page, so it never is the active entry."""

    def __init__(self, key: str, icon: str, panel: str, *, order: int = 0) -> None:
        super().__init__(key, icon, order=order)
        self.panel = panel

    def to_item(self, children: tuple[NavItem, ...] = ()) -> NavPanel:
        return NavPanel(self.key, self.icon, panel=self.panel)


class NavDividerEntry(NavEntry):
    """A line between entries."""

    def __init__(self, key: str, *, order: int = 0, only: str = "") -> None:
        super().__init__(key, "", order=order, only=only)

    def to_item(self, children: tuple[NavItem, ...] = ()) -> NavDivider:
        return NavDivider(self.key, self.only)


def is_list(parent: str) -> bool:
    """Whether ``parent`` is a list of its own (``group:name``), not a place in the navigation tree."""
    return ":" in parent


class NavigationError(FailClosedError):
    """A contribution to a navigation slot that is no entry or whose key is taken (fail closed, ADR-131 add. 15)."""


class NavigationRegistry:
    """The one place where navigation entries are registered and where the navigation of a page is built from."""

    def __init__(self) -> None:
        #: parent -> its entries by key. Parents are ROOT, the key of a link (its sub-entries) or ``group:name``.
        self._parents: dict[str, dict[str, NavEntry]] = {}
        #: Every key of the navigation tree: a page is registered once there (a list of its own has keys of its own).
        self._sidebar_keys: set[str] = set()

    # ── registering ──────────────────────────────────────────────────

    def register(self, entry: NavEntry, *, parent: str = ROOT, order: int | None = None) -> None:
        """Register ``entry`` under ``parent`` (ROOT, the key of a link, or a list ``group:name``).

        ``order`` overrides the entry's own; the entries of a parent are drawn by order, then as they were registered.
        A key registered twice in the navigation, or twice in one list, is a mistake and refused."""
        own_list = is_list(parent)
        entries = self._parents.setdefault(parent, {})
        if entry.key in entries or (not own_list and entry.key in self._sidebar_keys):
            raise ValueError(f"the navigation entry {entry.key!r} is registered already")
        if order is not None:
            entry.order = order
        entries[entry.key] = entry
        if not own_list:
            self._sidebar_keys.add(entry.key)

    def fill(self, registry: Registry, slot: str, *, root: str = ROOT) -> None:
        """Register what the additive ``slot`` of the core registry holds, in its resolved order: each contribution is an
        entry under ``root``, and the slot ``<slot>/<key>`` below it, when it exists, holds its sub-entries. An empty or missing
        slot adds nothing. A contribution that is no entry, or whose key is taken, raises a :class:`NavigationError` that names its
        distribution (fail closed)."""
        if not registry.has_slot(slot):
            return
        placed = registry.contributions(slot)
        # The numbers stay the entries' own while the resolved order follows them (so entries added later by number land
        # where they always did); a layout that sets keys against their numbers makes the position the number.
        groups = registry.groups(slot)

        def number(c: Contribution) -> int:
            return groups[c.group].order if c.group in groups else c.order

        follows_numbers = all(number(a) <= number(b) for a, b in pairwise(placed))
        for position, contribution in enumerate(placed, start=1):
            entry = contribution.value
            who = contribution.distribution
            if not isinstance(entry, NavEntry):
                raise NavigationError(
                    who,
                    f"the contribution {contribution.key!r} of {who!r} to {slot!r} is no navigation entry",
                    summary=f"its contribution {contribution.key!r} to {slot!r} is no navigation entry",
                )
            try:
                self.register(
                    entry,
                    parent=root,
                    order=number(contribution) if follows_numbers else position * 100,
                )
            except ValueError as error:
                raise NavigationError(
                    who,
                    f"the navigation entry {contribution.key!r} of {who!r} is refused ({error})",
                    summary=f"its navigation entry {contribution.key!r} is refused",
                ) from error
            self.fill(registry, f"{slot}/{contribution.key}", root=entry.key)

    # ── building ─────────────────────────────────────────────────────

    def _children(self, parent: str, context: dict[str, Any]) -> list[NavItem | NavDivider]:
        """The visible entries of ``parent`` in order, each with its own visible sub-entries."""
        entries = sorted(self._parents.get(parent, {}).values(), key=lambda e: e.order)  # stable
        built: list[NavItem | NavDivider] = []
        for entry in entries:
            if not entry.is_visible(context):
                continue
            below = tuple(i for i in self._children(entry.key, context) if isinstance(i, NavItem))
            built.append(entry.to_item(below))
        return built

    def build(
        self, parent: str, context: dict[str, Any] | None = None
    ) -> list[NavItem | NavDivider]:
        """The visible entries of one parent (a list or the navigation) for a page."""
        return self._children(parent, context or {})

    # ── the page the user is on ──────────────────────────────────────

    def links(self) -> list[NavLinkEntry]:
        """Every page registered in the navigation (a test checks that every page of the application is among them)."""
        return [
            entry
            for parent, entries in self._parents.items()
            if not is_list(parent)
            for entry in entries.values()
            if isinstance(entry, NavLinkEntry)
        ]

    def active_key(self, path: str) -> str:
        """The key of the navigation entry the path belongs to: the one with the longest matching prefix (a sub-entry wins over
        its section at the same length); ``""`` when none does, so a page that is in no navigation marks nothing."""
        best, best_rank = "", (-1, -1)
        for parent, entries in self._parents.items():
            if is_list(parent):
                continue
            depth = 0 if parent == ROOT else 1
            for entry in entries.values():
                if not isinstance(entry, NavLinkEntry):
                    continue
                for prefix in entry.prefixes:
                    base = prefix.rstrip("/")
                    matches = path == prefix or (base and path.startswith(base + "/"))
                    if matches and (len(base), depth) > best_rank:
                        best, best_rank = entry.key, (len(base), depth)
        return best
