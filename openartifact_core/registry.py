"""Slots and their contributions.

A slot is a named hook-in point. An *additive* slot takes many contributions, each with a key (unique in the slot), a
number and the distribution that made it. A *replaceable* slot has exactly one provider: the declaring side may ship a
default, one distribution may replace it, a second replacement is refused.

Ids. A slot a distribution declares is ``<distribution>.<name>``; the core's own are ``shell.region.<name>``. The slot below
a contribution is ``<slot>/<key>`` (registration in registration: a main navigation declares a slot for its entries, an entry
a slot for its sub-entries). A slot does not know who fills it.

Ownership. Whoever contributes to a slot that another distribution declared has to need that distribution (directly or through
others); the slots of the core are free to all.

Order. Every contribution has a number (``order``, equal numbers are fine). The order of a slot is a total order that does not
depend on discovery or registration: ``(order, distribution name, key)``. A *layout* (a list of keys per slot id, supplied by
the composition, never by a distribution) puts the keys it lists first, in its order; keys it lists that do not exist are ignored
with an INFO log. The order is resolved once, by :meth:`Registry.freeze`, when every distribution is loaded; a frozen registry
takes no more contributions.

Arrangeable. The layout reaches only a slot its declaring side declared *arrangeable* (``arrangeable=True``; the default is not): the
slots of the user interface, whose order is presentational. A slot below a contribution is arrangeable when its parent is. An
entry of the layout (an order or a hide) for any other slot is not applied and recorded in :attr:`Registry.hide_refused` (a startup
finding); the number a distribution gives at ``contribute`` orders every slot.

Adaptation. A contribution carries an ``adapt`` level its maker sets (``locked``, ``ordered`` (default), ``hidable``,
``replaceable``). The layout may also *hide* keys (``hide: {slot: [keys]}``): a ``hidable`` or ``replaceable`` key is removed from the
ordered list :meth:`Registry.contributions` gives every reader; any other key, an unknown key or a slot that is not additive or not
arrangeable is not applied and recorded in :attr:`Registry.hide_refused` (the host shows it as a startup finding). Hiding is UI only: it is no security
control and changes no API, permission or data (ADR-131, addendum 19).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from openartifact_core.assets import SLOTS
from openartifact_core.cli import SLOTS as CLI_SLOTS
from openartifact_core.contract import (
    ADAPT_LEVELS,
    CORE_API_VERSION,
    CORE_OWNER,
    DEFAULT_ADAPT,
    HIDABLE_LEVELS,
    Refusal,
)
from openartifact_core.events import SLOTS as EVENT_SLOTS
from openartifact_core.http_stack import SLOTS as HTTP_STACK_SLOTS
from openartifact_core.lifecycle import SLOTS as LIFECYCLE_SLOTS
from openartifact_core.mcp import SLOTS as MCP_SLOTS
from openartifact_core.migrate import SLOTS as MIGRATION_SLOTS
from openartifact_core.routers import SLOTS as ROUTER_SLOTS
from openartifact_core.services import SLOTS as SERVICE_SLOTS
from openartifact_core.settings import SLOTS as SETTINGS_SLOTS
from openartifact_core.settings import SettingsError, describe_settings
from openartifact_core.shell import REGIONS, SCRIPTS_SLOT, STYLES_SLOT, region_slot

logger = logging.getLogger(__name__)


class RegistryError(Exception):
    """A call on the registry that is refused (an unknown slot, a duplicate key, a foreign slot, a second replacement)."""


@dataclass(frozen=True)
class Contribution:
    """One thing in a slot, with who put it there."""

    slot: str
    key: str
    value: Any
    distribution: str
    order: int = 0
    #: The key of the group in the slot this belongs to (``""``: a single entry); then ``order`` is the order inside the group.
    group: str = ""
    #: How far the installation may change it against its maker's will: one of :data:`ADAPT_LEVELS`.
    adapt: str = DEFAULT_ADAPT


#: The reason of a layout entry for a slot that is not arrangeable.
NOT_ARRANGEABLE = (
    "the slot is not arrangeable; the layout file arranges only the slots of the user interface"
)


@dataclass(frozen=True)
class HideRefused:
    """An entry of the layout that was not applied, and the sentence that says why: a key of the ``hide`` section (``section``
    ``"hide"``), or the order of a slot that is not arrangeable (``section`` ``"order"``, ``key`` empty)."""

    slot: str
    key: str
    reason: str
    section: Literal["hide", "order"] = "hide"


@dataclass(frozen=True)
class Group:
    """Several contributions of one distribution to one slot that sort as one item: the group has the number, the members
    their own order inside it. Other distributions' entries never come between the members."""

    slot: str
    key: str
    distribution: str
    order: int = 0


