"""The weighted quota of executions: pure arithmetic and the ledger of what is held, no database and no engine (ADR-128, card #365).

Every kind of agent execution has a weight in one unit, *session points* (Claude Code 1.0, OpenCode 0.9, the internal runner 0.2 by default).
A start fits when the weights of what runs plus the weight of the new one are at most the quota. There is no second limit of the count.
Numbers are :class:`~decimal.Decimal` read from their written form (``Decimal(str(0.9))``), so ``0.2 + 1.0 + 0.2 <= 1.4`` holds exactly.

Stage 2 (step B) is the engine's use of it: it reads the kind of the agents of the next action (:func:`kinds_of_action`), keeps what the running
actions hold in a :class:`Ledger` (in memory, one entry per card) and asks it before an action with an agent begins.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any

CLAUDE_CODE = "claude_code"
OPENCODE = "opencode"
INTERNAL = "internal"
#: The kinds in the order the page lists them (the names of ``agents/runtimes.py``).
KINDS: tuple[str, ...] = (CLAUDE_CODE, OPENCODE, INTERNAL)

DEFAULT_WEIGHTS: dict[str, Decimal] = {
    CLAUDE_CODE: Decimal("1.0"),
    OPENCODE: Decimal("0.9"),
    INTERNAL: Decimal("0.2"),
}

#: The most decimals of a weight or of the quota: hundredths.
DECIMALS = Decimal("0.01")
_WEIGHT_PROBLEM = "a weight is a number of at least 0 with at most two decimals (0 takes no place)"
_QUOTA_PROBLEM = "the quota is a number more than 0 with at most two decimals"

Number = Decimal | int | float | str


def _decimal(value: object, what: str = "a quota or weight") -> Decimal:
    """The number as it is written (a float through its text); a ``bool``, text that is no number, NaN and infinity are refused."""
    if isinstance(value, bool) or not isinstance(value, Decimal | int | float | str):
        raise ValueError(f"{what} must be a number, not {value!r}")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{what} must be a number, not {value!r}") from None
    if not number.is_finite():
        raise ValueError(f"{what} must be a number, not {value!r}")
    return number


def _two_decimals(number: Decimal) -> bool:
    try:
        return number == number.quantize(DECIMALS)
    except InvalidOperation:  # too many digits for the context
        return False


def check_weight(value: object) -> Decimal:
    """A valid weight: at least 0 (0 takes no place), at most two decimals; ``ValueError`` in plain words otherwise."""
    number = _decimal(value, "a weight")
    if number < 0 or not _two_decimals(number):
        raise ValueError(f"{_WEIGHT_PROBLEM}, not {value!r}")
    return number


def check_quota(value: object) -> Decimal:
    """A valid quota (when there is one): more than 0, at most two decimals; ``ValueError`` in plain words otherwise."""
    number = _decimal(value, "the quota")
    if number <= 0 or not _two_decimals(number):
        raise ValueError(f"{_QUOTA_PROBLEM}, not {value!r}")
    return number


def weight_of(kind: str, weights: Mapping[str, Number]) -> Decimal:
    """The weight of one kind; an unknown kind is an error (nothing is guessed)."""
    if kind not in weights:
        raise ValueError(f"unknown kind {kind!r}: use {', '.join(KINDS)}")
    return _decimal(weights[kind], "a weight")


def used(running: Iterable[str], weights: Mapping[str, Number]) -> Decimal:
    """The session points the running executions take together (one entry per running agent)."""
    return sum((weight_of(kind, weights) for kind in running), Decimal(0))


def fits(
    running: Iterable[str], new: str, quota: Number | None, weights: Mapping[str, Number]
) -> bool:
    """Whether one more execution of kind ``new`` may start: what runs plus its weight is at most the quota.

    ``None`` and ``0`` are no quota (everything fits), like an empty field. A start that would end exactly at the quota fits.
    """
    if quota is None:
        return True
    limit = _decimal(quota, "the quota")
    weight = weight_of(new, weights)
    if (
        limit == 0 or weight == 0
    ):  # a weight of 0 takes no place: never held back, not even by a quota that is full or was lowered
        return True
    return used(running, weights) + weight <= limit


def takes_no_place(kind: str, weights: Mapping[str, Number]) -> bool:
    """Whether the weight of ``kind`` is 0: its agents take no place and are never held back (shown as "takes no place")."""
    return weight_of(kind, weights) == 0


def conversion_table(weights: Mapping[str, Number]) -> dict[str, dict[str, Decimal | None]]:
    """``table[a][b]``: how many executions of kind ``b`` one of kind ``a`` equals, in hundredths, derived from the weights.

    There is no number (``None``) when either weight is 0: nothing is divided by 0, and a kind that takes no place equals no count of another
    (:func:`takes_no_place` says which kind to show as "takes no place"; the browser leaves the other kind out of the row).

    ``1 Claude = 1.11 OpenCode``, ``1 internal = 0.20 Claude = 0.22 OpenCode`` for the defaults. It is derived, never stored, so it cannot
    contradict the weights.
    """
    return {
        a: {
            b: None
            if weight_of(a, weights) == 0 or weight_of(b, weights) == 0
            else (weight_of(a, weights) / weight_of(b, weights)).quantize(
                DECIMALS, rounding=ROUND_HALF_UP
            )
            for b in KINDS
        }
        for a in KINDS
    }


def show(number: Decimal) -> str:
    """A number as a note says it: at most two decimals, no trailing zeros (``0.75``, ``2``, ``0.9``)."""
    text = format(number.quantize(DECIMALS), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _kind_of_agent(node: Mapping[str, Any]) -> str | None:
    """The kind of one agent node: the runtime that applies to it. ``node["agent"]`` is the agent as the snapshot froze it, with the override of the
    node already merged in (``agents/freeze.py``): ``runtime`` is what applies, a missing one is the internal runner. An agent that failed to
    freeze (``error``) fails before any request, so it takes no place."""
    frozen = node.get("agent")
    if not isinstance(frozen, Mapping) or frozen.get("error"):
        return None
    runtime = str(frozen.get("runtime") or INTERNAL)
    return runtime if runtime in KINDS else INTERNAL


def kinds_of_action(snapshot: Mapping[str, Any], node: Mapping[str, Any]) -> set[str]:
    """The kinds of the agents the action ``node`` runs (the agent nodes of its definition in the frozen ``snapshot``); empty for an action
    without an agent, which takes no place and is never checked."""
    definition = (snapshot.get("definitions") or {}).get(node.get("definition_id") or "")
    if not isinstance(definition, Mapping):
        return set()
    kinds = (_kind_of_agent(n) for n in definition.get("nodes", []) if n.get("kind") == "agent")
    return {kind for kind in kinds if kind is not None}


def heaviest(kinds: Iterable[str], weights: Mapping[str, Number]) -> str | None:
    """The kind with the greatest weight (an action with several agents takes the greatest weight, not the sum); ``None`` for none."""
    found = sorted(kinds, key=lambda kind: (weight_of(kind, weights), kind), reverse=True)
    return found[0] if found else None


def fits_weight(used_now: Decimal, weight: Decimal, total: Number | None) -> bool:
    """Whether ``weight`` more fits when ``used_now`` is held: no quota (``None`` or ``0``) fits everything, a weight more than the whole quota
    fits never, not even alone; a weight of 0 fits always."""
    if (
        total is None or weight == 0
    ):  # a weight of 0 takes no place: it fits even a quota that is full or was lowered below what is held
        return True
    limit = _decimal(total, "the quota")
    return limit == 0 or used_now + weight <= limit


@dataclass(frozen=True)
class Hold:
    """What one running action holds: for which action, of which kind, how much (fixed when it was taken)."""

    action_id: str
    kind: str
    weight: Decimal


class Ledger:
    """What the running actions with an agent hold, by card (a card has at most one execution at a time). In memory, so a restart empties it, and
    synchronous: a check and the reservation that follows it have no ``await`` between them, so no place is given twice."""

    def __init__(self) -> None:
        self._held: dict[str, Hold] = {}

    def used(self) -> Decimal:
        return sum((hold.weight for hold in self._held.values()), Decimal(0))

    def fits(self, weight: Decimal, total: Number | None) -> bool:
        return fits_weight(self.used(), weight, total)

    def reserve(
        self, key: str, action_id: str, kind: str, weight: Decimal, total: Number | None
    ) -> bool:
        """Take the place for the action if it fits (``True``); otherwise nothing changes. A weight of 0 holds nothing."""
        if not self.fits(weight, total):
            return False
        if weight > 0:
            self._held[key] = Hold(action_id, kind, weight)
        return True

    def has(self, key: str) -> bool:
        return key in self._held

    def holds(self, key: str, action_id: str) -> bool:
        hold = self._held.get(key)
        return hold is not None and hold.action_id == action_id

    def release(self, key: str) -> bool:
        return self._held.pop(key, None) is not None

    def clear(self) -> None:
        self._held.clear()


#: The settings of the personal form that hold the quota and the weight of each kind (``personal.yaml``).
SETTING_QUOTA = "execution_quota"
SETTING_WEIGHT = {
    CLAUDE_CODE: "quota_weight_claude_code",
    OPENCODE: "quota_weight_opencode",
    INTERNAL: "quota_weight_internal",
}


def from_settings(values: Mapping[str, Any]) -> tuple[Decimal | None, dict[str, Decimal]]:
    """The quota (``None``: off, an empty field or 0) and the weights of the personal settings, as numbers; a weight that is missing or not a
    number is the default one (the settings API refuses such a value, so it only happens for a hand-edited database)."""
    raw = values.get(SETTING_QUOTA)
    total: Decimal | None = None
    if raw is not None:
        try:
            total = _decimal(raw, "the quota")
        except ValueError:
            total = None
        if total is not None and total <= 0:
            total = None
    weights = dict(DEFAULT_WEIGHTS)
    for kind, name in SETTING_WEIGHT.items():
        if values.get(name) is None:
            continue
        try:
            number = _decimal(values[name], "a weight")
        except ValueError:
            continue
        if number >= 0:
            weights[kind] = number
    return total, weights


class QuotaGate:
    """The weighted quota of this process: the quota and the weights as it last saw them in the operator's personal settings, and the
    :class:`Ledger` of what the running actions hold. It is the only place that holds them; :meth:`configure` is the only place that writes the
    quota and the weights. Every method is synchronous: a check and the reservation that follows it have no ``await`` between them."""

    def __init__(self) -> None:
        self._total: Decimal | None = None
        self._weights: dict[str, Decimal] = dict(DEFAULT_WEIGHTS)
        #: What :attr:`weights` hands out: a view of ``_weights`` that cannot be written (made again when the weights are replaced).
        self._weights_view: Mapping[str, Decimal] = MappingProxyType(self._weights)
        self._ledger = Ledger()

    @property
    def total(self) -> Decimal | None:
        """The quota (``None``: off)."""
        return self._total

    @property
    def weights(self) -> Mapping[str, Decimal]:
        """The weight of each kind, as a view that cannot be written (:meth:`configure` is the only way to change them)."""
        return self._weights_view

    @property
    def ledger(self) -> Ledger:
        """What the running actions hold, by card (in memory: a restart empties it)."""
        return self._ledger

    def configure(self, values: Mapping[str, Any]) -> None:
        """Take the quota and the weights of the personal settings (``execution_quota``, ``quota_weight_*``)."""
        self._total, self._weights = from_settings(values)
        self._weights_view = MappingProxyType(self._weights)

    def on(self) -> bool:
        return self._total is not None and self._total > 0

    def kind_of(self, snapshot: Mapping[str, Any], node: Mapping[str, Any]) -> str | None:
        """The kind the action ``node`` takes its weight from: the heaviest of its agents; ``None`` for an action without one."""
        return heaviest(kinds_of_action(snapshot, node), self._weights)

    def weight_for(self, kind: str | None) -> Decimal:
        """The weight a waiting run takes when it goes on: that of its kind, ``0`` when the kind is not known (``None``) or has no weight."""
        return self._weights.get(kind or "", Decimal(0))

    def reserve(self, key: str, action_id: str, kind: str, weight: Decimal) -> bool:
        """Take the place in the ledger against the gate's own quota (see :meth:`Ledger.reserve`)."""
        return self._ledger.reserve(key, action_id, kind, weight, self._total)

    def try_reserve(self, key: str, action_id: str, kind: str, *, behind_waiting: bool) -> bool:
        """The one rule for taking a place: nobody waits (``behind_waiting`` is ``False``) and the weight of ``kind`` fits. Behind a waiting run
        the reservation is not even tried and nothing changes. The run that waits itself is not behind anybody: it passes ``False``. A kind with
        no weight fits always and holds nothing."""
        if behind_waiting:
            return False
        return self.reserve(key, action_id, kind, self.weight_for(kind))

    def release(self, key: str) -> bool:
        return self._ledger.release(key)

    def has(self, key: str) -> bool:
        return self._ledger.has(key)

    def holds(self, key: str, action_id: str) -> bool:
        return self._ledger.holds(key, action_id)

    def used(self) -> Decimal:
        return self._ledger.used()

    def clear(self) -> None:
        self._ledger.clear()
