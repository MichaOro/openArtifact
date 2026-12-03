"""The card state: the values a card can be in, apart from its lane, and the title the board gives the field (ADR-097).

A *state* means nothing to the application: ``Open`` and ``Closed``, ``MVP`` and ``Must have``, or the repositories of several projects are all
the same to it. Every card has exactly one, the default value is what a new card gets, and a rule can ask for it (*State is ...*, by id, so a
rename changes nothing). The values are rows of ``card_states`` (migration 0070); the title of the field (``Status`` unless the owner renames
it) is one row of ``app_settings``.

**Names:** the column of a card is ``tasks.state_id`` and the API says ``state``; ``tasks.status`` and the API's ``status`` are the key of the
card's **lane** and have nothing to do with this (ADR-097 says why the words differ).
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterable
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import AppSetting, CardState, Task
from openartifact.rules.catalog import CARD_TONES
from openartifact.tasks import card_rules
from openartifact.tasks.schemas import StateRead, StatesRead

NAME_MAX_LENGTH = 40
TITLE_MAX_LENGTH = 24
MAX_STATES = 50
#: What the board calls the field until the owner renames it, and the value of the one state that exists from the start. Data, not translated.
DEFAULT_TITLE = "Status"
DEFAULT_NAME = "Open"
TITLE_KEY = "board.state_title"
USED_MESSAGE = "A state can only be deleted when no card and no rule uses it."


class StateError(Exception):
    """A change of the states that is refused; ``code`` is the HTTP status the interfaces answer with."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clean(value: str, what: str, limit: int) -> str:
    text = value.strip()
    if not text:
        raise StateError(422, f"A {what} needs a text.")
    if len(text) > limit:
        raise StateError(422, f"A {what} has at most {limit} characters.")
    if any(unicodedata.category(c).startswith("C") for c in text):
        raise StateError(422, f"A {what} must not contain control characters.")
    return text


def _tone(
    tone: str | None, hex_value: str | None, current: tuple[str, str | None] = ("neutral", None)
) -> tuple[str, str | None]:
    """The tone and the colour of one's own to store (``custom`` needs ``hex``), or a :class:`StateError` (422) with the plain reason."""
    try:
        return card_rules.tone_and_colour(tone, hex_value, tones=CARD_TONES, current=current)
    except ValueError as error:
        raise StateError(422, str(error)[:1].upper() + str(error)[1:]) from None


async def _rows(session: AsyncSession) -> list[CardState]:
    return list(
        (
            await session.scalars(select(CardState).order_by(CardState.position, CardState.name))
        ).all()
    )


async def ensure_default(session: AsyncSession) -> list[CardState]:
    """The values, with the preset ``Open`` made when there is none (a database that was made without the migration's seed)."""
    rows = await _rows(session)
    if not rows:
        session.add(CardState(id=str(uuid4()), name=DEFAULT_NAME, position=0, is_default=True))
        await session.flush()
        rows = await _rows(session)
    return rows


def _default_of(rows: list[CardState]) -> CardState:
    return next((r for r in rows if r.is_default), rows[0])


async def default_state_id(session: AsyncSession) -> str:
    """The id of the default value: what a new card gets."""
    return _default_of(await ensure_default(session)).id


async def field_title(session: AsyncSession) -> str:
    row = await session.get(AppSetting, TITLE_KEY)
    if row is None:
        return DEFAULT_TITLE
    try:
        value = json.loads(row.value)
    except ValueError:
        return DEFAULT_TITLE
    return value if isinstance(value, str) and value.strip() else DEFAULT_TITLE


def pick_state(rows: list[CardState], value: str) -> CardState | None:
    """The value a name or an id stands for, or ``None``. Taken in this order: (1) a name written exactly as typed, (2) the **id**, (3) a name
    with trimming and case ignored (names are unique), like the lanes (ADR-090)."""
    wanted = value.strip()
    exact = next((r for r in rows if r.name == wanted), None)
    if exact is not None:
        return exact
    by_id = next((r for r in rows if r.id.casefold() == wanted.casefold()), None)
    if by_id is not None:
        return by_id
    return next((r for r in rows if r.name.casefold() == wanted.casefold()), None)


