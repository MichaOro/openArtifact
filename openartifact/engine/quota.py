"""The weighted quota of executions: pure arithmetic, no database and no engine (ADR-128, card #365 stage 1).

Every kind of agent execution has a weight in one unit, *session points* (Claude Code 1.0, OpenCode 0.9, the internal runner 0.2 by default).
A start fits when the weights of what runs plus the weight of the new one are at most the quota. There is no second limit of the count.
Numbers are :class:`~decimal.Decimal` read from their written form (``Decimal(str(0.9))``), so ``0.2 + 1.0 + 0.2 <= 1.4`` holds exactly.

Stage 1 only calculates; nothing in the engine calls this yet.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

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
_WEIGHT_PROBLEM = "a weight is a number more than 0 with at most two decimals"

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


def check_weight(value: object) -> Decimal:
    """A valid weight: more than 0, at most two decimals; ``ValueError`` in plain words otherwise."""
    number = _decimal(value, "a weight")
    try:
        two_decimals = number == number.quantize(DECIMALS)
    except InvalidOperation:  # too many digits for the context
        two_decimals = False
    if number <= 0 or not two_decimals:
        raise ValueError(f"{_WEIGHT_PROBLEM}, not {value!r}")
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
    if limit == 0:
        return True
    return used(running, weights) + weight_of(new, weights) <= limit


def conversion_table(weights: Mapping[str, Number]) -> dict[str, dict[str, Decimal]]:
    """``table[a][b]``: how many executions of kind ``b`` one of kind ``a`` equals, in hundredths, derived from the weights.

    ``1 Claude = 1.11 OpenCode``, ``1 internal = 0.20 Claude = 0.22 OpenCode`` for the defaults. It is derived, never stored, so it cannot
    contradict the weights.
    """
    return {
        a: {
            b: (weight_of(a, weights) / weight_of(b, weights)).quantize(
                DECIMALS, rounding=ROUND_HALF_UP
            )
            for b in KINDS
        }
        for a in KINDS
    }