@dataclass
class Slot:
    name: str
    kind: Literal["additive", "replaceable"]
    owner: str
    description: str = ""
    contributions: dict[str, Contribution] = field(default_factory=dict)
    #: Set by :meth:`Registry.freeze`: the contributions in their final order, and what decided each one's place.
    groups: dict[str, Group] = field(default_factory=dict)
    resolved: list[Contribution] | None = None
    sources: dict[str, str] = field(default_factory=dict)
    #: Set by :meth:`Registry.freeze`: what the layout hides (not in ``resolved``).
    hidden: list[Contribution] = field(default_factory=list)
    #: What the declaring side knows about the slot besides its description (a region: its page and contract); not part of
    #: :meth:`Registry.describe`, which shows it inside the description.
    meta: dict[str, Any] = field(default_factory=dict)
    #: Whether the layout may order it and hide in it (a slot of the user interface); set at the declaration, off by default.
    arrangeable: bool = False


@dataclass(frozen=True)
class Loaded:
    name: str
    version: str
    needs: tuple[str, ...]


def arrange(
    contributions: list[Contribution],
    groups: Mapping[str, Group] | None = None,
    layout: list[str] | None = None,
) -> tuple[list[Contribution], dict[str, str]]:
    """The contributions in their final order, and for each key what decided its place.

    The items of the top level are the single entries and the groups. They go by ``layout`` first (a key of an entry or of a
    group, in the layout's order), the rest by ``(number, distribution, key)``. A group stays together, its members by
    ``(order, key)``. Sources: ``layout``, ``number`` (the number is its own), ``tie-break`` (another item has the same number:
    the distribution's name, then the key, decide), ``group`` (a member: the group decided)."""
    groups = groups or {}
    members: dict[str, list[Contribution]] = {}
    items: dict[str, tuple[int, str]] = {}  # key of an item -> (number, distribution)
    for c in contributions:
        if c.group and c.group in groups:
            members.setdefault(c.group, []).append(c)
        else:
            items[c.key] = (c.order, c.distribution)
    for key, group in groups.items():
        if key in members:
            items[key] = (group.order, group.distribution)
    first: list[str] = []
    for key in layout or []:
        if key in items and key not in first:
            first.append(key)
    rest = sorted((k for k in items if k not in first), key=lambda k: (items[k][0], items[k][1], k))
    counts: dict[int, int] = {}
    for number, _ in items.values():
        counts[number] = counts.get(number, 0) + 1
    sources = {key: "layout" for key in first}
    for key in rest:
        sources[key] = "tie-break" if counts[items[key][0]] > 1 else "number"
    by_key = {c.key: c for c in contributions}
    ordered: list[Contribution] = []
    for key in [*first, *rest]:
        if key in members:
            for c in sorted(members[key], key=lambda m: (m.order, m.key)):
                ordered.append(c)
                sources[c.key] = "group"
        else:
            ordered.append(by_key[key])
    return ordered, sources