async def resolve_state(session: AsyncSession, value: str) -> CardState:
    """The value a name or an id stands for; else a :class:`StateError` (422) that lists the names."""
    rows = await ensure_default(session)
    state = pick_state(rows, value)
    if state is None:
        raise StateError(
            422, f"Unknown state '{value[:40]}'. States: {', '.join(r.name for r in rows)}"
        )
    return state


def _walk(group: Any) -> Iterable[Any]:
    for item in group.items:
        if item.type == "group":
            yield from _walk(item)
        else:
            yield item


def state_ids_in(rules: card_rules.CardRules) -> dict[str, int]:
    """How many rules name each state (by id) in a *State is* condition or as the state a lane *Set the state* rule gives (ADR-109), over the
    rules of every lane and of the board."""
    counted: dict[str, int] = {}
    every = [*rules.board, *(rule for lane in rules.lanes.values() for rule in lane)]
    for rule in every:
        named = {
            str(v)
            for condition in _walk(rule.when)
            if condition.field == "state"
            for v in (condition.value if isinstance(condition.value, list) else [condition.value])
        }
        for action in rule.of("set_state"):
            named.add(str(action.params["state"]))
        for state_id in named:
            counted[state_id] = counted.get(state_id, 0) + 1
    return counted


async def check_rules(session: AsyncSession, rules: Iterable[card_rules.Rule]) -> None:
    """Refuse (422) a rule that asks for a state that does not exist, or that sets one that does not."""
    known = {r.id for r in await ensure_default(session)}
    for rule in rules:
        if any(str(a.params["state"]) not in known for a in rule.of("set_state")):
            raise StateError(422, "A rule sets a state that does not exist.")
        for condition in _walk(rule.when):
            if condition.field != "state":
                continue
            values = condition.value if isinstance(condition.value, list) else [condition.value]
            for value in values:
                if str(value) not in known:
                    raise StateError(422, "A rule asks for a state that does not exist.")


async def effective_states(session: AsyncSession) -> StatesRead:
    """The title of the field and the values in order, each with how many cards and rules use it."""
    rows = await ensure_default(session)
    counts = dict(
        (
            await session.execute(
                select(Task.state_id, func.count())
                .where(Task.technical.is_(False))
                .group_by(Task.state_id)
            )
        ).all()
    )
    in_rules = state_ids_in(await card_rules.load_rules(session))
    return StatesRead(
        title=await field_title(session),
        states=[
            StateRead(
                id=row.id,
                name=row.name,
                tone=row.tone,
                hex=row.colour,
                position=row.position,
                is_default=row.is_default,
                show_on_card=row.show_on_card,
                artifact_count=counts.get(row.id, 0),
                rule_count=in_rules.get(row.id, 0),
                deletable=not row.is_default
                and counts.get(row.id, 0) == 0
                and in_rules.get(row.id, 0) == 0,
            )
            for row in rows
        ],
    )


def _check_unique(rows: list[CardState], name: str, *, ignoring: str | None = None) -> None:
    for other in rows:
        if other.id != ignoring and other.name.casefold() == name.casefold():
            raise StateError(422, f'Another state is already called "{other.name}".')


async def create_state(
    session: AsyncSession,
    name: str,
    tone: str | None,
    show_on_card: bool = False,
    hex_value: str | None = None,
) -> StatesRead:
    """Append a value (at most :data:`MAX_STATES`). :class:`StateError` (422) for a bad name, a duplicate or the limit."""
    chosen = _clean(name, "state", NAME_MAX_LENGTH)
    rows = await ensure_default(session)
    if len(rows) >= MAX_STATES:
        raise StateError(422, f"There are at most {MAX_STATES} states.")
    _check_unique(rows, chosen)
    chosen_tone, colour = _tone(tone or "neutral", hex_value)
    session.add(
        CardState(
            id=str(uuid4()),
            name=chosen,
            tone=chosen_tone,
            colour=colour,
            position=max((r.position for r in rows), default=-1) + 1,
            show_on_card=show_on_card,
        )
    )
    try:
        await session.commit()
    except IntegrityError as error:  # the same name created at the same time (the unique index)
        await session.rollback()
        raise StateError(422, f'Another state is already called "{chosen}".') from error
    return await effective_states(session)


