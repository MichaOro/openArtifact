"""The contract between the core and a distribution: what a distribution is, and the version of this contract."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from openartifact_core.registry import Registry

#: The version of the contract (``major.minor``). A change a distribution has to follow raises the major number; an addition
#: that leaves every distribution working raises the minor one.
CORE_API_VERSION = "1.1"

#: The name the core uses for the slots it declares itself; no distribution may carry it.
CORE_OWNER = "core"

#: How far others may change a contribution against its maker's will (ADR-131, addendum 19): ``locked`` (it is always there; the
#: layout never hides it), ``ordered`` (the default: the layout may reorder it, nothing more), ``hidable`` (the layout may hide it),
#: ``replaceable`` (hidable, and meant to be replaced by one other contribution).
ADAPT_LEVELS = ("locked", "ordered", "hidable", "replaceable")
#: The level of a contribution that names none.
DEFAULT_ADAPT = "ordered"
#: The levels at which the layout file may hide a contribution.
HIDABLE_LEVELS = ("hidable", "replaceable")

_COMPARATORS = (">=", "<=", "==", "!=", ">", "<")
_NUMBER = re.compile(r"^\d+(\.\d+)*$")


def _parse(version: str) -> tuple[int, ...]:
    text = version.strip()
    if not _NUMBER.match(text):
        raise ValueError(f"not a version: {version!r}")
    return tuple(int(part) for part in text.split("."))


def _compare(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    size = max(len(left), len(right))
    a = left + (0,) * (size - len(left))
    b = right + (0,) * (size - len(right))
    return (a > b) - (a < b)


def accepts_core(requirement: str, core_version: str = CORE_API_VERSION) -> bool:
    """Whether ``core_version`` is in the range ``requirement``: comparisons joined by commas, e.g. ``">=1.0,<2"``.

    An empty range accepts every version. A range that cannot be read raises :class:`ValueError`."""
    version = _parse(core_version)
    for part in (p.strip() for p in requirement.split(",")):
        if not part:
            continue
        operator = next((o for o in _COMPARATORS if part.startswith(o)), None)
        if operator is None:
            raise ValueError(f"not a version range: {requirement!r}")
        order = _compare(version, _parse(part[len(operator) :]))
        ok = {
            ">=": order >= 0,
            "<=": order <= 0,
            "==": order == 0,
            "!=": order != 0,
            ">": order > 0,
            "<": order < 0,
        }[operator]
        if not ok:
            return False
    return True


class DistributionContext:
    """What a distribution gets in :attr:`Distribution.register`: the calls that fill the slots, each marked with the
    distribution that makes it. Nothing a distribution does reaches the registry in any other way.

    Slot ids: a slot a distribution declares is named ``<distribution>.<name>``; the slot of the sub-entries of a contribution
    is ``<slot>/<key>`` (:meth:`declare_nested`). Whoever fills a slot another distribution declared has to need that
    distribution."""

    def __init__(self, registry: Registry, distribution: str) -> None:
        self._registry = registry
        self.distribution = distribution

    def declare_additive(
        self,
        slot: str,
        *,
        description: str = "",
        meta: Mapping[str, Any] | None = None,
        arrangeable: bool = False,
    ) -> None:
        """A slot of this distribution's own that many contributions can fill; its id starts with ``<distribution>.``.
        ``meta`` is what the declaring side keeps about it (a region: its page and contract). ``arrangeable`` lets the layout file
        of the installation order it and hide in it: only for a slot of the user interface whose order is presentational (the
        default is off; the order of a slot that is not arrangeable is its contributions' numbers alone)."""
        self._registry.declare_additive(
            slot,
            owner=self.distribution,
            description=description,
            namespaced=True,
            meta=meta,
            arrangeable=arrangeable,
        )

    def declare_replaceable(self, slot: str, *, default: Any = None, description: str = "") -> None:
        """A slot of this distribution's own with one provider; ``default`` is the provider until another replaces it."""
        self._registry.declare_replaceable(
            slot,
            owner=self.distribution,
            default=default,
            description=description,
            namespaced=True,
        )

    def declare_nested(self, slot: str, key: str, *, description: str = "") -> None:
        """The additive slot ``<slot>/<key>`` below a contribution this distribution made to ``slot``; the slots do not know
        who fills them. It is arrangeable when ``slot`` is."""
        self._registry.declare_nested(slot, key, owner=self.distribution, description=description)

    def declare_group(self, slot: str, key: str, *, order: int = 0) -> None:
        """A group in an additive slot: the entries that name it (``contribute(..., group=key)``) sort as one item with the
        number ``order``, in their own order inside it, and no entry of another distribution comes between them."""
        self._registry.declare_group(slot, key, distribution=self.distribution, order=order)

    def contribute(
        self,
        slot: str,
        key: str,
        value: Any,
        *,
        order: int = 0,
        group: str = "",
        adapt: str = DEFAULT_ADAPT,
    ) -> None:
        """Add ``value`` under ``key`` to an additive slot. ``order`` is a number (equal numbers are fine); in a ``group`` it is
        the order inside the group. The slot's order is ``(order, distribution name, key)`` for the single entries and the
        groups, never the order of discovery; in an arrangeable slot a layout of the composition may put keys (or group keys) first.

        ``adapt`` is how far the installation may change this contribution against your will: ``locked``, ``ordered`` (default),
        ``hidable`` or ``replaceable`` (:data:`ADAPT_LEVELS`). Hiding is a matter of the user interface only, never a security control."""
        self._registry.contribute(
            slot, key, value, order=order, group=group, distribution=self.distribution, adapt=adapt
        )

    def replace(self, slot: str, value: Any) -> None:
        """Become the provider of a replaceable slot; a second replacement is refused."""
        self._registry.replace(slot, value, distribution=self.distribution)


@dataclass(frozen=True)
class Distribution:
    """A distribution: a name, a version, the range of the contract it was written for, the distributions it needs and the
    hook that fills the slots."""

    name: str
    version: str
    register: Callable[[DistributionContext], None]
    #: The range of :data:`CORE_API_VERSION` this distribution works with.
    core: str = ">=1.0,<2"
    #: The names of other distributions that have to be loaded before it.
    needs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Refusal:
    """A distribution the core did not load, and the sentence that says why."""

    name: str
    version: str
    reason: str


class FailClosedError(Exception):
    """A contribution that cannot be built or used, in any slot of the core (and the slots of a distribution that follow the rule).
    It names the distribution that made it and the sentence that says why (the kind of the error, never a value). Its one meaning:
    *refuse this distribution*. The host leaves a foreign one out as a whole and builds again without it (a startup finding says
    so); for its own contribution, or the core's, it stops the start with one sentence and the exit code 2 (ADR-131, addenda 10,
    14 and 15). An error that stops the start whoever made it is no ``FailClosedError`` (the migrations: ``MigrationError``)."""

    def __init__(self, distribution: str, reason: str, *, summary: str | None = None) -> None:
        super().__init__(reason)
        self.distribution = distribution
        #: The full sentence (for the log and the traceback).
        self.reason = reason
        #: The sentence that is shown to the operator and stored: without the text of the error that was caught, only its kind.
        self.summary = summary or reason