class Registry:
    """The slots of one running core, the distributions loaded into it and the ones refused."""

    def __init__(self) -> None:
        self._slots: dict[str, Slot] = {}
        self.frozen = False
        #: distribution -> the names it may contribute to besides the core's: itself and what it needs (transitively)
        self._allowed: dict[str, set[str]] = {}
        self.loaded: list[Loaded] = []
        self.refused: list[Refusal] = []
        #: What the layout listed and the registry does not have: ``(slot id, key)``; ignored, said in the log.
        self.layout_ignored: list[tuple[str, str]] = []
        #: What the layout's ``hide`` section named and the registry did not hide (not hidable, unknown, a slot that is not
        #: arrangeable), and the orders of the layout for a slot that is not arrangeable: said in the log and as a finding.
        self.hide_refused: list[HideRefused] = []

    # ── declaring ────────────────────────────────────────────────────

    def _declare(self, slot: Slot, namespaced: bool) -> None:
        self._not_frozen()
        if namespaced and not slot.name.startswith(f"{slot.owner}."):
            raise RegistryError(
                f"the slot {slot.name!r} has to be named {slot.owner}.<name>: slot ids start with their owner"
            )
        if slot.name in self._slots:
            raise RegistryError(
                f"the slot {slot.name!r} is declared already (by {self._slots[slot.name].owner!r})"
            )
        self._slots[slot.name] = slot

    def declare_additive(
        self,
        name: str,
        *,
        owner: str,
        description: str = "",
        namespaced: bool = False,
        meta: Mapping[str, Any] | None = None,
        arrangeable: bool = False,
    ) -> None:
        """An additive slot; ``arrangeable`` lets the layout order it and hide in it (only for a slot of the user interface)."""
        self._declare(
            Slot(
                name, "additive", owner, description, meta=dict(meta or {}), arrangeable=arrangeable
            ),
            namespaced,
        )

    def declare_replaceable(
        self,
        name: str,
        *,
        owner: str,
        default: Any = None,
        description: str = "",
        namespaced: bool = False,
    ) -> None:
        slot = Slot(name, "replaceable", owner, description)
        self._declare(slot, namespaced)
        if default is not None:
            slot.contributions["default"] = Contribution(name, "default", default, owner)

    def declare_nested(self, slot: str, key: str, *, owner: str, description: str = "") -> None:
        """The slot ``<slot>/<key>`` below the contribution ``key`` of ``slot``, which ``owner`` must have made; it is arrangeable when
        ``slot`` is."""
        self._not_frozen()
        parent = self._slot(slot, "additive")
        made = parent.contributions.get(key)
        if made is None or made.distribution != owner:
            raise RegistryError(
                f"{owner!r} has no contribution {key!r} in the slot {slot!r} to declare a slot below"
            )
        self._declare(
            Slot(f"{slot}/{key}", "additive", owner, description, arrangeable=parent.arrangeable),
            namespaced=False,
        )

    def allow(self, distribution: str, names: set[str]) -> None:
        """The distributions whose slots ``distribution`` may fill: itself and what it needs (the loader sets it)."""
        self._allowed[distribution] = {distribution, *names}

    # ── filling ──────────────────────────────────────────────────────

    def _slot(self, name: str, kind: str) -> Slot:
        slot = self._slots.get(name)
        if slot is None:
            raise RegistryError(
                f"the slot {name!r} does not exist (a slot is there only once its distribution is loaded: name it in needs)"
            )
        if slot.kind != kind:
            raise RegistryError(f"the slot {name!r} is {slot.kind}, not {kind}")
        return slot

    def _may_fill(self, slot: Slot, distribution: str) -> None:
        if slot.owner in (CORE_OWNER, distribution):
            return
        if slot.owner not in self._allowed.get(distribution, set()):
            raise RegistryError(
                f"{distribution!r} fills the slot {slot.name!r} of {slot.owner!r} without needing {slot.owner!r}: "
                f"declare it in needs"
            )

    def declare_group(self, slot: str, key: str, *, distribution: str, order: int = 0) -> None:
        """A group of ``distribution`` in the additive ``slot``: its members sort as one item with the number ``order``."""
        self._not_frozen()
        target = self._slot(slot, "additive")
        self._may_fill(target, distribution)
        if key in target.contributions or key in target.groups:
            raise RegistryError(f"the key {key!r} is in the slot {slot!r} already")
        target.groups[key] = Group(slot, key, distribution, order)

    def contribute(
        self,
        slot: str,
        key: str,
        value: Any,
        *,
        distribution: str,
        order: int = 0,
        group: str = "",
        adapt: str = DEFAULT_ADAPT,
    ) -> None:
        self._not_frozen()
        if adapt not in ADAPT_LEVELS:
            raise RegistryError(
                f"the adapt level {adapt!r} of {key!r} in {slot!r} is none of {', '.join(ADAPT_LEVELS)}"
            )
        target = self._slot(slot, "additive")
        self._may_fill(target, distribution)
        if group:
            made = target.groups.get(group)
            if made is None or made.distribution != distribution:
                raise RegistryError(
                    f"{distribution!r} has no group {group!r} in the slot {slot!r}: declare it first (a group is its maker's)"
                )
        if key in target.groups:
            raise RegistryError(f"the key {key!r} is in the slot {slot!r} already (a group)")
        if key in target.contributions:
            first = target.contributions[key].distribution
            raise RegistryError(
                f"the key {key!r} is in the slot {slot!r} already (contributed by {first!r})"
            )
        target.contributions[key] = Contribution(
            slot, key, value, distribution, order, group, adapt
        )

    def _not_frozen(self) -> None:
        if self.frozen:
            raise RegistryError(
                "the registry is frozen: nothing can be declared or contributed any more"
            )

    def replace(self, slot: str, value: Any, *, distribution: str) -> None:
        self._not_frozen()
        target = self._slot(slot, "replaceable")
        self._may_fill(target, distribution)
        current = target.contributions.get("provider")
        if current is not None:
            raise RegistryError(
                f"the slot {slot!r} is replaced already by {current.distribution!r}; "
                f"{distribution!r} may not replace it too"
            )
        target.contributions["provider"] = Contribution(slot, "provider", value, distribution)

    # ── resolving the order, once ────────────────────────────────────

    def _hide(self, hide: Mapping[str, list[str]]) -> dict[str, set[str]]:
        """The keys to hide per slot; what cannot be hidden is recorded in :attr:`hide_refused` and logged."""
        wanted: dict[str, set[str]] = {}

        def refuse(slot: str, key: str, reason: str) -> None:
            self.hide_refused.append(HideRefused(slot, key, reason))
            logger.warning("the layout hides %r in %r: not applied, %s", key, slot, reason)

        for name, keys in hide.items():
            slot = self._slots.get(name)
            if slot is None:
                for key in keys:
                    refuse(name, key, "there is no such slot")
                continue
            for key in keys:
                made = slot.contributions.get(key)
                if slot.kind != "additive":
                    refuse(name, key, "the slot has one provider, and a provider is never hidden")
                elif not slot.arrangeable:
                    refuse(name, key, NOT_ARRANGEABLE)
                elif made is None:
                    refuse(name, key, "there is no such key in the slot")
                elif made.adapt not in HIDABLE_LEVELS:
                    refuse(
                        name,
                        key,
                        f"its maker marked it {made.adapt}, only hidable or replaceable ones are hidden",
                    )
                else:
                    wanted.setdefault(name, set()).add(key)
        return wanted

    def freeze(
        self,
        layout: Mapping[str, list[str]] | None = None,
        hide: Mapping[str, list[str]] | None = None,
    ) -> None:
        """Resolve the order of every additive slot, once, and refuse anything more. ``layout`` maps slot ids to the keys that
        come first; what it names that does not exist is ignored and logged at INFO, the order of a slot that is not arrangeable is
        not applied and recorded in :attr:`hide_refused`. ``hide`` maps slot ids to keys that are taken out of the list every reader
        gets, where the slot is arrangeable and their maker allows it (``hidable``, ``replaceable``); the rest is recorded in
        :attr:`hide_refused`."""
        layout = layout or {}
        hidden = self._hide(hide or {})
        for name, keys in layout.items():
            if name not in self._slots or self._slots[name].kind != "additive":
                self.layout_ignored.append((name, ""))
                logger.info("the layout names the slot %r, which does not exist: ignored", name)
            elif keys and not self._slots[name].arrangeable:
                self.hide_refused.append(HideRefused(name, "", NOT_ARRANGEABLE, "order"))
                logger.warning("the layout orders %r: not applied, %s", name, NOT_ARRANGEABLE)
        for slot in self._slots.values():
            if slot.kind != "additive":
                continue
            wanted = layout.get(slot.name, []) if slot.arrangeable else []
            for key in wanted:
                if key not in slot.contributions and key not in slot.groups:
                    self.layout_ignored.append((slot.name, key))
                    logger.info(
                        "the layout names %r in %r, which is not there: ignored", key, slot.name
                    )
            gone = hidden.get(slot.name, set())
            slot.hidden = [c for c in slot.contributions.values() if c.key in gone]
            slot.resolved, slot.sources = arrange(
                [c for c in slot.contributions.values() if c.key not in gone], slot.groups, wanted
            )
        self.frozen = True

    # ── reading ──────────────────────────────────────────────────────

    def has_slot(self, name: str) -> bool:
        return name in self._slots

    def slots(self) -> list[Slot]:
        return list(self._slots.values())

    def groups(self, slot: str) -> dict[str, Group]:
        """The groups of an additive slot by key."""
        return dict(self._slot(slot, "additive").groups)

    def contributions(self, slot: str) -> list[Contribution]:
        """The contributions of an additive slot in their final order, without the ones the layout hides: the one place every
        reader gets the list from."""
        target = self._slot(slot, "additive")
        if target.resolved is not None:
            return list(target.resolved)
        return arrange(list(target.contributions.values()))[
            0
        ]  # not frozen yet: the same rule, worked out now

    def hidden(self, slot: str) -> list[Contribution]:
        """The contributions of an additive slot the layout hides (they are not in :meth:`contributions`)."""
        return list(self._slot(slot, "additive").hidden)

    def meta(self, slot: str) -> dict[str, Any]:
        """The metadata the declaring side gave the slot (empty for most)."""
        return dict(self._slots[slot].meta) if slot in self._slots else {}

    def provider(self, slot: str) -> Contribution | None:
        """The provider of a replaceable slot: the replacement, else the default, else none."""
        target = self._slot(slot, "replaceable")
        return target.contributions.get("provider") or target.contributions.get("default")

    # ── a distribution that fails leaves nothing behind ──────────────

    def snapshot(self) -> dict[str, Slot]:
        return _copy_slots(self._slots)

    def restore(self, state: dict[str, Slot]) -> None:
        self._slots = _copy_slots(state)

    # ── what the owner reads ─────────────────────────────────────────

    def summary(self) -> str:
        """One line: the distributions loaded, the slots (the ones below a contribution counted, not listed), what was refused."""
        loaded = ", ".join(f"{d.name} {d.version}" for d in self.loaded) or "none"
        top = [s for s in self._slots.values() if "/" not in s.name]
        slots = ", ".join(f"{s.name}({len(s.contributions)})" for s in top) or "none"
        nested = len(self._slots) - len(top)
        line = f"core api {CORE_API_VERSION}; distributions: {loaded}; slots: {slots}"
        if nested:
            line += f" and {nested} below contributions"
        if self.refused:
            line += f"; refused: {', '.join(r.name for r in self.refused)}"
        if self.layout_ignored:
            line += f"; layout entries ignored: {len(self.layout_ignored)}"
        hidden = sum(len(s.hidden) for s in self._slots.values())
        if hidden:
            line += f"; hidden by the layout: {hidden}"
        hides = sum(1 for h in self.hide_refused if h.section == "hide")
        if hides:
            line += f"; layout hides not applied: {hides}"
        if len(self.hide_refused) > hides:
            line += f"; layout orders not applied: {len(self.hide_refused) - hides}"
        return line

    def describe(self, adaptation: bool = False) -> dict[str, Any]:
        """The whole registry as plain data: slots with their contributions (owner, number, resolved position and its source), the graph
        of distributions, the refusals. With ``adaptation`` it also says what the contributions allow (``adapt``, only when it is not the
        default), which slots the layout may arrange (``arrangeable``, only when they are) and what the layout hides or could not
        apply (``hidden``, ``hide_refused``): the text form of the registry reads it; the
        JSON of the command and ``GET /api/system/registry`` keep their schema without it (ADR-131, addendum 19)."""
        slots = []
        for slot in self._slots.values():
            if slot.kind == "additive":
                items = self.contributions(slot.name)
                arranged = (
                    slot.sources or arrange(list(slot.contributions.values()), slot.groups)[1]
                )
            else:
                items = list(slot.contributions.values())
                arranged = {}
            slots.append(
                {
                    "name": slot.name,
                    "kind": slot.kind,
                    "owner": slot.owner,
                    "description": slot.description,
                    **({"arrangeable": True} if adaptation and slot.arrangeable else {}),
                    "groups": [
                        {
                            "key": g.key,
                            "distribution": g.distribution,
                            "order": g.order,
                            "source": arranged.get(g.key, ""),
                        }
                        for g in slot.groups.values()
                    ],
                    "contributions": [
                        {
                            "key": c.key,
                            "distribution": c.distribution,
                            "order": c.order,
                            "position": position,
                            "source": arranged.get(c.key, "provider"),
                            "group": c.group,
                            "value": type(c.value).__name__,
                            **(
                                {"adapt": c.adapt}
                                if adaptation and c.adapt != DEFAULT_ADAPT
                                else {}
                            ),
                        }
                        for position, c in enumerate(items)
                    ],
                }
            )
        try:
            settings = describe_settings(self)
        except (
            SettingsError
        ):  # a registry that breaks the rules is still described; the start refuses it
            settings = []
        result: dict[str, Any] = {
            "core_api_version": CORE_API_VERSION,
            "distributions": [
                {"name": d.name, "version": d.version, "needs": list(d.needs)} for d in self.loaded
            ],
            "refused": [
                {"name": r.name, "version": r.version, "reason": r.reason} for r in self.refused
            ],
            "layout_ignored": [{"slot": a, "key": b} for a, b in self.layout_ignored],
            "slots": slots,
            "settings": settings,
        }
        if adaptation:
            result["hidden"] = [
                {"slot": c.slot, "key": c.key, "distribution": c.distribution, "adapt": c.adapt}
                for slot in self._slots.values()
                for c in slot.hidden
            ]
            result["hide_refused"] = [
                {"slot": h.slot, "key": h.key, "reason": h.reason, "section": h.section}
                for h in self.hide_refused
            ]
        return result