async def update_state(
    session: AsyncSession,
    ref: str,
    name: str | None,
    tone: str | None,
    make_default: bool | None,
    show_on_card: bool | None = None,
    hex_value: str | None = None,
) -> StatesRead:
    """Change a value's name, tone, whether it is the default and/or whether the board draws it on a card (the id stays; the rules follow a rename).

    :class:`StateError`: 404 unknown, 422 for nothing to change, a bad name or tone, or for taking the default away without naming another.
    """
    rows = await ensure_default(session)
    state = pick_state(rows, ref)
    if state is None:
        raise StateError(404, f"Unknown state '{ref[:40]}'")
    if (
        name is None
        and tone is None
        and hex_value is None
        and make_default is None
        and show_on_card is None
    ):
        raise StateError(422, "Give a name, a tone, default or show_on_card, or a combination.")
    chosen = state.name
    if name is not None:
        chosen = _clean(name, "state", NAME_MAX_LENGTH)
        _check_unique(rows, chosen, ignoring=state.id)
        state.name = chosen
    if tone is not None or hex_value is not None:
        state.tone, state.colour = _tone(tone, hex_value, (state.tone, state.colour))
    if show_on_card is not None:
        state.show_on_card = show_on_card
    if make_default is True:
        for row in rows:
            row.is_default = row.id == state.id
    elif make_default is False and state.is_default:
        raise StateError(422, "Name another state as the default instead.")
    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise StateError(422, f'Another state is already called "{chosen}".') from error
    return await effective_states(session)


async def reorder_states(session: AsyncSession, values: list[str]) -> StatesRead:
    """Put the values in the order of ``values`` (each a name or an id): every value exactly once, else a :class:`StateError` (422)."""
    rows = await ensure_default(session)
    chosen: list[CardState] = []
    for value in values:
        state = pick_state(rows, value)
        if state is None:
            raise StateError(422, f"Unknown state '{value[:40]}'")
        if state in chosen:
            raise StateError(422, f'The state "{state.name}" is named twice.')
        chosen.append(state)
    missing = [r.name for r in rows if r not in chosen]
    if missing:
        raise StateError(
            422, f"Every state must be named exactly once; missing: {', '.join(missing)}."
        )
    for index, state in enumerate(chosen):
        state.position = index
    await session.commit()
    return await effective_states(session)


async def delete_state(session: AsyncSession, ref: str) -> StatesRead:
    """Delete a value no card and no rule uses. :class:`StateError`: 404 unknown, 409 when it is the default, the last one, or in use
    (the message says how many cards and rules use it)."""
    rows = await ensure_default(session)
    state = pick_state(rows, ref)
    if state is None:
        raise StateError(404, f"Unknown state '{ref[:40]}'")
    if state.is_default:
        raise StateError(
            409, "The default state cannot be deleted: make another one the default first."
        )
    if len(rows) == 1:
        raise StateError(409, "The last state cannot be deleted.")
    cards = (
        await session.scalar(
            select(func.count()).select_from(Task).where(Task.state_id == state.id)
        )
        or 0
    )
    rules = state_ids_in(await card_rules.load_rules(session)).get(state.id, 0)
    if cards or rules:
        raise StateError(409, f"{USED_MESSAGE} It is used by {cards} card(s) and {rules} rule(s).")
    await session.delete(state)
    try:
        await session.commit()
    except IntegrityError as error:  # a card took it in the meantime (the foreign key)
        await session.rollback()
        raise StateError(409, USED_MESSAGE) from error
    return await effective_states(session)


async def set_field_title(session: AsyncSession, title: str) -> StatesRead:
    """Rename the field (``Status`` unless the owner says otherwise): shown as typed in every language."""
    chosen = _clean(title, "title", TITLE_MAX_LENGTH)
    value = json.dumps(chosen)
    row = await session.get(AppSetting, TITLE_KEY)
    if row is None:
        session.add(AppSetting(key=TITLE_KEY, value=value))
    else:
        row.value = value
    await session.commit()
    return await effective_states(session)