def format_tree(described: dict[str, Any]) -> str:
    """The text of :meth:`Registry.describe` for a person: the graph of distributions, then slots with their contributions."""
    lines = [f"core api {described['core_api_version']}", "", "distributions (load order)"]
    for d in described["distributions"]:
        needs = f"  needs {', '.join(d['needs'])}" if d["needs"] else ""
        lines.append(f"  {d['name']} {d['version']}{needs}")
    if not described["distributions"]:
        lines.append("  (none loaded)")
    if described["refused"]:
        lines += ["", "refused distributions"]
        lines += [f"  {r['name']} {r['version']}: {r['reason']}" for r in described["refused"]]
    lines += ["", "slots"]
    for slot in described["slots"]:
        text = f"  {slot['name']}  [{slot['kind']}, owner {slot['owner']}]"
        text += "  [arrangeable]" if slot.get("arrangeable") else ""
        lines.append(text + (f"  {slot['description']}" if slot["description"] else ""))
        for c in slot["contributions"]:
            lines.append(
                f"    {c['position']}. {c['key']}  order {c['order']} ({c['source']})  from {c['distribution']}  ({c['value']})"
                + (f"  in group {c['group']}" if c["group"] else "")
                + (f"  [{c['adapt']}]" if c.get("adapt", "ordered") != "ordered" else "")
            )
        for g in slot["groups"]:
            lines.append(
                f"    group {g['key']}  order {g['order']} ({g['source']})  from {g['distribution']}"
            )
        if not slot["contributions"]:
            lines.append("    (nothing yet)")
    if described.get("settings"):
        lines += ["", "environment settings (names of the fields, never values)"]
        for s in described["settings"]:
            lines.append(f"  {s['distribution']}  {s['prefix']}*  fields: {', '.join(s['fields'])}")
    if described["layout_ignored"]:
        lines += ["", "layout entries ignored (not there)"]
        lines += [f"  {r['slot']} {r['key']}".rstrip() for r in described["layout_ignored"]]
    if described.get("hidden"):
        lines += [
            "",
            "hidden by the layout (user interface only; APIs and permissions are unchanged)",
        ]
        lines += [
            f"  {r['slot']} {r['key']}  from {r['distribution']}  [{r['adapt']}]"
            for r in described["hidden"]
        ]
    refused = described.get("hide_refused", [])
    hides = [r for r in refused if r.get("section", "hide") == "hide"]
    orders = [r for r in refused if r.get("section", "hide") == "order"]
    if hides:
        lines += ["", "layout hides not applied"]
        lines += [f"  {r['slot']} {r['key']}: {r['reason']}" for r in hides]
    if orders:
        lines += ["", "layout orders not applied"]
        lines += [f"  {r['slot']}: {r['reason']}" for r in orders]
    return "\n".join(lines) + "\n"


def _copy_slots(slots: dict[str, Slot]) -> dict[str, Slot]:
    """A copy of the structure (slots and their contribution tables); the values stay the same objects."""
    return {
        name: Slot(
            s.name,
            s.kind,
            s.owner,
            s.description,
            dict(s.contributions),
            dict(s.groups),
            hidden=list(s.hidden),
            meta=dict(s.meta),
            arrangeable=s.arrangeable,
        )
        for name, s in slots.items()
    }


def new_registry() -> Registry:
    """A registry with the slots the core declares itself, the regions of the shell and the slots of the assets, and nothing in them."""
    registry = Registry()
    for region in REGIONS:
        registry.declare_additive(
            region_slot(region),
            owner=CORE_OWNER,
            description=f"components the page shell draws in the region {region!r}: a template and a stylesheet",
            arrangeable=True,
        )
    for slot, description in (
        SLOTS
        | ROUTER_SLOTS
        | HTTP_STACK_SLOTS
        | LIFECYCLE_SLOTS
        | MIGRATION_SLOTS
        | SETTINGS_SLOTS
        | SERVICE_SLOTS
        | CLI_SLOTS
        | MCP_SLOTS
        | EVENT_SLOTS
    ).items():
        registry.declare_additive(slot, owner=CORE_OWNER, description=description)
    registry.declare_additive(
        STYLES_SLOT,
        owner=CORE_OWNER,
        description="the global stylesheets every page links: a ShellAsset (URL under /static/, stage)",
    )
    registry.declare_additive(
        SCRIPTS_SLOT,
        owner=CORE_OWNER,
        description="the global module scripts of the pages with the shell: a ShellAsset (URL under /static/)",
    )
    return registry
